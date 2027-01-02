"""The workspace of one person: its lock, profile, recipes and selected bundle.

A workspace is a directory that holds ``.doughjo``. No parent directory is ever searched.
Every change is made under ``Workspace.lock``, which is taken before the lock of ``bundles/``
and reads ``workspace.json`` again, so that no change acts on what was true before it.
Reading needs no lock, since every record is replaced as a whole. What people wrote is kept
as it is and never interpreted.
"""

import contextlib
import fcntl
import os
import re
import shutil
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import bundle, install, jsonio, paths, schema, timeutil
from .errors import DoughjoError

SCHEMA_VERSION = 1
LOCK_TIMEOUT = 10
DIRECTORY = ".doughjo"
UNKNOWN_REASONS = ("not_measured", "unavailable", "not_asked", "not_known")

_REMOVE = "$remove"
_EQUIPMENT_KEYS = ("available", "max_temperature_c", "note")
_REVISION_FILE = re.compile(r"([1-9][0-9]*)\.json")


def unknown(reason: str) -> dict:
    """The stored form of a value nobody knows."""
    return {"value": None, "unknown_reason": reason}


def is_unknown(value) -> bool:
    return (isinstance(value, dict) and set(value) == {"value", "unknown_reason"}
            and value["value"] is None and value["unknown_reason"] in UNKNOWN_REASONS)


def _invalid(message: str, details=None) -> DoughjoError:
    return DoughjoError("invalid", message, details)


# --- the workspace ---------------------------------------------------------------------

class Workspace:
    def __init__(self, path: Path, info: dict):
        self.path = path  # the directory the person chose
        self.root = path / DIRECTORY
        self.info = info  # workspace.json

    @contextlib.contextmanager
    def lock(self):
        """The one lock for changes. It is not reentrant."""
        path = self.root / "lock"
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise _invalid(f"cannot use the lock {path}: {error.strerror}") from None
        try:
            deadline = time.monotonic() + LOCK_TIMEOUT
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise DoughjoError(
                            "conflict", f"another doughjo command is changing {self.root} and "
                            f"did not finish within {LOCK_TIMEOUT} seconds; nothing was "
                            "changed, try again") from None
                    time.sleep(0.05)
            self.info = _read_info(self)
            yield
        finally:
            os.close(descriptor)

    def now(self) -> str:
        """The time in the zone of the workspace, in UTC if that is unknown."""
        zone = self.info["timezone"]
        moment = datetime.now(timezone.utc) if is_unknown(zone) else timeutil.now(zone)
        return moment.isoformat(timespec="seconds")

    def directory(self, relative: str) -> Path:
        """``root / relative`` as a directory for personal records, made if it is not there."""
        target = paths.contained(self.root, relative)
        current = self.root
        for part in target.relative_to(self.root).parts:
            current = current / part
            if not current.is_dir():
                current.mkdir(mode=0o700)
                current.chmod(0o700)
                _sync(current.parent)
        return target

    def read(self, relative: str):
        """The record at ``relative``, ``None`` if there is none, ``corrupt`` if unreadable."""
        path = paths.contained(self.root, relative)
        try:
            return jsonio.load(path)
        except DoughjoError as error:
            if error.code == "not_found":
                return None
            raise DoughjoError("corrupt", f"the record {path} is damaged: {error.message}") from None

    def selected(self) -> dict | None:
        return self.info["selected_bundle"]


def _sync(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def init(path, language: str | None = None, timezone: str | None = None) -> dict:
    """Create ``.doughjo`` in the directory ``path``, completely or not at all."""
    path = Path(path)
    if not path.is_dir():
        raise DoughjoError("not_found", f"no such directory: {path}")
    if language is not None and not bundle._LANGUAGE.fullmatch(language):
        raise _invalid(f"not a language code such as 'en' or 'de': {language!r:.40}")
    if timezone is not None:
        timeutil.now(timezone)
    root = path / DIRECTORY
    exists = DoughjoError("conflict", f"there is already a {DIRECTORY} in {path}")
    if os.path.lexists(root):
        raise exists
    info = {
        "id": uuid.uuid4().hex, "schema_version": SCHEMA_VERSION,
        "language": unknown("not_asked") if language is None else language,
        "timezone": unknown("not_asked") if timezone is None else timezone,
        "selected_bundle": None,
    }
    try:
        _create(path, root, info, exists)
    except OSError as error:
        raise _invalid(f"the folder {path} cannot be written: {error.strerror}") from None
    return info


def _create(path: Path, root: Path, info: dict, exists: DoughjoError) -> None:
    """Make ``root`` with its first files under another name, then rename it into place."""
    staging = Path(tempfile.mkdtemp(prefix=f"{DIRECTORY}.new-", dir=path))
    try:
        staging.chmod(0o700)
        for name, body in ((".gitignore", b"*\n"), ("lock", b"")):
            descriptor = os.open(staging / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
        jsonio.write_atomic(staging / "workspace.json", info)
        try:
            os.rename(staging, root)
        except OSError:
            if os.path.lexists(root):  # another run was first
                raise exists from None
            raise
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    _sync(path)


def open(path) -> Workspace:
    """The workspace in the directory ``path``; its parents are not searched."""
    path = Path(path)
    root = path / DIRECTORY
    if root.is_symlink():  # the directories above it may be
        raise _invalid(f"the workspace directory {root} may not be a symlink")
    if not root.is_dir():
        raise DoughjoError("not_found", f"there is no Doughjo workspace: {root} does not exist; "
                           "'doughjo workspace init' creates one")
    workspace = Workspace(path, {})
    workspace.info = _read_info(workspace)
    return workspace


def _read_info(workspace: Workspace) -> dict:
    root = workspace.root
    info = workspace.read("workspace.json")
    corrupt = DoughjoError("corrupt", f"{root / 'workspace.json'} is missing or damaged")
    if not isinstance(info, dict) or type(info.get("schema_version")) is not int:
        raise corrupt
    if info["schema_version"] != SCHEMA_VERSION:
        raise DoughjoError("unsupported_version",
                           f"this workspace has schema_version {info['schema_version']}; this "
                           f"version of doughjo reads {SCHEMA_VERSION}")
    selected = info.get("selected_bundle", 0)
    sound = (
        all(isinstance(info.get(key), str) or is_unknown(info.get(key))
            for key in ("language", "timezone"))
        and isinstance(info.get("id"), str)
        and (selected is None or (isinstance(selected, dict)
                                  and set(selected) == {"id", "version", "digest"}
                                  and all(isinstance(v, str) for v in selected.values()))))
    if not sound:
        raise corrupt
    return info


# --- the profile -----------------------------------------------------------------------

def profile_get(workspace: Workspace) -> dict:
    """``{"revision", "data"}``; revision 0 and no data before the first update."""
    record = workspace.read("profile.json")
    if record is None:
        kept = revisions(workspace, "profile-history")
        if kept:
            raise DoughjoError(
                "corrupt", f"{workspace.root / 'profile.json'} is missing; the newest revision "
                f"kept is profile-history/{kept[-1]}.json")
        return {"revision": 0, "data": {}}
    if not (isinstance(record, dict) and type(record.get("revision")) is int
            and record["revision"] >= 1 and isinstance(record.get("data"), dict)):
        raise DoughjoError("corrupt", f"{workspace.root / 'profile.json'} is damaged")
    try:
        _check_profile(record["data"])
    except DoughjoError as error:
        raise DoughjoError("corrupt", f"{workspace.root / 'profile.json'} is damaged: "
                           f"{error.message}") from None
    return record


def profile_update(workspace: Workspace, patch, expect_revision: int | None = None) -> dict:
    """Apply a JSON merge patch (RFC 7396) as a new revision of the profile.

    The new revision is numbered after the newest one kept, so that an older one may be copied
    back by hand. The update has happened once ``profile.json`` is replaced.

    ``null`` is never stored: ``{"$remove": true}`` removes a key, and an unknown is stored in
    its explicit form, which takes the place of a value as a whole.
    """
    if not isinstance(patch, dict) or is_unknown(patch):
        raise _invalid("a profile patch must be an object of keys to change")
    _check_patch(patch, "", top=True)
    with workspace.lock():
        current = profile_get(workspace)
        revision = current["revision"]
        if revision and expect_revision is None:
            raise DoughjoError("usage", f"there is a profile at revision {revision}: name it "
                               "with --expect-revision")
        if expect_revision is not None and expect_revision != revision:
            raise DoughjoError("conflict", f"the profile is at revision {revision}, not "
                               f"{expect_revision}; read it again")
        data = _merge(current["data"], patch)
        _check_profile(data)
        history = workspace.directory("profile-history")
        newest = max([revision, *revisions(workspace, "profile-history")])
        if revision:  # there already, unless the update that wrote it was cut short
            _keep_profile(history / f"{revision}.json", current, workspace.root / "profile.json")
        record = {"revision": newest + 1, "data": data}
        jsonio.write_atomic(workspace.root / "profile.json", record)
        # Not a failure of the update: the next one writes what is missing here.
        with contextlib.suppress(OSError, DoughjoError):
            jsonio.write_once(history / f"{newest + 1}.json", record)
    return record


def _keep_profile(kept: Path, current: dict, profile: Path) -> None:
    try:
        jsonio.write_once(kept, current)
    except DoughjoError as error:
        if error.code != "conflict":
            raise
        raise DoughjoError(
            "conflict", f"{profile} was changed outside doughjo: it is not what was kept as "
            f"revision {current['revision']}, and nothing was changed now. To go back, copy "
            f"{kept} over it. To keep the change, do that too, and then make the change with "
            "'doughjo profile update'") from None


def _check_patch(value, at: str, top: bool = False, removable: bool = True):
    """No ``null`` outside an unknown, and ``$remove`` only as the value of a key."""
    if is_unknown(value):
        return
    if value is None:
        raise _invalid(f"{at}: null is not stored; use {{\"$remove\": true}} to remove a key, "
                       "or the explicit form of an unknown")
    if isinstance(value, dict):
        if _REMOVE in value:
            if top or not removable or len(value) != 1 or value[_REMOVE] is not True:
                raise _invalid(f"{at or '/'}: a removal is exactly {{\"$remove\": true}} "
                               "as the value of a key")
            return
        if "unknown_reason" in value:
            raise _invalid(f"{at or '/'}: an unknown is exactly {{\"value\": null, "
                           f"\"unknown_reason\": one of {', '.join(UNKNOWN_REASONS)}}}")
        for key, item in value.items():
            _check_patch(item, f"{at}/{key}", removable=removable)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_patch(item, f"{at}/{index}", removable=False)


def _merge(target, patch):
    if not isinstance(patch, dict) or is_unknown(patch):
        return patch
    result = dict(target) if isinstance(target, dict) and not is_unknown(target) else {}
    for key, value in patch.items():
        if isinstance(value, dict) and _REMOVE in value:
            result.pop(key, None)
        else:
            result[key] = _merge(result.get(key), value)
    return result


def _check_profile(data: dict) -> None:
    """The shape of what the core reads; every other key is free."""
    language = data.get("language")
    if "language" in data and not is_unknown(language):
        if not isinstance(language, str) or not bundle._LANGUAGE.fullmatch(language):
            raise _invalid("/language: must be a language code such as 'en' or 'de'")
    equipment = data.get("equipment", {})
    if not isinstance(equipment, dict) or is_unknown(equipment):
        raise _invalid("/equipment: must be an object from equipment name to what is known")
    for name, facts in equipment.items():
        at = f"/equipment/{name}"
        if not bundle._NAME.fullmatch(name):
            raise _invalid(f"/equipment: not an equipment name: {name!r:.80}")
        if not isinstance(facts, dict) or is_unknown(facts):
            raise _invalid(f"{at}: must be an object with {', '.join(_EQUIPMENT_KEYS)}")
        other = sorted(set(facts) - set(_EQUIPMENT_KEYS))
        if other:
            raise _invalid(f"{at}: unknown key {other[0]!r:.80}; the keys are "
                           f"{', '.join(_EQUIPMENT_KEYS)}")
        available = facts.get("available", False)
        if not (isinstance(available, bool) or is_unknown(available)):
            raise _invalid(f"{at}/available: must be true, false or an unknown")
        rating = facts.get("max_temperature_c", 1)
        if not (is_unknown(rating) or (schema.is_number(rating) and rating > 0)):
            raise _invalid(f"{at}/max_temperature_c: must be a number above 0 or an unknown")
        if not isinstance(facts.get("note", ""), str):
            raise _invalid(f"{at}/note: must be a text")


# --- the selected bundle ---------------------------------------------------------------

def _named(ref: dict) -> str:
    return f"{ref['id']} {ref['version']} (digest {ref['digest'][:12]})"


def _installed(workspace: Workspace, bundle_id: str) -> list:
    return [r for r in install.installed(workspace.root) if r["bundle"]["id"] == bundle_id]


def _content(recipe: dict) -> str:
    """What a recipe says, whichever release of its bundle it came with."""
    return jsonio.dumps({**recipe, "bundle": recipe["bundle"]["id"]})


def select_bundle(workspace: Workspace, bundle_id: str, version: str | None = None,
                  digest: str | None = None) -> dict:
    """Select an installed snapshot and copy its baseline recipes into ``recipes/``.

    Of several snapshots that match, the one installed last is taken. A shipped recipe is
    known by its id and revision: one that is stored already is kept, and if it differs in
    more than the bundle version and digest that is a ``conflict`` and nothing is changed.
    """
    paths.check_id(bundle_id, "a bundle id")
    with workspace.lock():
        records = _installed(workspace, bundle_id)
        matching = [r for r in records if "problem" not in r
                    and (version is None or r["bundle"]["version"] == version)
                    and (digest is None or r["bundle"]["digest"].startswith(digest))]
        if not matching:
            damaged = [r["problem"] for r in records if "problem" in r]
            if damaged:
                raise DoughjoError("corrupt", damaged[0])
            raise DoughjoError("not_found", f"no installed snapshot of {bundle_id!r} matches; "
                               "'doughjo bundle list' shows what is installed")
        if digest is not None and len(matching) > 1:
            raise DoughjoError("conflict", f"several snapshots of {bundle_id!r} have a digest "
                               f"that starts with {digest!r}; give more of it")
        ref = dict(matching[-1]["bundle"])  # sorted by the time of installation
        loaded = install.load(workspace.root, ref["id"], ref["version"], ref["digest"])
        results, new, conflicts = [], [], []
        for shipped in loaded.recipes:
            # Pictures stay in the bundle, so that a release can add one to a recipe people have.
            recipe = {**shipped, "bundle": ref}
            recipe.pop("pictures", None)
            relative = (f"recipes/{bundle_id}/{recipe['id']}/{recipe['revision']}.json")
            stored = None
            if workspace.read(relative) is not None:
                stored = _recipe_record(workspace, bundle_id, recipe["id"], recipe["revision"])
            if stored is None:
                new.append((relative, recipe))
            elif _content(stored) != _content(recipe):
                conflicts.append({"recipe": recipe["id"], "revision": recipe["revision"],
                                  "stored": stored["bundle"], "shipped": ref})
            results.append({"id": recipe["id"], "revision": recipe["revision"],
                            "added": stored is None})
        if conflicts:
            first = conflicts[0]
            raise DoughjoError(
                "conflict", f"recipe {first['recipe']!r} revision {first['revision']} is "
                f"stored for {_named(first['stored'])}, and {_named(ref)} ships another body "
                "under that number. A shipped recipe that says anything else needs a new revision, "
                "which its author has to give it. Nothing was changed; the stored recipe and the "
                "selection stay as they are", conflicts)
        for relative, recipe in new:
            directory = workspace.directory(relative.rpartition("/")[0])
            jsonio.write_once(directory / f"{recipe['revision']}.json", recipe)
        changed = bool(new) or workspace.selected() != ref
        if workspace.selected() != ref:
            info = {**workspace.info, "selected_bundle": ref}
            jsonio.write_atomic(workspace.root / "workspace.json", info)
            workspace.info = info
    return {"selected": ref, "changed": changed, "recipes": results}


# --- recipes ---------------------------------------------------------------------------

def _children(directory: Path) -> list:
    try:
        return sorted(directory.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []


def _revisions(directory: Path) -> list[int]:
    matches = (_REVISION_FILE.fullmatch(entry.name) for entry in _children(directory))
    return sorted(int(match[1]) for match in matches if match)


def revisions(workspace: Workspace, relative: str) -> list[int]:
    """The revision numbers stored in the directory ``relative``."""
    return _revisions(paths.contained(workspace.root, relative))


def _recipe_record(workspace: Workspace, bundle_id: str, recipe_id: str, revision: int) -> dict:
    record = workspace.read(f"recipes/{bundle_id}/{recipe_id}/{revision}.json")
    reference = record.get("bundle") if isinstance(record, dict) else None
    if not (isinstance(reference, dict) and record.get("revision") == revision
            and record.get("id") == recipe_id and reference.get("id") == bundle_id
            and all(isinstance(reference.get(key), str) for key in ("version", "digest"))):
        raise DoughjoError("corrupt", f"revision {revision} of the recipe {recipe_id!r} of "
                           f"{bundle_id!r} is damaged")
    return record


def recipe_get(workspace: Workspace, recipe_id: str, revision: int | None = None,
               bundle_id: str | None = None) -> dict:
    """A recipe, its latest revision unless one is named.

    Without ``bundle_id`` the selected bundle answers, else the only one that has the recipe.
    """
    paths.check_id(recipe_id, "a recipe id")
    if bundle_id is None:
        holders = [entry.name for entry in _children(paths.contained(workspace.root, "recipes"))
                   if (entry / recipe_id).is_dir()]
        selected = workspace.selected()
        if selected and selected["id"] in holders:
            holders = [selected["id"]]
        if len(holders) > 1:
            raise DoughjoError("conflict", f"several bundles have a recipe {recipe_id!r}: "
                               f"{', '.join(holders)}; name one with --bundle")
        bundle_id = holders[0] if holders else None
    stored = [] if bundle_id is None else revisions(
        workspace, f"recipes/{paths.check_id(bundle_id, 'a bundle id')}/{recipe_id}")
    if revision is None and stored:
        revision = stored[-1]
    if revision not in stored:
        which = "" if revision is None else f" revision {revision}"
        raise DoughjoError("not_found", f"there is no recipe {recipe_id!r}{which}")
    return _recipe_record(workspace, bundle_id, recipe_id, revision)


def recipe_list(workspace: Workspace) -> list:
    """Every stored revision. A shipped one has ``in_selected_bundle``, as far as it is known."""
    selected, shipped = workspace.selected(), None
    with contextlib.suppress(DoughjoError):  # what is wrong with the release is said elsewhere
        if selected:
            # Not by the version: an unchanged recipe keeps the one it came with first.
            shipped = {(selected["id"], recipe["id"], recipe["revision"])
                       for recipe in snapshot(workspace, selected).recipes}
    found = []
    for holder in _children(paths.contained(workspace.root, "recipes")):
        for recipe in _children(holder):
            for revision in _revisions(recipe):
                record = _recipe_record(workspace, holder.name, recipe.name, revision)
                found.append({"bundle": holder.name, "id": recipe.name, "revision": revision,
                              "status": record.get("status"), "title": record.get("title"),
                              "workflow": record.get("workflow")})
                if shipped is not None and not is_personal(recipe.name):
                    found[-1]["in_selected_bundle"] = (
                        (holder.name, recipe.name, revision) in shipped)
    return found


def snapshot(workspace: Workspace, reference: dict) -> bundle.Bundle:
    """The installed bundle that ``reference`` names by id, version and digest."""
    wanted = {key: reference[key] for key in ("id", "version", "digest")}
    if not any(r["bundle"] == wanted for r in _installed(workspace, wanted["id"])):
        raise DoughjoError("not_found", f"the snapshot {_named(wanted)} is not installed")
    return install.load(workspace.root, wanted["id"], wanted["version"], wanted["digest"])


def _workflow_fault(message: str, code: str = "invalid") -> DoughjoError:
    return DoughjoError(code, message, [
        {"level": "error", "path": "recipe#/workflow", "message": message}])


def made_with(workspace: Workspace, recipe: dict) -> str | None:
    """The id of the workflow of a stored recipe: if it names none, the only one of its release."""
    if "workflow" in recipe:
        return recipe["workflow"]
    only = snapshot(workspace, recipe["bundle"]).only_workflow
    return only and only["id"]


def _way_out(recipe: dict, loaded: bundle.Bundle) -> str:
    """How to get from a stored recipe to one for ``loaded``, which lacks its workflow."""
    several = loaded.only_workflow is None
    refused = [] if several else [key for key in ("workflow", "based_on") if key in recipe]
    if several and recipe.get("based_on") not in (None, *loaded.references):
        refused.append("based_on")
    if not several and any(isinstance(item, dict) and "in_pieces" in item
                           for item in recipe.get("ingredients") or ()):
        refused.append("in_pieces")
    return (("store a new revision of it" if is_personal(recipe["id"])
             else "make a recipe of your own from it")
            + f" for {loaded.manifest['id']} {loaded.manifest['version']}: set 'bundle' to the "
            "'selected_bundle' of 'doughjo workspace show'"
            + (" and 'workflow' to one of its workflows" if several else "")
            + (f"; leave out {', '.join(map(repr, refused))}" if refused else "")
            + ("; in 'step_overrides' keep only steps that its workflow has"
               if recipe.get("step_overrides") else ""))


def workflow_of(workspace: Workspace, recipe: dict, loaded: bundle.Bundle) -> dict:
    """The workflow of ``loaded`` that the stored ``recipe`` is for; never another one."""
    if loaded.only_workflow is not None and "workflow" not in recipe:
        return loaded.only_workflow
    release = f"{loaded.manifest['id']} {loaded.manifest['version']}"
    there = ", ".join(loaded.workflows)
    try:
        ident = made_with(workspace, recipe)
    except DoughjoError as error:
        if error.code != "not_found":
            raise
        raise _workflow_fault(
            f"the recipe {recipe['id']!r} names no workflow, and {error.message}, so it is not "
            f"known which one it was made with. {release} has: {there}. Install that release "
            f"again, or {_way_out(recipe, loaded)}",
            "not_found") from None
    if not isinstance(ident, str) or ident not in loaded.workflows:
        try:
            snapshot(workspace, recipe["bundle"])
            back = "Select the release it was made for, which is still installed,"
        except DoughjoError:
            back = "Install the release it was made for again,"
        raise _workflow_fault(
            f"the recipe {recipe['id']!r} was made with the workflow {ident!r} of "
            f"{recipe['bundle']['id']} {recipe['bundle']['version']}, and {release} has only: "
            f"{there}. {back} or {_way_out(recipe, loaded)}")
    return loaded.workflows[ident]


def check_against(recipe: dict, loaded: bundle.Bundle, workflow: dict, **how) -> list:
    """The warnings about a recipe of a workspace; ``invalid`` if it has errors.

    It may have been made for another release than ``loaded``, so that it names its workflow
    in a bundle of version 1, or a reference that is not there. ``how`` is for ``check_recipe``.
    """
    findings = bundle.check_recipe(recipe, workflow, loaded.recipe_schema,
                                   **{"digest_required": True, "version": 2, **how})
    errors = sum(finding["level"] == "error" for finding in findings)
    if errors:
        raise _invalid(f"the recipe has {errors} error(s), the first at "
                       f"{findings[0]['path']}: {findings[0]['message']}", findings)
    return findings


def _origin_workflow(workspace: Workspace, recipe: dict, stored: list) -> str | None:
    """The id of the workflow of what ``recipe`` comes from: its parent, else the recipe it was
    derived from. ``None`` if there is none or it is not known.
    """
    try:
        if recipe.get("parent_revision") in stored:
            origin = recipe["id"], recipe["parent_revision"]
        else:
            origin = recipe["derived_from"]["id"], recipe["derived_from"]["revision"]
        return made_with(workspace, recipe_get(workspace, *origin, recipe["bundle"]["id"]))
    except (DoughjoError, KeyError, TypeError):  # what is wrong with it is said elsewhere
        return None


def is_personal(recipe_id: str) -> bool:
    """Whether a recipe is a person's own; a bundle may not ship such an id."""
    return recipe_id.startswith(bundle.PERSONAL_PREFIX)


def _prepare_recipe(workspace: Workspace, recipe) -> tuple:
    """``(recipe with its revision, warnings)`` of a recipe that may be stored."""
    if not isinstance(recipe, dict):
        raise _invalid("a recipe must be an object")
    reference = recipe.get("bundle")
    if not (isinstance(reference, dict)
            and all(isinstance(reference.get(key), str) for key in ("id", "version", "digest"))):
        raise _invalid("a recipe names its bundle with id, version and digest")
    recipe_id = paths.check_id(recipe.get("id"), "a recipe id")
    bundle_id = paths.check_id(reference["id"], "a bundle id")
    if not is_personal(recipe_id):
        suggestion = (bundle.PERSONAL_PREFIX + recipe_id)[:64]
        raise _invalid(f"an id of your own recipe starts with {bundle.PERSONAL_PREFIX!r}: "
                       f"{recipe_id!r} could be {suggestion!r}")
    loaded = snapshot(workspace, reference)
    stored = revisions(workspace, f"recipes/{bundle_id}/{recipe_id}")
    revision = stored[-1] + 1 if stored else 1
    if "revision" in recipe:
        if type(recipe["revision"]) is not int:
            raise _invalid("revision must be a whole number; it may be left out")
        if recipe["revision"] != revision:
            raise DoughjoError("conflict", f"the next revision of {recipe_id!r} is {revision}, "
                               f"not {recipe['revision']}")
    recipe = {**recipe, "revision": revision}
    before, workflow = _origin_workflow(workspace, recipe, stored), loaded.only_workflow
    if workflow is not None:
        ident = workflow["id"]
        warnings = check_against(recipe, loaded, workflow, version=1)
    else:
        ident = recipe.get("workflow")
        if not isinstance(ident, str) or ident not in loaded.workflows:
            raise _workflow_fault(
                f"a recipe for {reference['id']} {reference['version']} names its workflow in "
                f"'workflow', one of: {', '.join(loaded.workflows)}"
                + (f". The recipe it comes from was made with {before!r}" if before else ""))
        warnings = check_against(recipe, loaded, loaded.workflows[ident],
                                 references=loaded.references)
    if before not in (None, ident):
        warnings.append({
            "level": "warning", "path": "recipe#/workflow", "code": "workflow_changed",
            "message": f"this recipe follows the workflow {ident!r}, and the one it comes "
            f"from {before!r}: that is another process, not one small change",
            "values": {"before": before, "after": ident}})
    origin = recipe.get("derived_from")
    if origin is not None and origin["revision"] not in revisions(
            workspace, f"recipes/{bundle_id}/{origin['id']}"):
        raise DoughjoError("not_found", f"derived_from names {origin['id']!r} revision "
                           f"{origin['revision']}, which is not stored for {bundle_id!r}")
    parent = recipe["parent_revision"]
    if not stored and parent is not None:
        raise _invalid(f"there is no recipe {recipe_id!r} yet, so parent_revision is null")
    if stored and parent not in stored:
        raise _invalid(f"parent_revision must be one of the stored revisions of {recipe_id!r}: "
                       f"{', '.join(map(str, stored))}")
    return recipe, warnings


def _summary(recipe: dict, warnings: list) -> dict:
    return {"bundle": recipe["bundle"], "id": recipe["id"], "revision": recipe["revision"],
            "findings": warnings}


def recipe_validate(workspace: Workspace, recipe) -> dict:
    """What ``recipe_create`` would do with ``recipe``; nothing is written."""
    return _summary(*_prepare_recipe(workspace, recipe))


def recipe_create(workspace: Workspace, recipe) -> dict:
    with workspace.lock():
        recipe, warnings = _prepare_recipe(workspace, recipe)
        directory = workspace.directory(f"recipes/{recipe['bundle']['id']}/{recipe['id']}")
        jsonio.write_once(directory / f"{recipe['revision']}.json", recipe)
    return _summary(recipe, warnings)
