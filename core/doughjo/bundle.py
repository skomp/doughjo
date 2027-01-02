"""Load and validate a bundle directory. The format is described in docs/bundle-format.md.

A finding is ``{"level": "error" | "warning", "path", "message"}``, where ``path`` is a file
of the bundle, with ``#/a/pointer`` for a value inside a JSON file. At most ``MAX_FINDINGS``
are listed, errors first to be kept, followed by one that says how many are left out.

Every file is checked by ``lstat`` before any is opened, and read once: the bytes that are
parsed are the bytes the digest covers. A checker takes ``(report, value, at)``, reports
what is wrong with ``value`` and returns whether it may be used.
"""

import difflib
import hashlib
import os
import posixpath
import re
import stat
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from . import jsonio, paths, picture, schema
from .errors import DoughjoError

SCHEMA_VERSION = 1
MANIFEST_VERSIONS = (1, 2)  # from 2 on a bundle has a list of workflows, and references
MAX_FILES = 2000
MAX_BYTES = 20 * 1024 * 1024
MAX_FINDINGS = 200
MAX_PATH = 255
MAX_PICTURES = 3  # of one recipe, step or preparation
# How much of a key, and of the whole pointer, a finding quotes: an author may make them huge.
MAX_KEY = 80
MAX_POINTER = 400
MANIFEST = "bundle.json"
ALLOWED_SUFFIXES = (".json", ".md", ".txt", *picture.SUFFIXES)
TOP_LEVEL_FILES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "NOTICE", ".gitignore",
                   ".gitattributes")
_TEXT_SUFFIXES = (".md", ".txt")
FORMULAS = ("bakers_percent", "none")
# Recipes people make themselves; a bundle may not ship one, so a release never takes their id.
PERSONAL_PREFIX = "my-"
STATUSES = ("hypothesis", "tested", "historical")
QUESTION_KINDS = ("text", "number", "choice")

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{1,8})*")
# No room for a sentence: a file name stands in lines that people and models read.
_FILE_NAME = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*(/[A-Za-z0-9._][A-Za-z0-9._-]*)*")
_NUMERIC = r"(0|[1-9][0-9]*)"
_SHA256 = re.compile(r"[0-9a-f]{64}")
# A link target in Markdown: inline, a reference definition, or an HTML "src". Every
# repetition is bounded, so that no text makes the search slow.
_LINK = re.compile(
    r"""\]\([ \t\n]{0,8}(<[^<>\n]{1,255}>|[^<>\s)]{1,255})"""
    r"""|^[ ]{0,3}\[[^\]\n]{1,255}\]:[ \t]{0,8}(<[^<>\n]{1,255}>|\S{1,255})"""
    r"""|\bsrc=["']([^"'<>\n]{1,255})["']""", re.MULTILINE)
_URL = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]+)?([/?#]\S*)?")
_SEMVER = re.compile(
    rf"{_NUMERIC}\.{_NUMERIC}\.{_NUMERIC}(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?")


@dataclass(frozen=True)
class Bundle:
    """A bundle without errors. Its JSON values are as written: no defaults are filled in."""

    manifest: dict
    workflows: dict  # by id, in the order of the manifest
    references: dict  # by id
    recipes: list
    recipe_schema: dict
    evaluation_schema: dict
    profile_questions: dict | None
    digest: str
    root: Path

    @property
    def only_workflow(self) -> dict | None:
        """That of a bundle of version 1; in any other a recipe names its workflow."""
        return next(iter(self.workflows.values())) if self.manifest["schema_version"] == 1 else None


def load(path) -> Bundle:
    loaded, findings = examine(path)
    if loaded is None:
        raise refusal(findings)
    return loaded


def validate(path) -> list[dict]:
    """Every finding that one run can reach, sorted by path."""
    return examine(path)[1]


def refusal(findings: list[dict]) -> DoughjoError:
    errors = sum(finding["level"] == "error" for finding in findings)
    at_least = "at least " if len(findings) > MAX_FINDINGS else ""
    return DoughjoError("invalid", f"the bundle has {at_least}{errors} error(s)", findings)


def check_recipe(recipe, workflow: dict, recipe_schema: dict, *, digest_required: bool,
                 version: int = 1, references=None) -> list:
    """Findings about one recipe for a bundle's ``workflow`` and ``recipe_schema``.

    A recipe shipped in a bundle has no ``bundle.digest``; one in a workspace needs it. With
    ``version`` 2, the ``schema_version`` of the manifest, it may name its ``workflow``, which
    must be this one, and a reference in ``based_on``; a shipped one has to name the workflow.
    It is one of the ids ``references``, if they are given. A shipped one may have ``pictures``
    too. That ``bundle`` names a particular bundle, and that the files of its pictures are
    there, is the caller's to check. Paths start with ``recipe``.
    """
    report = _Report()
    if _supported(report, recipe, "recipe"):
        _check_hidden(report, recipe, "recipe")
        links = {} if version == 1 else {
            "workflow": _id_of("workflow", [workflow["id"]]),
            "based_on": _id if references is None else _id_of("reference", references),
            **({} if digest_required else {"pictures": _pictures(_string)})}
        _check_recipe(report, recipe, "recipe", workflow, recipe_schema, digest_required, links)
    return report.sorted()


def tree_digest(path) -> str:
    """SHA-256 over ``relative-path NUL sha256(content) LF`` records, sorted by path."""
    report = _Report()
    files, _ = _read_tree(_directory(path), report)
    if report.failed:
        raise refusal(report.sorted())
    return _digest(files)


def contents(loaded: Bundle) -> dict[str, bytes]:
    """``{relative path: content}`` of a bundle, which is still the one that was loaded."""
    report = _Report()
    files, _ = _read_tree(loaded.root, report)
    if _digest(files) != loaded.digest:
        raise DoughjoError("corrupt", f"the bundle in {loaded.root} was changed just now")
    return files


def examine(path) -> tuple[Bundle | None, list[dict]]:
    """The bundle, or ``None`` if a finding is an error, together with all findings."""
    root = _directory(path)
    report = _Report()
    files, unusable = _read_tree(root, report)
    loaded = None
    if files is not None:
        loaded = _Reader(root, files, unusable, report).bundle()
    return (None if report.failed else loaded), report.sorted()


def _directory(path) -> Path:
    root = Path(path)
    try:
        if root.is_dir():
            return root.resolve()
    except OSError as error:
        raise DoughjoError("invalid", f"cannot read {path}: {error.strerror}") from None
    raise DoughjoError("not_found", f"no such bundle directory: {path}")


def _digest(files: dict[str, bytes]) -> str:
    records = hashlib.sha256()
    for name in sorted(files):  # code point order is UTF-8 byte order
        content = hashlib.sha256(files[name]).hexdigest()
        records.update(f"{name}\0{content}\n".encode("utf-8"))
    return records.hexdigest()


class _Report:
    def __init__(self):
        self.findings = []
        self.failed = False

    def error(self, at, message):
        self.failed = True
        self.findings.append({"level": "error", "path": at, "message": message})

    def warning(self, at, message):
        self.findings.append({"level": "warning", "path": at, "message": message})

    def sorted(self):
        def place(finding):
            return finding["path"], finding["message"]

        found = sorted(self.findings, key=place)
        left_out = len(found) - MAX_FINDINGS
        if left_out <= 0:
            return found
        kept = sorted(found, key=lambda f: f["level"] != "error")[:MAX_FINDINGS]
        notice = f"the list was cut: {left_out} more findings are not shown"
        return sorted(kept, key=place) + [{"level": "warning", "path": ".", "message": notice}]


def _printable(name: str) -> str:
    """A file name as text that can be written out, whatever bytes it is made of."""
    return jsonio.visible(os.fsencode(name).decode("utf-8", "backslashreplace"))


def _read_tree(root: Path, report):
    """``{relative path: content}`` of the usable files, and the paths of the others.

    Both are ``None`` when the bundle is over a limit; then nothing has been opened.
    A ``.git`` directory or file at the top belongs to the repository, not to the bundle.
    """
    usable, unusable = [], set()
    count = total = 0
    pending = [""]
    while pending:
        prefix = pending.pop()
        try:
            with os.scandir(root / prefix) as scan:
                entries = sorted(scan, key=lambda entry: entry.name)
        except OSError as error:
            report.error(_printable(prefix) or ".", f"cannot be read: {error.strerror}")
            continue
        for entry in entries:
            name = prefix + entry.name
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as error:
                report.error(_printable(name), f"cannot be read: {error.strerror}")
                unusable.add(name)
                continue
            if name == ".git" and (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                continue
            count += 1
            if count > MAX_FILES:
                report.error(".", f"the bundle has more than {MAX_FILES} files and directories")
                return None, None
            if stat.S_ISDIR(info.st_mode):
                pending.append(name + "/")
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
            problem = _file_problem(name, info.st_mode)
            if problem:
                unusable.add(name)
                report.error(_printable(name), problem)
            else:
                usable.append(name)
    if total > MAX_BYTES:
        report.error(".", f"the bundle is larger than {MAX_BYTES} bytes")
        return None, None
    files = {}
    for name in usable:
        try:
            handle = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(handle, "rb") as stream:
                files[name] = stream.read(MAX_BYTES + 1)
        except OSError as error:
            unusable.add(name)
            report.error(name, f"cannot be read: {error.strerror}")
    return files, unusable


def _file_problem(name: str, mode: int) -> str | None:
    if os.fsencode(name).decode("utf-8", "backslashreplace") != name:
        return "the file name is not UTF-8"
    if jsonio.has_hidden_in_name(name):
        return "the file name has hidden characters or unusual spaces"
    if not _FILE_NAME.fullmatch(name):
        return ("a file name may have only the letters a-z and A-Z, digits, '.', '_' and '-', and "
                "neither it nor a directory may begin with '-'")
    if stat.S_ISLNK(mode):
        return "is a symlink"
    if not stat.S_ISREG(mode):
        return "is not a regular file"
    if mode & 0o111:
        return "is executable"
    if PurePosixPath(name).suffix not in ALLOWED_SUFFIXES and name not in TOP_LEVEL_FILES:
        return f"this file type is not allowed; allowed are {' '.join(ALLOWED_SUFFIXES)}"
    return None


# --- checkers --------------------------------------------------------------------------

def _child(at: str, key) -> str:
    key = str(key)
    if len(key) > MAX_KEY:
        key = f"{key[:MAX_KEY]}..."
    token = jsonio.visible(key).replace("~", "~0").replace("/", "~1")
    pointer = f"{at}/{token}" if "#" in at else f"{at}#/{token}"
    return pointer if len(pointer) <= MAX_POINTER else f"{pointer[:MAX_POINTER]}..."


def _check_hidden(report, value, at):
    """No text or key of a JSON value may hold characters that disguise what is shown.

    A pointer is built only for what is at fault, and the search ends once there are more
    faults than a report shows: a small file can hold very many values under huge keys.
    """
    problem = "hidden characters (control or text direction)"
    stack = [(None, iter([(None, value)]))]  # (key of a container, what is left of it)

    def place(key):
        pointer = at
        for step in [*(entered for entered, _ in stack[1:]), key]:
            if step is not None:  # the value itself has no key
                pointer = _child(pointer, step)
        return pointer

    found = 0
    while stack and found <= MAX_FINDINGS:
        for key, item in stack[-1][1]:
            if isinstance(key, str) and jsonio.has_hidden(key):
                report.error(place(key), f"the key has {problem}")
                found += 1
            if isinstance(item, str):
                if jsonio.has_hidden(item, "\n\t"):
                    report.error(place(key), f"has {problem}")
                    found += 1
            elif isinstance(item, (dict, list)):
                inside = item.items() if isinstance(item, dict) else enumerate(item)
                stack.append((key, iter(inside)))
                break
            if found > MAX_FINDINGS:
                break
        else:
            stack.pop()


def _shown(value) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:60] + "..."


def _rule(holds, message):
    def check(report, value, at):
        if holds(value):
            return True
        report.error(at, message)
        return False
    return check


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_id(value) -> bool:
    try:
        paths.check_id(value, "id")
    except DoughjoError:
        return False
    return True


_string = _rule(_is_text, "must be a non-empty text")
_boolean = _rule(lambda v: isinstance(v, bool), "must be true or false")
_mapping = _rule(lambda v: isinstance(v, dict), "must be an object")
_number = _rule(schema.is_number, "must be a number")
_not_negative = _rule(lambda v: schema.is_number(v) and v >= 0, "must be a number of at least 0")
_positive = _rule(lambda v: schema.is_number(v) and v > 0, "must be a number greater than 0")
_counting = _rule(lambda v: type(v) is int and schema.is_number(v) and v >= 1, "must be a whole number of at least 1")
_id = _rule(_is_id, "must be an id: 1 to 64 of a-z, 0-9 and '-', not starting with '-'")
_name = _rule(lambda v: isinstance(v, str) and bool(_NAME.fullmatch(v)),
              "must be a name: 1 to 64 of a-z, 0-9, '_' and '-', starting with a-z or 0-9")
_version = _rule(lambda v: isinstance(v, str) and len(v) <= 64 and bool(_SEMVER.fullmatch(v)),
                 "must be a semantic version such as 1.0.0, at most 64 characters")


def _is_day(value) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value  # which other forms are not
    except (TypeError, ValueError):
        return False


_day = _rule(_is_day, "must be a day that exists, as YYYY-MM-DD")
_url = _rule(lambda v: isinstance(v, str) and bool(_URL.fullmatch(v)),
             "must be https:// and a host of a-z, 0-9, '.' and '-', with no user name before it "
             "and no spaces; a host with other letters is written in its xn-- form")


def _one_of(*options):
    return _rule(lambda v: any(type(v) is type(o) and v == o for o in options),
                 f"must be one of {', '.join(map(str, options))}")


def _id_of(kind, ids):
    """The id of something the bundle has. ``None`` among ``ids`` stands for one not known."""
    if None in ids:
        return _id
    listed = ", ".join(ids) or "the bundle has none"
    if len(listed) > MAX_POINTER:
        listed = f"{listed[:MAX_POINTER]}..."
    return _rule(lambda v: isinstance(v, str) and v in ids,
                 f"must be the id of a {kind}: {listed}")


def _or_null(check):
    return lambda report, value, at: value is None or check(report, value, at)


def _list_of(check, non_empty=False):
    def check_list(report, value, at):
        if not isinstance(value, list):
            report.error(at, "must be a list")
            return False
        if non_empty and not value:
            report.error(at, "must not be empty")
            return False
        results = [check(report, item, _child(at, index)) for index, item in enumerate(value)]
        return all(results)
    return check_list


def _map_of(check):
    """An object whose keys are names."""
    def check_map(report, value, at):
        if not _mapping(report, value, at):
            return False
        results = []
        for key, item in value.items():
            here = _child(at, key)
            results += [_name(report, key, here), check(report, item, here)]
        return all(results)
    return check_map


def _fields(report, value, at, required: dict, optional: dict | None = None) -> dict:
    """Check an object key by key; returns the entries that passed."""
    if not _mapping(report, value, at):
        return {}
    known = {**required, **(optional or {})}
    good = {}
    for key, item in value.items():
        if key not in known:
            close = difflib.get_close_matches(key, known, n=1)
            hint = f"; did you mean {close[0]!r}?" if close else ""
            report.error(_child(at, key), f"unknown key{hint}")
        elif known[key](report, item, _child(at, key)):
            good[key] = item
    for key in required:
        if key not in value:
            report.error(_child(at, key), "required key is missing")
    return good


def _object(required: dict, optional: dict | None = None):
    def check(report, value, at):
        before = len(report.findings)
        _fields(report, value, at, required, optional)
        return len(report.findings) == before
    return check


def _language_map(report, value, at):
    if not isinstance(value, dict):
        report.error(at, 'must be a language map such as {"en": "..."}')
        return False
    good = True
    if "en" not in value:
        report.error(at, "a language map needs 'en'")
        good = False
    for code, text in value.items():
        if not _LANGUAGE.fullmatch(code):
            report.error(_child(at, code), "is not a language code such as 'en' or 'de'")
            good = False
        elif not _string(report, text, _child(at, code)):
            good = False
    return good


def _text_or_map(report, value, at):
    """Text that people also write themselves, in their own single language."""
    check = _language_map if isinstance(value, dict) else _string
    return check(report, value, at)


_scalar = _rule(lambda v: isinstance(v, bool) or schema.is_number(v) or _is_text(v),
                "must be a number, a non-empty text, true or false")


def _settings(report, value, at):
    if not _mapping(report, value, at):
        return False
    results = []
    for key, item in value.items():
        here = _child(at, key)
        check = _number if key == "temperature_c" else _scalar
        if key.startswith("temperature") and key != "temperature_c":
            # Only this one is compared with what equipment can stand.
            report.error(here, "a temperature is given as temperature_c, in °C")
            results.append(False)
        else:
            results += [_name(report, key, here), check(report, item, here)]
    return all(results)


def _titles_of_values(report, value, at):
    """What people see for each text that a setting can have: any text, so not only names."""
    if not _mapping(report, value, at):
        return False
    results = []
    for text, title in value.items():
        here = _child(at, text)
        results += [_string(report, text, here), _language_map(report, title, here)]
    return all(results)


def _titled_settings(report, value, at):
    """The map ``settings`` of a workflow."""
    before = len(report.findings)
    if not _map_of(_mapping)(report, value, at):
        return False
    for key, entry in value.items():
        # Whatever is said of it, everything that reads temperature_c takes it as °C.
        unit = _one_of("C") if key == "temperature_c" else _string
        _fields(report, entry, _child(at, key), {"title": _language_map},
                {"values": _titles_of_values, "unit": unit})
    return len(report.findings) == before


def _check_titled(report, settings, declared, at):
    """Every setting and every text it is set to must have a title, once there are any."""
    for key, value in settings.items():
        here = _child(at, key)
        if key not in declared:
            report.error(here, f"there is no title for {key!r} in settings")
        elif isinstance(value, str) and value not in declared[key].get("values", {}):
            report.error(here, f"there is no title for the value {_shown(value)} of {key!r} in "
                         "settings")


def _can_be_shown(value) -> bool:
    """Whether a value of a formula can stand behind a title: one value, or a range."""
    if isinstance(value, dict):
        return set(value) == {"min", "max"} and all(map(schema.is_number, value.values()))
    return isinstance(value, bool) or schema.is_number(value) or _is_text(value)


def _check_optional_equipment(report, good, at):
    """What is used when present may not also be what is needed."""
    needed = good.get("equipment", [])
    for index, name in enumerate(good.get("optional_equipment", [])):
        if name in needed:
            report.error(_child(_child(at, "optional_equipment"), index),
                         f"{name!r} is also in equipment")


def _duration(report, value, at):
    before = len(report.findings)
    good = _fields(report, value, at, {"min": _not_negative, "max": _not_negative},
                   {"earliest": _not_negative})
    if "min" in good:
        if "max" in good and good["min"] > good["max"]:
            report.error(at, "min must not be greater than max")
        if good.get("earliest", good["min"]) > good["min"]:
            report.error(at, "earliest must not be greater than min")
    return len(report.findings) == before


def _pictures(file):
    """The pictures of a recipe, a step or a preparation; ``file`` checks what one names."""
    one = _object({"file": file, "alt": _text_or_map, "credit": _text_or_map,
                   "licence": _text_or_map}, {"caption": _text_or_map, "source": _url})

    def check(report, value, at):
        if isinstance(value, list) and len(value) > MAX_PICTURES:
            report.error(at, f"there may be at most {MAX_PICTURES} pictures here")
            return False
        return _list_of(one)(report, value, at)
    return check


def _published(report, value, at):
    """An ingredient of a reference: as it was published, and if possible as a number."""
    _fields(report, value, at, {"name": _text_or_map, "as_published": _string},
            {"amount": _not_negative, "unit": _string})
    if isinstance(value, dict) and ("amount" in value) != ("unit" in value):
        report.error(at, "amount and unit are given together or not at all")
    return True


def _supported(report, value, at, versions=(SCHEMA_VERSION,)) -> bool:
    """Whether the keys of a file can be read at all: a later version may mean other things."""
    if not isinstance(value, dict) or "schema_version" not in value:
        return True
    version = value["schema_version"]
    if type(version) is int and version in versions:
        return True
    newer = type(version) is int and version > max(versions)
    report.error(_child(at, "schema_version"),
                 f"unsupported schema_version {_shown(version)}; "
                 f"this version of doughjo reads {' or '.join(map(str, versions))}"
                 + (", so a newer one is needed" if newer else ""))
    return False


def _declared(items, key="id") -> list[str]:
    """The ids a list declares, including those of entries that are faulty otherwise."""
    if not isinstance(items, list):
        return []
    return [item[key] for item in items
            if isinstance(item, dict) and isinstance(item.get(key), str)]


def _unique(report, ident, at, seen: set):
    if ident in seen:
        report.error(at, f"{ident!r} is used twice")
    seen.add(ident)


def _order(workflow) -> tuple:
    """The step ids in order, and which step each preparation serves; ``None`` if unknown."""
    raw = workflow if isinstance(workflow, dict) else {}
    steps = _declared(raw.get("steps")) if isinstance(raw.get("steps"), list) else None
    preparations = raw.get("preparations")
    if not isinstance(preparations, list):
        return steps, None
    return steps, {p["id"]: p.get("before_step") for p in preparations
                   if isinstance(p, dict) and isinstance(p.get("id"), str)}


def _table(workflow, key) -> dict:
    """What the object ``key`` of a workflow defines, by name; nothing if it is none."""
    table = workflow.get(key) if isinstance(workflow, dict) else None
    return table if isinstance(table, dict) else {}


def _used_equipment(workflow) -> set:
    used = set()
    for key in ("steps", "preparations"):
        items = workflow.get(key) if isinstance(workflow, dict) else None
        for item in items if isinstance(items, list) else []:
            for kind in ("equipment", "optional_equipment"):
                names = item.get(kind) if isinstance(item, dict) else None
                if isinstance(names, list):
                    used.update(n for n in names if isinstance(n, str))
    return used


def _passes(check, value) -> bool:
    report = _Report()
    check(report, value, "")
    _check_hidden(report, value, "")
    return not report.failed


# --- the files of a bundle -------------------------------------------------------------

class _Reader:
    """Reads the manifest and what it names, out of the bytes already read."""

    def __init__(self, root, files, unusable, report):
        self.root = root
        self.files = files
        self.unusable = unusable
        self.report = report
        self.named = {MANIFEST}
        self.looked_at = set()  # the pictures
        self.pictures = {}  # the key of that name with its checker, where it is allowed

    def bundle(self) -> Bundle | None:
        report = self.report
        if MANIFEST not in self.files:
            if MANIFEST not in self.unusable:
                report.error(MANIFEST, "is missing")
            return None
        parsed = self.versioned(MANIFEST, MANIFEST_VERSIONS)
        if parsed is None:
            return None
        manifest = parsed[0]
        raw = manifest if isinstance(manifest, dict) else {}
        several = raw.get("schema_version") == 2
        if not several:
            for key in ("workflows", "references"):
                if key in raw:
                    report.error(_child(MANIFEST, key), "needs schema_version 2")
            # The rest is read as it is meant, so that nothing else is said for this one reason.
            several = "workflows" in raw and "workflow" not in raw
        if several:
            self.pictures = {"pictures": _pictures(self.picture)}
        else:  # the release before knows neither
            for name in self.files:
                if name.endswith(".webp"):
                    report.error(name, "a .webp picture needs schema_version 2")
        workflow_list = {"workflows": _list_of(_string, non_empty=True)}
        good = _fields(report, manifest, MANIFEST, {
            "id": _id, "version": _version, "schema_version": _one_of(*MANIFEST_VERSIONS),
            "name": _language_map, "recipe_schema": _string,
            **(workflow_list if several else {"workflow": _string}),
            "baseline_recipes": _list_of(_string, non_empty=True),
            "knowledge": _list_of(_string), "evaluation_schema": _string,
            "coach_instructions": _string,
        }, {"profile_questions": _string, "references": _list_of(_string),
            **({} if several else workflow_list)})

        def named_by(key):
            if key not in good:
                return None
            return self.file(good[key], _child(MANIFEST, key), (".json",))

        roles, doubtful = {}, set()  # file -> what it was listed as; the files with two roles

        def listed_by(key, suffixes, role=None):
            """The files the list ``key`` names, each once; ``None`` for what names none, or one
            that has another role.
            """
            refs, names = raw.get(key, []), {}
            for index, ref in enumerate(refs if isinstance(refs, list) else [None]):
                at = _child(_child(MANIFEST, key), index)
                name = self.file(ref, at, suffixes) if _is_text(ref) else None  # reported already
                if role and name is not None:
                    if name in names:
                        report.error(at, f"this {role} is listed twice")
                    elif roles.setdefault(name, role) != role:
                        report.error(at, f"is already listed as a {roles[name]}")
                        doubtful.add(name)
                        name = None
                names[name] = None
            return list(names)

        # Before any file is read: one listed in two roles is not read at all, since it is not
        # known what it is meant to be.
        json_files = (".json",)
        workflow_files = listed_by("workflows", json_files, "workflow")
        if not several:
            workflow_files = [named_by("workflow")]
            roles[workflow_files[0]] = "workflow"
        reference_files = listed_by("references", json_files, "reference")
        recipe_files = listed_by("baseline_recipes", json_files, "recipe")
        workflow_files, reference_files, recipe_files = (
            [None if name in doubtful else name for name in names]
            for names in (workflow_files, reference_files, recipe_files))

        read = [(name, self.workflow(name)) for name in workflow_files or [None]]
        self.same_in_all(read)
        workflows = self.by_id(read)
        references = self.by_id([(name, self.reference(name)) for name in reference_files])
        links = {"workflow": _id_of("workflow", workflows), **self.pictures} if several else {}
        if several or "references" in raw:
            links["based_on"] = _id_of("reference", references)
        recipe_schema = self.schema(named_by("recipe_schema"))
        evaluation_schema = self.schema(named_by("evaluation_schema"))
        questions = self.profile_questions(named_by("profile_questions"))

        recipes, seen = [], set()
        for name in recipe_files:
            recipes.append(self.recipe(name, good, workflows, links, recipe_schema, seen))
        if several:
            self.unused_workflows(read, workflows, recipes)

        texts = listed_by("knowledge", _TEXT_SUFFIXES)
        if "coach_instructions" in good:
            texts.append(self.file(good["coach_instructions"],
                                   _child(MANIFEST, "coach_instructions"), _TEXT_SUFFIXES))
        for name in texts:
            if name is not None:
                self.text(name)

        self.name_linked_images()
        self.warn_about_unnamed_files()
        if report.failed:
            return None
        return Bundle(manifest, workflows, references, recipes, recipe_schema,
                      evaluation_schema, questions, _digest(self.files), self.root)

    def file(self, ref: str, at: str, suffixes) -> str | None:
        """The name under which the file ``ref`` was read, or ``None`` with a finding."""
        if len(ref) > MAX_PATH:  # before walking it, which takes long for a long path
            self.report.error(at, f"a path has at most {MAX_PATH} characters")
            return None
        try:
            target = paths.contained(self.root, ref)
        except DoughjoError as error:
            self.report.error(at, error.message)
            return None
        name = target.relative_to(self.root).as_posix()
        if name in self.unusable:  # reported already
            return None
        if name not in self.files:
            self.report.error(at, f"no such file in the bundle: {_shown(ref)}")
        elif PurePosixPath(name).suffix not in suffixes:
            self.report.error(at, f"must name a {' or '.join(suffixes)} file")
        else:
            self.named.add(name)
            return name
        return None

    def picture(self, report, value, at) -> bool:
        """What ``file`` of a picture names. What is wrong with the file itself is said once."""
        name = self.file(value, at, picture.SUFFIXES) if _string(report, value, at) else None
        if name is not None and name not in self.looked_at:
            self.looked_at.add(name)
            problem = picture.problem(self.files[name], PurePosixPath(name).suffix)
            if problem:
                report.error(name, problem)
        return name is not None

    def json(self, name: str) -> tuple | None:
        """``(value,)``, so that a file holding ``null`` differs from an unreadable one."""
        try:
            value = jsonio.decode(self.files[name], source=name)
        except DoughjoError as error:
            self.report.error(name, error.message)
            return None
        _check_hidden(self.report, value, name)
        return (value,)

    def text(self, name: str):
        try:
            content = self.files[name].decode("utf-8")
        except UnicodeDecodeError:
            self.report.error(name, "is not UTF-8")
            return
        # A byte order mark at the start is how some editors save a file.
        if jsonio.has_hidden(content.removeprefix(chr(0xFEFF)), "\n\r\t"):
            self.report.error(name, "has hidden characters (control or text direction)")

    def schema(self, name: str | None) -> dict | None:
        parsed = None if name is None else self.json(name)
        if parsed is None:
            return None
        try:
            schema.check_schema(parsed[0])
        except DoughjoError as error:
            self.report.error(name, error.message)
            return None
        return parsed[0]

    def versioned(self, name: str | None, versions=(SCHEMA_VERSION,)) -> tuple | None:
        parsed = None if name is None else self.json(name)
        if parsed is None or not _supported(self.report, parsed[0], name, versions):
            return None
        return parsed

    def profile_questions(self, name: str | None) -> dict | None:
        parsed = self.versioned(name)
        if parsed is None:
            return None
        report = self.report
        option = _object({"id": _id, "title": _language_map})
        seen = set()

        def question(report, value, at):
            good = _fields(report, value, at,
                           {"id": _id, "question": _language_map,
                            "kind": _one_of(*QUESTION_KINDS)},
                           {"options": _list_of(option, non_empty=True), "why": _language_map})
            if "id" in good:
                _unique(report, good["id"], _child(at, "id"), seen)
            if "kind" in good:
                if good["kind"] == "choice" and "options" not in value:
                    report.error(_child(at, "options"), "a choice question needs options")
                elif good["kind"] != "choice" and "options" in value:
                    report.error(_child(at, "options"), "only a choice question has options")
            options = value.get("options") if isinstance(value, dict) else None
            ids = set()
            for index, entry in enumerate(options if isinstance(options, list) else []):
                if isinstance(entry, dict) and _is_id(entry.get("id")):
                    here = _child(_child(_child(at, "options"), index), "id")
                    _unique(report, entry["id"], here, ids)
            return True

        _fields(report, parsed[0], name,
                {"schema_version": _one_of(SCHEMA_VERSION), "questions": _list_of(question)})
        return parsed[0]

    def by_id(self, read: list) -> dict:
        """``{id: value}`` of ``(file, value)`` pairs, with the key ``None`` for an id not known,
        and the value ``None`` if two have the id, since it cannot be told which one is meant.
        """
        found = {}
        for name, value in read:
            ident = value.get("id") if isinstance(value, dict) else None
            ident = ident if _is_id(ident) else None
            if ident in found and ident is not None:
                self.report.error(_child(name, "id"), f"{ident!r} is used twice")
            found[ident] = None if ident in found else value
        return found

    def reference(self, name: str | None):
        """A formula that others published. It has no steps, so it cannot be planned."""
        parsed = self.versioned(name)
        if parsed is None:
            return None
        _fields(self.report, parsed[0], name, {
            "schema_version": _one_of(SCHEMA_VERSION), "id": _id, "title": _text_or_map,
            "publisher": _string, "source": _string, "read_on": _day,
            "ingredients": _list_of(_published, non_empty=True),
            "parameters": _list_of(_object({"name": _text_or_map, "as_published": _string})),
            "not_stated": _list_of(_text_or_map),
        }, {"url": _url, "notes": _list_of(_text_or_map)})
        return parsed[0]

    def workflow(self, name: str | None):
        parsed = self.versioned(name)
        if parsed is None:
            return None
        report, workflow = self.report, parsed[0]
        raw = workflow if isinstance(workflow, dict) else {}
        operations = raw.get("operations")
        measurements = raw.get("measurements")
        phase_ids = _declared(raw.get("phases"))
        step_ids = _declared(raw.get("steps"))
        phase_at = {ident: index for index, ident in reversed(list(enumerate(phase_ids)))}
        step_at = {ident: index for index, ident in reversed(list(enumerate(step_ids)))}
        steps_known = isinstance(raw.get("steps"), list)
        used_ids, seen_phases = set(), set()
        titled = _titled_settings(_Report(), raw.get("settings"), name) and raw["settings"]
        latest = 0  # the furthest phase any step has reached

        def defined(kind, table):
            def check(report, value, at):
                if not _name(report, value, at):
                    return False
                if isinstance(table, dict) and value not in table:
                    report.error(at, f"there is no {kind} {value!r} in {kind}s")
                    return False
                return True
            return check

        def a_step(report, value, at):
            if not _id(report, value, at) or not steps_known:
                return False
            if value not in step_at:
                report.error(at, f"there is no step {value!r} in steps")
                return False
            return True

        def measurement(report, value, at):
            good = _fields(report, value, at, {"title": _language_map, "unit": _string},
                           {"minimum": _number, "maximum": _number})
            if "minimum" in good and "maximum" in good and good["minimum"] > good["maximum"]:
                report.error(at, "minimum must not be greater than maximum")
            return True

        def phase(report, value, at):
            good = _fields(report, value, at, {"id": _id, "title": _language_map})
            if "id" in good:
                _unique(report, good["id"], _child(at, "id"), seen_phases)
            return True

        def step(report, value, at):
            nonlocal latest
            good = _fields(report, value, at, {
                "id": _id, "phase": _id, "operation": defined("operation", operations),
                "title": _language_map, "instruction": _language_map,
            }, {
                "passive": _boolean, "optional": _boolean, "duration_minutes": _duration,
                "readiness": _list_of(_language_map), "check_in": _language_map,
                "equipment": _list_of(_name), "settings": _settings,
                "measurements": _list_of(defined("measurement", measurements)),
                "optional_equipment": _list_of(_name), **self.pictures,
            })
            _check_optional_equipment(report, good, at)
            if titled is not False:
                _check_titled(report, good.get("settings", {}), titled, _child(at, "settings"))
            if "id" in good:
                _unique(report, good["id"], _child(at, "id"), used_ids)
            if "phase" in good and phase_ids:
                if good["phase"] not in phase_at:
                    report.error(_child(at, "phase"), f"there is no phase {good['phase']!r} in phases")
                else:
                    position = phase_at[good["phase"]]
                    if position < latest:
                        report.error(
                            _child(at, "phase"),
                            f"phase {good['phase']!r} comes before {phase_ids[latest]!r} of an "
                            "earlier step; steps follow the order of phases")
                    latest = max(latest, position)
            return True

        def preparation(report, value, at):
            start = {}

            def start_at(report, value, at):
                start.update(_fields(report, value, at,
                                     {"step": a_step, "offset_minutes": _not_negative}))
                return True

            good = _fields(report, value, at, {
                "id": _id, "title": _language_map, "duration_minutes": _positive,
                "start_at": start_at, "before_step": a_step,
            }, {"instruction": _language_map, "equipment": _list_of(_name),
                "optional_equipment": _list_of(_name), "settings": _settings,
                **self.pictures})
            _check_optional_equipment(report, good, at)
            if titled is not False:
                _check_titled(report, good.get("settings", {}), titled, _child(at, "settings"))
            if "id" in good:
                _unique(report, good["id"], _child(at, "id"), used_ids)
            if "before_step" in good and "step" in start and "offset_minutes" in start:
                first = step_at[start["step"]]
                served = step_at[good["before_step"]]
                if first > served or (first == served and start["offset_minutes"] > 0):
                    report.error(_child(at, "start_at"), "starts after the step it serves begins")
            return True

        _fields(report, workflow, name, {
            "schema_version": _one_of(SCHEMA_VERSION), "id": _id, "title": _language_map,
            "formula": _one_of(*FORMULAS),
            "operations": _map_of(_object({"title": _language_map})),
            "measurements": _map_of(measurement),
            "phases": _list_of(phase, non_empty=True),
            "steps": _list_of(step, non_empty=True),
            "preparations": _list_of(preparation),
        }, {"equipment": _map_of(_object({"title": _language_map}, {"heated": _boolean})),
            "settings": _titled_settings, "emergency": _list_of(_language_map, non_empty=True)})
        used = _used_equipment(raw)
        for equipment in _table(raw, "equipment"):
            if equipment not in used and _NAME.fullmatch(equipment):
                report.warning(_child(_child(name, "equipment"), equipment),
                               "no step or preparation uses this equipment")
        return workflow

    def same_in_all(self, read: list):
        """A name means one thing in all workflows: a profile knows equipment by its name only."""
        for key, fields in (("equipment", {"title": _language_map, "heated": _boolean}),
                            ("measurements", {"unit": _string}), ("settings", {"unit": _string})):
            first = {}  # (name, field) -> (the file that has it first, its value)
            for name, workflow in read:
                for thing, entry in _table(workflow, key).items():
                    if not isinstance(entry, dict) or not _NAME.fullmatch(thing):
                        continue
                    for field, check in fields.items():
                        value = entry.get(field, True if field == "heated" else None)
                        if (key, thing) == ("settings", "temperature_c"):
                            check = _one_of("C")
                        if not _passes(check, value):  # left out, or reported already
                            continue
                        where, other = first.setdefault((thing, field), (name, value))
                        if value != other:
                            self.report.error(
                                _child(_child(_child(name, key), thing), field),
                                f"is not the same as in {where}; a name means one thing in "
                                "all workflows")
        declared = {}  # name -> the file that declares it first
        for name, workflow in read:
            for thing in filter(_NAME.fullmatch, _table(workflow, "equipment")):
                declared.setdefault(thing, name)
        for name, workflow in read:
            table = workflow.get("equipment", {}) if isinstance(workflow, dict) else None
            if isinstance(table, dict):
                for thing in (_used_equipment(workflow) - table.keys()) & declared.keys():
                    self.report.error(_child(_child(name, "equipment"), thing), "is used here "
                                      f"and declared in {declared[thing]}, but not here")

    def unused_workflows(self, read: list, workflows: dict, recipes: list):
        used = [r.get("workflow") if isinstance(r, dict) else None for r in recipes]
        known = list(workflows)
        if None in known or not all(ident in known for ident in used):  # reported already
            return
        for name, workflow in read:
            if workflow["id"] not in used:
                self.report.warning(name, "no baseline recipe uses this workflow")

    def recipe(self, name, manifest, workflows, links, recipe_schema, seen):
        parsed = self.versioned(name)
        if parsed is None:
            return None
        report, recipe = self.report, parsed[0]
        raw = recipe if isinstance(recipe, dict) else {}
        ident = raw.get("workflow")
        if "workflow" in links:
            workflow = workflows.get(ident) if isinstance(ident, str) else None
        else:
            [workflow] = workflows.values()
        _check_recipe(report, recipe, name, workflow, recipe_schema, False, links)
        named = raw.get("bundle")
        for key in ("id", "version"):
            found = named.get(key) if isinstance(named, dict) else None
            if key in manifest and _is_text(found) and found != manifest[key]:
                report.error(_child(_child(name, "bundle"), key),
                             f"must be {manifest[key]!r}, as in {MANIFEST}")
        ident, revision = raw.get("id"), raw.get("revision")
        if _is_id(ident) and ident.startswith(PERSONAL_PREFIX):
            report.error(_child(name, "id"), f"ids that start with {PERSONAL_PREFIX!r} are for "
                         "the recipes people make themselves")
        if _is_id(ident) and type(revision) is int:
            if (ident, revision) in seen:
                report.error(_child(name, "id"),
                             f"recipe {ident!r} revision {_shown(revision)} is used twice")
            seen.add((ident, revision))
        return recipe

    def name_linked_images(self):
        for name, body in self.files.items():
            if not name.endswith(".md"):
                continue
            for match in _LINK.finditer(body.decode("utf-8", "ignore")):
                link = match[match.lastindex].strip("<>")
                link = unquote(link.partition("#")[0].partition("?")[0])
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), link))
                if target in self.files and target.endswith(picture.SUFFIXES):
                    self.named.add(target)

    def warn_about_unnamed_files(self):
        for name in self.files.keys() - self.named:
            exempt = name == "README.md" or name in TOP_LEVEL_FILES
            if not exempt and not name.startswith(("examples/", "tests/")):
                self.report.warning(name, f"not named by {MANIFEST}, so nothing reads it")


def _check_recipe(report, recipe, at, workflow, recipe_schema, digest_required, links):
    """The envelope of a recipe, and its ``formula`` object against ``recipe_schema``.

    ``workflow`` and ``recipe_schema`` are ``None`` where the bundle's files are too faulty to
    tell, or the recipe names no workflow there is; what depends on them is then left unchecked.
    ``links`` are the checkers of ``workflow``, ``based_on`` and ``pictures``, empty in a bundle
    of version 1.
    With that of ``workflow`` an ingredient may have ``in_pieces`` too.
    """
    ingredient_ids = set()
    steps, serves = _order(workflow)
    step_ids = None if steps is None else set(steps)
    preparation_ids = None if serves is None else set(serves)

    def reference(report, value, at):
        required = {"id": _string, "version": _string}
        if digest_required:
            required["digest"] = _rule(
                lambda v: isinstance(v, str) and bool(_SHA256.fullmatch(v)),
                "must be a SHA-256 digest: 64 hex digits, lowercase")
        elif isinstance(value, dict) and "digest" in value:
            report.error(_child(at, "digest"), "must not have a digest; leave it out")
            value = {key: item for key, item in value.items() if key != "digest"}
        _fields(report, value, at, required)
        return True

    def ingredient(report, value, at):
        good = _fields(report, value, at, {
            "id": _id, "name": _text_or_map, "role": _name, "mass_g": _not_negative,
            "optional": _boolean}, {"in_pieces": _boolean} if "workflow" in links else {})
        if "id" in good:
            _unique(report, good["id"], _child(at, "id"), ingredient_ids)
        return True

    def override(duration, **more):
        return _object({}, {"instruction": _text_or_map, "duration_minutes": duration,
                            "settings": _settings, **more})

    def start_of(preparation_id):
        def check(report, value, at):
            good = _fields(report, value, at,
                           {"step": _string, "offset_minutes": _not_negative})
            if "step" not in good or steps is None:
                return True
            first, served = good["step"], serves.get(preparation_id)
            if first not in steps:
                report.error(_child(at, "step"), f"there is no step {first!r:.80}")
            elif served in steps and "offset_minutes" in good:
                after = steps.index(first) - steps.index(served)
                if after > 0 or (after == 0 and good["offset_minutes"] > 0):
                    report.error(at, "starts after the step it serves begins")
            return True
        return check

    # A step takes a range of time, a preparation one number, as in the workflow.
    of_step = override(_duration)
    of_unknown = override(lambda report, value, at: True,
                          start_at=lambda report, value, at: True)

    def overrides(report, value, at):
        if not _mapping(report, value, at):
            return False
        for step_id, change in value.items():
            if step_ids is not None and step_id in step_ids:
                check = of_step
            elif preparation_ids is not None and step_id in preparation_ids:
                check = override(_positive, start_at=start_of(step_id))
            elif step_ids is None or preparation_ids is None:
                check = of_unknown
            else:
                report.error(_child(at, step_id), f"there is no step or preparation {step_id!r}")
                continue
            check(report, change, _child(at, step_id))
        return True

    def formula_titles(report, value, at):
        values = recipe.get("formula")
        if not _map_of(_object({"title": _text_or_map}, {"unit": _string}))(report, value, at):
            return False
        for key in value if isinstance(values, dict) else ():
            if key not in values:
                report.error(_child(at, key), f"there is no {key!r} in formula")
            elif not _can_be_shown(values[key]):
                report.error(_child(at, key), "only a number, a text, true or false, or an "
                             "object of just the numbers min and max can have a title")
        return True

    good = _fields(report, recipe, at, {
        "schema_version": _one_of(SCHEMA_VERSION), "id": _id, "revision": _counting,
        "parent_revision": _or_null(_counting), "bundle": reference,
        "title": _text_or_map, "goal": _text_or_map, "status": _one_of(*STATUSES),
        "hypothesis": _or_null(_text_or_map), "changes": _list_of(_text_or_map),
        "ingredients": _list_of(ingredient, non_empty=True),
        "pieces": _or_null(_object({"count": _counting, "target_mass_g": _positive})),
        "formula": _mapping, "step_overrides": overrides, "sources": _list_of(_string),
    }, {"formula_titles": formula_titles, **links, **(
        {"derived_from": _object({"id": _id, "revision": _counting})} if digest_required else {})})

    if ("workflow" in links and not digest_required
            and isinstance(recipe, dict) and "workflow" not in recipe):
        links["workflow"](report, None, _child(at, "workflow"))  # says which ones there are

    parent, revision = good.get("parent_revision"), good.get("revision")
    if parent is not None and revision is not None and parent >= revision:
        report.error(_child(at, "parent_revision"), "must be an earlier revision")

    ingredients = good.get("ingredients")
    percent = isinstance(workflow, dict) and workflow.get("formula") == "bakers_percent"
    if percent and ingredients:
        flours = [i for i in ingredients if isinstance(i, dict) and i.get("role") == "flour"]
        counted = [i for i in flours if i.get("in_pieces") is not False]
        # A flour whose mass is faulty is reported as such, not as missing.
        if not any(not (schema.is_number(i.get("mass_g")) and i["mass_g"] >= 0)
                   or i["mass_g"] > 0 for i in counted):
            report.error(_child(at, "ingredients"),
                         "bakers_percent needs an ingredient with role 'flour' and some mass"
                         + (", without in_pieces false" if len(counted) < len(flours) else ""))

    if "formula" in good and recipe_schema is not None:
        _against_schema(report, good["formula"], recipe_schema, _child(at, "formula"))


def _against_schema(report, value, rules, at):
    try:
        found = schema.faults(value, rules)
    except DoughjoError as error:
        report.error(at, error.message)
        return
    for pointer, problem in found:
        report.error(at + pointer, problem)
