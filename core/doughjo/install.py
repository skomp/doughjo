"""Install verified snapshots of bundles into a workspace and check them for updates.

``root`` is the ``.doughjo`` directory of a workspace. A snapshot is
``bundles/<id>/<version>-<digest12>/`` with ``provenance.json`` and ``content/``. It is built
under a staging name beside them and renamed into place, so it is there completely or not
at all. Each installation holds a lock on its own staging directory, so that others leave it
alone; the lock of ``bundles/`` is held only while such directories are made or removed.
"""

import contextlib
import fcntl
import os
import posixpath
import re
import shutil
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import bundle, catalog, gitsource, jsonio, paths
from .errors import DoughjoError

_STAGING = ".staging-"
_LOCK = ".lock"
_PROVENANCE = "provenance.json"
_DIGEST = re.compile(r"[0-9a-f]{64}")


# --- the workspace directory -----------------------------------------------------------

def _workspace(root) -> Path:
    root = Path(root)
    if root.is_symlink():  # the directories above it may be
        raise DoughjoError("invalid", f"the workspace directory {root} may not be a symlink")
    if not root.is_dir():
        raise DoughjoError("not_found", f"there is no Doughjo workspace: {root} does not exist")
    return root


def _lock_file(bundles: Path):
    """The lock of the staging directories, never opened through a link."""
    path = bundles / _LOCK
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
        return os.fdopen(os.open(path, flags, 0o600), "ab")
    except OSError as error:
        raise DoughjoError("invalid", f"cannot use the lock {path}: {error.strerror}") from None


def _locked_directory(directory: Path, how: int) -> int:
    """A descriptor of ``directory`` that holds its lock."""
    descriptor = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, how)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _clean(root: Path) -> None:
    """Remove the staging directories of installations that did not end."""
    bundles = paths.contained(root, "bundles")
    if not any(bundles.glob(f"{_STAGING}*")):
        return
    with _lock_file(bundles) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Listed now: one seen before the lock may have been finished since.
        for stale in [*bundles.glob(f"{_STAGING}*")]:
            if stale.is_symlink() or not stale.is_dir():
                stale.unlink(missing_ok=True)
                continue
            try:
                held = _locked_directory(stale, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, FileNotFoundError):
                continue  # an installation is using it, or has just published it
            try:
                # Its installation may have ended between the opening and the locking.
                with contextlib.suppress(FileNotFoundError):
                    shutil.rmtree(stale)
            finally:
                os.close(held)


@contextlib.contextmanager
def _staging(root: Path):
    """A new directory to build a snapshot in; gone afterwards unless it was renamed."""
    bundles = paths.contained(root, "bundles")
    bundles.mkdir(mode=0o700, exist_ok=True)
    _clean(root)
    with _lock_file(bundles) as lock:  # nobody cleans between making it and holding it
        fcntl.flock(lock, fcntl.LOCK_EX)
        directory = Path(tempfile.mkdtemp(prefix=_STAGING, dir=bundles))
        held = _locked_directory(directory, fcntl.LOCK_EX)
    try:
        yield directory
    finally:
        try:
            if directory.exists():
                shutil.rmtree(directory)
        finally:
            os.close(held)


def _sync(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _seal(directory: Path) -> None:
    """Make every file read-only and everything durable."""
    for current, _, files in os.walk(directory):
        for name in files:
            path = Path(current) / name
            path.chmod(0o444)
            _sync(path)
        _sync(Path(current))


# --- getting the files of a bundle -----------------------------------------------------

def _copy(source: Path, destination: Path) -> None:
    """Copy a local bundle, without the ``.git`` at its top."""
    bundle.load(source)  # refuses links, special files and too much before anything is read
    destination.mkdir()
    for current, directories, files in os.walk(source.resolve()):
        relative = Path(current).relative_to(source.resolve())
        if relative == Path("."):
            directories[:] = [name for name in directories if name != ".git"]
            files = [name for name in files if name != ".git"]
        for name in directories:
            (destination / relative / name).mkdir()
        for name in files:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(Path(current) / name, flags), "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise DoughjoError("invalid", f"{name} is not a regular file")
                (destination / relative / name).write_bytes(stream.read(bundle.MAX_BYTES + 1))


def _materialise(location: dict, destination: Path) -> tuple:
    """Put the files at ``location`` into ``destination``; the valid bundle and its commit."""
    commit = None
    if location["type"] == "git":
        url = gitsource.canonical(location["url"])
        cache = gitsource.cache_path(url)
        limits = gitsource.Limits(bundle.MAX_FILES, bundle.MAX_BYTES)

        def export(commit):
            gitsource.export(cache, commit, location["path"], destination, limits)

        commit, _ = gitsource.use(url, location["ref"], cache, export, location.get("commit"))
    else:
        if "within" in location:
            source = paths.contained(location["within"], location["relative"])
        else:
            source = Path(location["path"])
        _copy(source, destination)
    return bundle.load(destination), commit


def _check_id(loaded: bundle.Bundle, expected: str) -> None:
    found = loaded.manifest["id"]
    if found != expected:
        raise DoughjoError("invalid", f"the source holds the bundle {found!r}, not {expected!r}")


def _version_warnings(loaded: bundle.Bundle, record: dict) -> list:
    version = loaded.manifest["version"]
    if version == record["version"]:
        return []
    return [f"the catalogue says version {record['version']}, the bundle is {version}"]


def _require_trust(given, source: str, location: dict) -> None:
    if given != source:
        raise DoughjoError(
            "untrusted_source",
            "this source is not trusted yet. If you trust it, pass --trust-source with exactly "
            f"this string: {source}",
            {"source": source, "url": location.get("url"), "ref": location.get("ref"),
             "path": location["path"]})


# --- snapshots -------------------------------------------------------------------------

def _provenance(catalog_id: str, loaded: bundle.Bundle, location: dict, commit) -> dict:
    git = location["type"] == "git"
    return {
        "schema_version": 1,
        "bundle": {"id": loaded.manifest["id"], "version": loaded.manifest["version"],
                   "digest": loaded.digest},
        "catalog": catalog_id, "source": catalog.source_string(location),
        "type": location["type"], "url": location.get("url") if git else None,
        "ref": location.get("ref") if git else None, "commit": commit,
        "path": location["path"],
        "installed_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
    }


def _read_provenance(snapshot: Path) -> dict:
    """The provenance of a snapshot directory; ``corrupt`` unless it is consistent."""
    corrupt = DoughjoError("corrupt", f"the provenance in {snapshot} is damaged")
    try:
        record = jsonio.load(paths.contained(snapshot, _PROVENANCE))
        named = record["bundle"]
        git = record["type"] == "git"
        strings = [record["source"], record["path"], record["catalog"], record["installed_at"],
                   named["id"], named["version"], named["digest"]]
        if git:
            strings += [record["url"], record["ref"], record["commit"]]
        sound = (
            record["type"] in ("git", "local") and record["schema_version"] == 1
            and all(isinstance(value, str) for value in strings)
            and (git or (record["url"], record["ref"], record["commit"]) == (None, None, None))
            and record["source"] == catalog.source_string(record)
            and snapshot.name == f"{named['version']}-{named['digest'][:12]}"
            and snapshot.parent.name == named["id"])
    except (DoughjoError, KeyError, TypeError):
        raise corrupt from None
    if not sound:
        raise corrupt
    return record


def _snapshot(root: Path, bundle_id: str, version: str, digest: str) -> Path:
    paths.check_id(bundle_id, "a bundle id")
    if not isinstance(version, str) or not bundle._SEMVER.fullmatch(version):
        raise DoughjoError("invalid", f"not a version: {version!r}")
    if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
        raise DoughjoError("invalid", f"not a digest: {digest!r}")
    return paths.contained(root, f"bundles/{bundle_id}/{version}-{digest[:12]}")


def load(root, bundle_id: str, version: str, digest: str) -> bundle.Bundle:
    """The installed bundle, after checking that its files are still those of ``digest``.

    One that is unchanged and cannot be read is ``unsupported_version``: another version of
    this program installed it.
    """
    snapshot = _snapshot(_workspace(root), bundle_id, version, digest)
    if not snapshot.is_dir():
        raise DoughjoError("not_found", f"{bundle_id} {version} is not installed")
    corrupt = DoughjoError(
        "corrupt", f"the installed bundle in {snapshot} was changed after its installation")
    if _read_provenance(snapshot)["bundle"]["digest"] != digest:
        raise corrupt
    try:
        loaded = bundle.load(snapshot / "content")
    except DoughjoError as error:
        try:
            unchanged = bundle.tree_digest(snapshot / "content") == digest
        except DoughjoError:  # with a file that was never installed
            unchanged = False
        if not unchanged or not error.details:
            raise corrupt from None
        faults = [f for f in error.details if f["level"] == "error"]
        # The version explains the others.
        first = next((f for f in faults if f["path"].endswith("#/schema_version")), faults[0])
        raise DoughjoError(
            "unsupported_version", f"the installed bundle {bundle_id} {version} is not damaged, "
            f"but this version of doughjo cannot read it: {first['path']}: {first['message']}",
            error.details) from None
    if loaded.digest != digest:
        raise corrupt
    return loaded


def _existing(root: Path, key: list, target: Path) -> dict:
    """The provenance of a snapshot that is already there, after checking its files."""
    try:
        load(root, *key)
        return _read_provenance(target)
    except DoughjoError as error:
        raise DoughjoError(
            "corrupt", f"{error.message}; delete the directory {target} and install again"
        ) from None


def _publish(root: Path, staging: Path, record: dict) -> tuple:
    """Rename the staged snapshot into place; ``(provenance, whether it was there already)``."""
    key = [record["bundle"][name] for name in ("id", "version", "digest")]
    target = _snapshot(root, *key)
    if target.exists():
        return _existing(root, key, target), True
    jsonio.write_atomic(staging / _PROVENANCE, record)
    _seal(staging)
    try:
        if not target.parent.is_dir():
            target.parent.mkdir(mode=0o700, exist_ok=True)
            _sync(target.parent.parent)
        os.rename(staging, target)
    except BaseException as error:
        if isinstance(error, OSError) and target.is_dir():  # another installation was first
            return _existing(root, key, target), True
        with contextlib.suppress(OSError):  # only if it is empty
            target.parent.rmdir()
        raise
    _sync(target.parent)
    return record, False


def _children(directory: Path) -> list:
    """What is in ``directory``, in order; nothing if it is no directory or has just gone."""
    try:
        return sorted(directory.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []


def _problem(directory: Path, bundle_id: str, message: str) -> dict:
    return {"bundle": {"id": bundle_id}, "installed_at": "", "directory": str(directory),
            "problem": message}


def installed(root) -> list:
    """The provenance of every snapshot; what is damaged is listed with its ``problem``."""
    root = _workspace(root)
    _clean(root)
    found = []
    # Staging directories, whose names start with a dot, are never entered: they may vanish.
    holders = [entry for entry in _children(paths.contained(root, "bundles"))
               if not entry.name.startswith(".")]
    for holder in holders:
        try:
            snapshots = _children(holder)
        except OSError as error:
            found.append(_problem(holder, holder.name, f"cannot read {holder}: {error.strerror}"))
            continue
        for snapshot in snapshots:
            try:
                found.append(_read_provenance(snapshot))
            except DoughjoError as error:
                found.append(_problem(snapshot, holder.name, error.message))
    return sorted(found, key=lambda r: (r["bundle"]["id"], r["installed_at"]))


def _current(root: Path, bundle_id: str, selected: dict | None) -> dict:
    """The provenance of the ``selected`` snapshot, or without one of the newest."""
    records = [r for r in installed(root) if r["bundle"]["id"] == bundle_id]
    if not records:
        raise DoughjoError("not_found", f"the bundle {bundle_id!r} is not installed")
    if selected:
        for record in records:
            if record["bundle"] == selected:
                return record
        raise DoughjoError("corrupt", f"the selected snapshot of {bundle_id!r} is damaged or "
                           "gone; select or install one again")
    if "problem" in records[-1]:  # sorted by time, and a damaged one has none
        raise DoughjoError("corrupt", records[-1]["problem"])
    return records[-1]


# --- commands --------------------------------------------------------------------------

def inspect(root, bundle_id: str, catalog_id: str | None = None) -> dict:
    """A catalogue entry and whether its source is installed; nothing is fetched."""
    records = installed(root)
    entry = catalog.find(bundle_id, catalog_id)
    del entry["location"]
    here = [{**r["bundle"], "installed_at": r["installed_at"]} for r in records
            if r.get("source") == entry["source"] and r["bundle"]["id"] == bundle_id]
    return {**entry, "installed": bool(here), "installations": here}


def resolve(bundle_id: str, catalog_id: str | None = None) -> dict:
    """Fetch and validate the bundle of an entry, and keep nothing."""
    entry = catalog.find(bundle_id, catalog_id)
    with tempfile.TemporaryDirectory(prefix="doughjo-") as directory:
        loaded, commit = _materialise(entry["location"], Path(directory) / "content")
        _check_id(loaded, bundle_id)
        return {"id": bundle_id, "version": loaded.manifest["version"], "digest": loaded.digest,
                "commit": commit, "source": entry["source"], "catalog": entry["catalog"],
                "warnings": _version_warnings(loaded, entry)}


def _elsewhere(kept: dict) -> str:
    return f"these files were installed before, from {kept['source']}"


def install(root, bundle_id: str, *, catalog_id: str | None = None, trust_source,
            publishing=contextlib.nullcontext) -> dict:
    """Install the bundle of a catalogue entry whose source the user agreed to.

    It is fetched and checked first. ``publishing()`` is held only while the snapshot is put
    in its place, so a lock given there does not last as long as a fetch.
    """
    root = _workspace(root)
    entry = catalog.find(bundle_id, catalog_id)
    _require_trust(trust_source, entry["source"], entry["location"])
    with _staging(root) as staging:
        loaded, commit = _materialise(entry["location"], staging / "content")
        _check_id(loaded, bundle_id)
        warnings = _version_warnings(loaded, entry)
        record = _provenance(entry["catalog"], loaded, entry["location"], commit)
        with publishing():
            kept, reused = _publish(root, staging, record)
    if kept["source"] != record["source"]:
        warnings.append(_elsewhere(kept))
    return {**kept, "reused": reused, "warnings": warnings}


def _recorded_location(record: dict) -> dict:
    keys = ("type", "url", "ref", "path") if record["type"] == "git" else ("type", "path")
    return {key: record[key] for key in keys}


def _files(loaded: bundle.Bundle) -> dict:
    return {path.relative_to(loaded.root).as_posix(): path.read_bytes()
            for path in loaded.root.rglob("*")
            if path.is_file() and path.relative_to(loaded.root).parts[0] != ".git"}


def _changes(old: bundle.Bundle, new: bundle.Bundle) -> dict:
    """The files that differ, by what the manifest of either version calls them."""
    kinds = {}
    for manifest in (old.manifest, new.manifest):
        for kind, names in (("recipes", manifest["baseline_recipes"]),
                            ("workflow", manifest.get("workflows") or [manifest["workflow"]]),
                            ("references", manifest.get("references", [])),
                            ("knowledge", manifest["knowledge"]),
                            ("schemas", [manifest["recipe_schema"],
                                         manifest["evaluation_schema"]])):
            for name in names:
                kinds[posixpath.normpath(PurePosixPath(name).as_posix())] = kind
    before, after = _files(old), _files(new)
    changes = {kind: {"added": [], "changed": [], "removed": []}
               for kind in ("recipes", "workflow", "references", "knowledge", "schemas", "other")}
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) == after.get(name):
            continue
        how = "added" if name not in before else "removed" if name not in after else "changed"
        changes[kinds.get(name, "other")][how].append(name)
    return changes


def _comparison(record: dict, old: bundle.Bundle, new: bundle.Bundle, commit) -> dict:
    return {
        "id": record["bundle"]["id"], "source": record["source"],
        "installed": {"version": record["bundle"]["version"], "digest": old.digest,
                      "commit": record["commit"]},
        "available": {"version": new.manifest["version"], "digest": new.digest, "commit": commit},
        "up_to_date": old.digest == new.digest,
        "changes": _changes(old, new),
    }


def check_update(root, bundle_id: str, selected: dict | None = None) -> dict:
    """Compare a snapshot with what its own recorded source holds now.

    It is the ``selected`` one, given by id, version and digest, or without it the newest.
    """
    root = _workspace(root)
    record = _current(root, bundle_id, selected)
    old = load(root, *(record["bundle"][name] for name in ("id", "version", "digest")))
    with tempfile.TemporaryDirectory(prefix="doughjo-") as directory:
        new, commit = _materialise(_recorded_location(record), Path(directory) / "content")
        _check_id(new, bundle_id)
        return _comparison(record, old, new, commit)


def update(root, bundle_id: str, *, trust_source, selected: dict | None = None,
           publishing=contextlib.nullcontext) -> dict:
    """Install what the recorded source holds now, beside the versions already there.

    ``publishing()`` is held as in ``install``.
    """
    root = _workspace(root)
    record = _current(root, bundle_id, selected)
    location = _recorded_location(record)
    _require_trust(trust_source, record["source"], location)
    old = load(root, *(record["bundle"][name] for name in ("id", "version", "digest")))
    warnings = []
    with _staging(root) as staging:
        new, commit = _materialise(location, staging / "content")
        _check_id(new, bundle_id)
        result = _comparison(record, old, new, commit)
        if result["up_to_date"]:
            provenance = record
        else:
            entry = _provenance(record["catalog"], new, location, commit)
            with publishing():
                provenance = _publish(root, staging, entry)[0]
            if provenance["source"] != entry["source"]:
                warnings.append(_elsewhere(provenance))
    return {**result, "provenance": provenance, "warnings": warnings}
