"""Catalogues: their configuration, their cache and what they advertise.

The format is described in docs/catalog-format.md. Discovery reads catalogue files only; it
never fetches or opens a bundle that an entry names.

A *location* says where the files of a bundle are: ``{"type": "git", "url", "ref", "path"}``,
with the ``commit`` of the catalogue for a bundle beside it, or ``{"type": "local", "path"}``,
with the ``within`` and ``relative`` parts for a bundle beside a catalogue file.
"""

import contextlib
import fcntl
import os
import posixpath
from datetime import datetime, timezone
from pathlib import Path

from . import bundle, gitsource, jsonio, paths
from .errors import DoughjoError

# This module has a function named ``list``, so it cannot use the built-in of that name.

VERSION = 1
MAX_BYTES = 1024 * 1024
MAX_WARNINGS = 50
MAX_WARNING = 300
MAX_FAILURE = 3000  # a failure message quotes what an author or a server wrote
BUILTIN = Path(__file__).resolve().parents[2] / "catalogs" / "builtin.json"


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(base) if os.path.isabs(base) else Path.home() / ".config"
    return base / "doughjo" / "catalogs.json"


def source_string(location: dict) -> str:
    """What the user is shown and agrees to, from a catalogue entry alone."""
    if location["type"] == "git":
        return f"git:{location['url']}@{location['ref']}:{location['path']}"
    return f"local:{location['path']}"


# --- configuration ---------------------------------------------------------------------

def _absolute(path) -> str:
    """A plain absolute path, as it is shown and trusted."""
    if (not isinstance(path, str) or not os.path.isabs(path) or ".." in path.split("/")
            or jsonio.has_hidden_in_name(path)):
        raise DoughjoError("invalid", f"not a plain absolute path: {path!r}")
    return posixpath.normpath(path)


def _keys(source: dict, required: tuple, optional: tuple = ()) -> None:
    missing = [key for key in required if key not in source]
    unknown = sorted(set(source) - {"type", *required, *optional})
    if missing or unknown:
        word = "lacks" if missing else "may not have"
        raise DoughjoError(
            "invalid", f"a {source['type']} source {word} {', '.join(missing or unknown)}")


def _git_source(source: dict, default_path: str) -> dict:
    _keys(source, ("url",), ("ref", "path"))
    return {"type": "git", "url": gitsource.canonical(source["url"]),
            "ref": gitsource.check_ref(source.get("ref", "HEAD")),
            "path": gitsource.check_path(source.get("path", default_path))}


def _catalog_source(source) -> dict:
    kind = source.get("type") if isinstance(source, dict) else None
    if kind == "bundled":
        _keys(source, ())
        return {"type": "bundled"}
    if kind == "file":
        _keys(source, ("path",))
        return {"type": "file", "path": _absolute(source["path"])}
    if kind == "git":
        return _git_source(source, "catalog.json")
    raise DoughjoError("invalid", "the source of a catalogue has type bundled, file or git")


def _configured() -> tuple:
    """``(catalogues, whether there is a configuration file)``, in the order of display."""
    path = config_path()
    try:
        body = jsonio.load(path, MAX_BYTES)
    except DoughjoError as error:
        if error.code == "not_found":
            return [{"id": "builtin", "source": {"type": "bundled"}}], False
        raise
    version = body.get("catalogs_version") if isinstance(body, dict) else None
    if version != VERSION:
        raise DoughjoError("unsupported_version",
                           f"{path}: catalogs_version must be {VERSION}, not {version!r}")
    items = body.get("catalogs")
    if not isinstance(items, type([])):
        raise DoughjoError("invalid", f"{path}: 'catalogs' must be a list")
    found = {}
    for item in items:
        if not isinstance(item, dict) or set(item) != {"id", "source"}:
            raise DoughjoError("invalid", f"{path}: a catalogue has an 'id' and a 'source'")
        ident = paths.check_id(item["id"], "a catalogue id")
        if ident in found:
            raise DoughjoError("invalid", f"{path}: the catalogue {ident!r} is listed twice")
        found[ident] = {"id": ident, "source": _catalog_source(item["source"])}
    return [*found.values()], True


def _store(catalogs) -> None:
    jsonio.write_atomic(config_path(), {"catalogs_version": VERSION, "catalogs": catalogs})


@contextlib.contextmanager
def _changing():
    """Held while the configuration is read, changed and written back."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name("catalogs.lock"), "ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def list() -> dict:
    catalogs, stored = _configured()
    return {"catalogs": catalogs, "configured": stored}


def add(catalog_id: str, source: dict) -> dict:
    """Check and store a catalogue, then refresh it. A failed refresh keeps the entry."""
    paths.check_id(catalog_id, "a catalogue id")
    if isinstance(source, dict) and source.get("type") == "file":
        if isinstance(source.get("path"), str) and source["path"]:
            source = {**source, "path": os.path.abspath(os.path.expanduser(source["path"]))}
    with _changing():
        catalogs, _ = _configured()
        if any(item["id"] == catalog_id for item in catalogs):
            raise DoughjoError("conflict", f"there is already a catalogue {catalog_id!r}")
        item = {"id": catalog_id, "source": _catalog_source(source)}
        # The user's own catalogues come before the built-in one.
        at = next((index for index, other in enumerate(catalogs)
                   if other["source"]["type"] == "bundled"), len(catalogs))
        catalogs.insert(at, item)
        _store(catalogs)
    return {"catalog": item, "status": _answer(item, offline=False)[0]}


def remove(catalog_id: str) -> dict:
    with _changing():
        catalogs, _ = _configured()
        kept = [item for item in catalogs if item["id"] != catalog_id]
        if len(kept) == len(catalogs):
            raise DoughjoError("not_found", f"there is no catalogue {catalog_id!r}")
        _store(kept)
    with contextlib.suppress(OSError):  # a cache that cannot be reached is not read either
        _cache_file(catalog_id).unlink(missing_ok=True)
    return {"removed": catalog_id, "catalogs": kept}


# --- reading catalogues ----------------------------------------------------------------

def _cache_file(catalog_id: str) -> Path:
    return gitsource.cache_home() / "catalogs" / f"{catalog_id}.json"


def _cached(item: dict) -> dict:
    """What the last refresh of this very source left behind; empty if nothing usable."""
    try:
        record = jsonio.load(_cache_file(item["id"]))
    except DoughjoError:
        return {}
    if not isinstance(record, dict) or record.get("source") != item["source"]:
        return {}
    return record


def _fetch_git(item: dict) -> dict:
    """Refresh the cache of a Git catalogue and return the new record."""
    source = item["source"]
    try:
        cache = gitsource.cache_path(source["url"])
        commit, body = gitsource.use(
            source["url"], source["ref"], cache,
            lambda commit: gitsource.read_file(cache, commit, source["path"], MAX_BYTES))
        # Only a usable catalogue replaces the cached one. Its text is kept as it came: written
        # out again, a deeply nested value would grow far beyond the limit.
        _parse(jsonio.decode(body, MAX_BYTES, "the catalogue"), item, commit)
        record = {"source": source, "commit": commit, "text": body.decode(), "failure": None,
                  "fetched_at": datetime.now(timezone.utc).isoformat()}
    except DoughjoError as error:
        kind = (error.details or {}).get("status", "invalid")
        # What the author now publishes is unusable: serving the old list would hide that.
        kept = {} if kind == "invalid" else _cached(item)
        record = {**kept, "source": source, "failure": _failure(kind, error.message)}
    except OSError as error:
        record = {**_cached(item), "source": source,
                  "failure": _failure("unavailable", f"cannot read the repository: {error}")}
    try:
        jsonio.write_atomic(_cache_file(item["id"]), record)
    except (OSError, DoughjoError) as error:
        trouble = f"cannot write the cache: {error}"
        failure = record["failure"]
        if failure and failure["kind"] == "invalid":
            # The old list is known to have been replaced: it is not served, and goes if it can.
            with contextlib.suppress(OSError):
                _cache_file(item["id"]).unlink(missing_ok=True)
            message = f"{failure['message'][:MAX_FAILURE // 2]}\n{trouble}"
            record = {"source": source, "failure": _failure("invalid", message)}
        else:
            # Only what is cached can be installed from, so only that is listed.
            record = {**_cached(item), "source": source,
                      "failure": _failure("unavailable", trouble)}
    return record


def _failure(kind: str, message: str) -> dict:
    return {"kind": kind, "message": message[:MAX_FAILURE]}


def _answer(item: dict, offline: bool) -> tuple:
    """``(status report, entries)`` of one configured catalogue."""
    source = item["source"]
    report = {"id": item["id"], "type": source["type"], "status": "fresh", "fetched_at": None,
              "commit": None, "failure": None, "warnings": []}
    entries, read = [], None
    if source["type"] == "git":
        record = _cached(item) if offline else _fetch_git(item)
        if not record:
            record = {"failure": {"kind": "not_fetched",
                                  "message": "not fetched yet; run 'doughjo catalog refresh'"}}
        report.update(failure=record.get("failure"), commit=record.get("commit"),
                      fetched_at=record.get("fetched_at"))
        if "text" in record:
            def read():
                return jsonio.decode(record["text"].encode(), MAX_BYTES, "the catalogue")
    else:
        def read():
            path = BUILTIN if source["type"] == "bundled" else source["path"]
            return jsonio.load(path, MAX_BYTES)
    usable = False
    if read:
        try:
            entries, report["warnings"] = _parse(read(), item, report["commit"])
            usable = True
        except DoughjoError as error:
            kind = "unavailable" if error.code == "not_found" else "invalid"
            report["failure"] = _failure(kind, error.message)
    if report["failure"]:
        kind = report["failure"]["kind"]
        if usable:
            report["status"] = "stale"
        else:
            report["status"] = kind if kind in ("invalid", "auth_failed") else "unavailable"
    return report, entries


_ENTRY_REQUIRED = {"id": bundle._id, "title": bundle._language_map, "version": bundle._version,
                   "source": bundle._mapping}
_ENTRY_OPTIONAL = {"description": bundle._text_or_map,
                   "subjects": bundle._list_of(bundle._string)}
# What is shown beside the source a user is asked to trust, and what it may hold that is
# invisible: a description may have lines.
_DISPLAYED = (("title", ""), ("description", "\n"), ("subjects", ""))


def _disguised(entry: dict, where: str) -> list:
    """Problems with characters that would disguise what an entry shows."""
    problems = []
    for key, allowed in _DISPLAYED:
        value = entry.get(key, [])
        if isinstance(value, str):
            texts = [value]
        else:
            texts = [*value.values()] if isinstance(value, dict) else value
        if any(jsonio.has_hidden(text, allowed) for text in texts):
            problems.append(f"{where}/{key}: has hidden characters (control or text direction)")
    return problems


def _location(source: dict, item: dict, commit) -> dict:
    """Where the bundle of an entry is, for the catalogue ``item`` that lists it."""
    kind = source.get("type")
    catalog = item["source"]
    if kind == "git":
        return _git_source(source, ".")
    if kind == "relative":
        _keys(source, ("path",))
        relative = gitsource.check_path(source["path"])
        if catalog["type"] == "git":
            joined = posixpath.join(posixpath.dirname(catalog["path"]), relative)
            return {"type": "git", "url": catalog["url"], "ref": catalog["ref"],
                    "path": gitsource.check_path(joined), "commit": commit}
        within = os.path.dirname(BUILTIN if catalog["type"] == "bundled" else catalog["path"])
        return {"type": "local", "path": posixpath.normpath(posixpath.join(within, relative)),
                "within": within, "relative": relative}
    if kind == "local":
        if catalog["type"] != "file":
            raise DoughjoError("invalid", "only a catalogue file of yours may name a local path")
        _keys(source, ("path",))
        path = _absolute(source["path"])
        if gitsource.SHELL_ACTIVE.intersection(path):
            raise DoughjoError("invalid", f"quotes, '$', '`' and '\\' are not allowed: {path!r}")
        return {"type": "local", "path": path}
    raise DoughjoError("invalid", "the source of a bundle has type relative, git or local")


def _parse(document, item: dict, commit) -> tuple:
    """``(entries, warnings)``. A faulty entry is skipped; a faulty catalogue is ``invalid``."""
    def refuse(why):
        raise DoughjoError("invalid", f"the catalogue {why}")

    if not isinstance(document, dict):
        refuse("is not a JSON object")
    version = document.get("catalog_version")
    if type(version) is not int or version != VERSION:
        refuse(f"has catalog_version {version!r:.80}; this version of doughjo reads {VERSION}")
    listed = document.get("bundles")
    if not isinstance(listed, type([])):
        refuse("has no list 'bundles'")
    entries, warnings, seen = [], [], set()
    for number, raw in enumerate(listed):
        report = bundle._Report()
        where = f"bundles/{number}"
        known = raw
        if isinstance(raw, dict):
            known = {key: value for key, value in raw.items()
                     if key in _ENTRY_REQUIRED or key in _ENTRY_OPTIONAL}
            warnings += [f"{where}: the unknown key {key!r} is ignored"
                         for key in raw if key not in known]
        bundle._fields(report, known, where, _ENTRY_REQUIRED, _ENTRY_OPTIONAL)
        problems = [f"{f['path']}: {f['message']}" for f in report.sorted()]
        problems = problems or _disguised(known, where)
        if not problems:
            try:
                location = _location(known["source"], item, commit)
            except DoughjoError as error:
                problems = [f"{where}: {error.message}"]
        if problems:
            warnings.append(f"entry skipped: {'; '.join(problems)}")
            continue
        if known["id"] in seen:
            refuse(f"lists {known['id']!r} twice")
        seen.add(known["id"])
        entry = {"subjects": [], **known, "location": location}
        del entry["source"]
        entries.append(entry)
    return entries, _bounded(warnings)


def _bounded(warnings):
    """Warnings quote what an author wrote, so their number and length are limited."""
    shown = [text if len(text) <= MAX_WARNING else f"{text[:MAX_WARNING]}..."
             for text in warnings[:MAX_WARNINGS]]
    if len(warnings) > MAX_WARNINGS:
        shown.append(f"{len(warnings) - MAX_WARNINGS} more warnings are not shown")
    return shown


def _collect(offline: bool, only=None) -> tuple:
    """``(bundle records with their location, status reports)`` in configuration order."""
    catalogs, _ = _configured()
    if only is not None:
        catalogs = [item for item in catalogs if item["id"] == only]
        if not catalogs:
            raise DoughjoError("not_found", f"there is no catalogue {only!r}")
    records, reports = [], []
    for item in catalogs:
        report, entries = _answer(item, offline)
        reports.append(report)
        for entry in entries:
            records.append({**entry, "catalog": item["id"], "status": report["status"],
                            "source": source_string(entry["location"])})
    count = {}
    for record in records:
        count[record["id"]] = count.get(record["id"], 0) + 1
    for record in records:
        record["conflict"] = count[record["id"]] > 1
    return records, reports


def discover(offline: bool = False) -> dict:
    records, reports = _collect(offline)
    for record in records:
        del record["location"]
    return {"bundles": records, "sources": reports}


def refresh(catalog_id: str | None = None) -> dict:
    return {"sources": _collect(False, catalog_id)[1]}


def status() -> dict:
    """What the last refresh found, without fetching anything."""
    return {"sources": _collect(True)[1]}


def find(bundle_id: str, catalog_id: str | None = None) -> dict:
    """The one entry for ``bundle_id``, from what is on disk.

    All catalogues are read, so that ``conflict`` is true even when ``catalog_id`` names one.
    """
    records, reports = _collect(True)
    if catalog_id is not None:
        reports = [report for report in reports if report["id"] == catalog_id]
        if not reports:
            raise DoughjoError("not_found", f"there is no catalogue {catalog_id!r}")
        records = [record for record in records if record["catalog"] == catalog_id]
    found = [record for record in records if record["id"] == bundle_id]
    if not found:
        unheard = [r for r in reports if r["failure"]]
        hint = "; some catalogues have not answered, see 'doughjo catalog status'"
        raise DoughjoError("not_found", f"no catalogue lists the bundle {bundle_id!r}"
                           f"{hint if unheard else ''}", {"sources": unheard})
    if len(found) > 1:
        raise DoughjoError(
            "conflict",
            f"{len(found)} catalogues list {bundle_id!r}; say which one with --catalog",
            [{"catalog": r["catalog"], "source": r["source"]} for r in found])
    return found[0]
