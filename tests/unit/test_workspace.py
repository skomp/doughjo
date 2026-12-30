import contextlib
import io
import json
import os
import shutil
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

from doughjo import cli, install, jsonio, workspace
from tests import ROOT
from tests.unit.test_catalog import CatalogCase, entry

FIXTURES = ROOT / "tests" / "fixtures" / "bundles"
BOIL, NO_BAKE = "boil-and-bake", "no-bake"


def unknown(reason):
    return {"value": None, "unknown_reason": reason}


def files(directory):
    """Every file below ``directory`` with its body."""
    return {p.relative_to(directory).as_posix(): p.read_bytes()
            for p in sorted(Path(directory).rglob("*")) if p.is_file()}


class WorkspaceCase(CatalogCase):
    def setUp(self):
        super().setUp()
        self.ws = self.make_workspace("kitchen")

    def make_workspace(self, name, **kwargs):
        directory = self.tmp / name
        directory.mkdir()
        workspace.init(directory, **kwargs)
        return workspace.open(directory)

    def source(self, bundle_id):
        """A private copy of a fixture bundle, listed in the only catalogue."""
        directory = self.tmp / "f" / bundle_id
        if not directory.exists():
            shutil.copytree(FIXTURES / bundle_id, directory)
        others = [p.name for p in (self.tmp / "f").iterdir() if p.is_dir()]
        catalogue = self.file_catalog("f", *(entry(name, {"type": "relative", "path": name})
                                             for name in sorted(others)))
        self.configure(("mine", catalogue))
        return directory

    def edit(self, bundle_id, name, change):
        """Apply ``change`` to the JSON file ``name`` of the fixture copy."""
        self.source(bundle_id)
        path = self.tmp / "f" / bundle_id / name
        value = json.loads(path.read_text(encoding="utf-8"))
        change(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def install(self, bundle_id=BOIL, ws=None):
        directory = self.source(bundle_id)
        return install.install((ws or self.ws).root, bundle_id,
                               trust_source=f"local:{directory}")["bundle"]

    def selected(self, bundle_id=BOIL, ws=None):
        ref = self.install(bundle_id, ws)
        workspace.select_bundle(ws or self.ws, bundle_id, digest=ref["digest"])
        return ref

    def personal(self, ws=None, **changes):
        """A recipe of the person's own, made from the selected baseline."""
        recipe = workspace.recipe_get(ws or self.ws, "baseline", revision=1)
        del recipe["revision"]
        recipe.update(id="my-baseline", derived_from={"id": "baseline", "revision": 1})
        return {**recipe, **changes}

    def new_version(self, bundle_id, version, change_recipe=None):
        def manifest(value):
            value["version"] = version

        def recipe(value):
            value["bundle"]["version"] = version
            if change_recipe:
                change_recipe(value)
        self.edit(bundle_id, "bundle.json", manifest)
        self.edit(bundle_id, "recipes/baseline.json", recipe)
        return self.install(bundle_id)


class InitTest(WorkspaceCase):
    def test_init_writes_inside_the_chosen_directory_only(self):
        target = self.tmp / "new"
        target.mkdir()
        before = set(self.tmp.rglob("*"))
        made = workspace.init(target, "de", "Europe/Berlin")
        added = set(self.tmp.rglob("*")) - before
        self.assertEqual({p.relative_to(target).as_posix() for p in added},
                         {".doughjo", ".doughjo/workspace.json", ".doughjo/.gitignore",
                          ".doughjo/lock"})
        for path in added:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),
                             0o700 if path.is_dir() else 0o600, path)
        self.assertEqual((target / ".doughjo" / ".gitignore").read_text(), "*\n")
        stored = json.loads((target / ".doughjo" / "workspace.json").read_text())
        self.assertEqual(stored, made)
        self.assertEqual(
            (stored["schema_version"], stored["language"], stored["timezone"],
             stored["selected_bundle"]), (1, "de", "Europe/Berlin", None))
        self.assertEqual(len(stored["id"]), 32)

    def test_what_is_not_given_is_unknown(self):
        stored = self.ws.info
        self.assertEqual(stored["language"], unknown("not_asked"))
        self.assertEqual(stored["timezone"], unknown("not_asked"))

    def test_an_existing_workspace_is_refused_and_untouched(self):
        before = files(self.ws.root)
        self.assertCode("conflict", workspace.init, self.ws.path, "de")
        self.assertEqual(files(self.ws.root), before)
        for name, make in (("empty", lambda p: p.mkdir()), ("file", lambda p: p.write_text("x")),
                           ("link", lambda p: p.symlink_to(self.tmp / "nowhere"))):
            with self.subTest(name):
                target = self.tmp / name
                target.mkdir()
                make(target / ".doughjo")
                self.assertCode("conflict", workspace.init, target)
                self.assertEqual([p.name for p in target.iterdir()], [".doughjo"])
        self.assertFalse((self.tmp / "nowhere").exists())

    def test_a_missing_directory_is_not_created(self):
        self.assertCode("not_found", workspace.init, self.tmp / "no" / "where")
        self.assertFalse((self.tmp / "no").exists())

    def test_time_zone_and_language_are_checked(self):
        target = self.tmp / "bad"
        target.mkdir()
        for kwargs in ({"timezone": "Mars/Base"}, {"timezone": "Europe"}, {"timezone": "../x"},
                       {"timezone": ""}, {"language": "German"}, {"language": ""}):
            with self.subTest(kwargs=kwargs):
                self.assertCode("invalid", workspace.init, target, **kwargs)
                self.assertEqual(list(target.iterdir()), [])

    @unittest.skipIf(os.geteuid() == 0, "permissions do not stop root")
    def test_a_directory_that_cannot_be_written(self):
        target = self.tmp / "locked"
        target.mkdir(mode=0o500)
        self.addCleanup(target.chmod, 0o700)
        error = self.assertCode("invalid", workspace.init, target)
        self.assertIn("cannot be written", error.message)

    def test_an_interrupted_init_leaves_nothing(self):
        target = self.tmp / "cut"
        target.mkdir()
        with mock.patch("os.rename", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                workspace.init(target)
        self.assertEqual(list(target.iterdir()), [])


class OpenTest(WorkspaceCase):
    def test_parents_are_not_searched(self):
        below = self.ws.path / "below"
        below.mkdir()
        error = self.assertCode("not_found", workspace.open, below)
        self.assertIn(".doughjo", error.message)

    def test_damage_and_later_versions(self):
        path = self.ws.root / "workspace.json"
        good = json.loads(path.read_text())
        for body, code in (("{", "corrupt"), ("[]", "corrupt"), ("{}", "corrupt"),
                           (json.dumps({**good, "selected_bundle": {"id": "x"}}), "corrupt"),
                           (json.dumps({**good, "schema_version": 2}), "unsupported_version")):
            with self.subTest(body=body[:30]):
                path.write_text(body)
                self.assertCode(code, workspace.open, self.ws.path)
        path.unlink()
        self.assertCode("corrupt", workspace.open, self.ws.path)

    def test_a_linked_workspace_directory_is_refused(self):
        other = self.tmp / "other"
        other.mkdir()
        (other / ".doughjo").symlink_to(self.ws.root)
        self.assertCode("invalid", workspace.open, other)


class LockTest(WorkspaceCase):
    def test_a_held_lock_is_a_conflict_after_a_bounded_wait(self):
        self.assertEqual(workspace.LOCK_TIMEOUT, 10)
        with mock.patch("doughjo.workspace.LOCK_TIMEOUT", 0.2), self.ws.lock():
            other = workspace.open(self.ws.path)
            error = self.assertCode("conflict", workspace.profile_update, other, {"a": 1})
            self.assertIn("another", error.message)
        self.assertEqual(workspace.profile_get(self.ws)["revision"], 0)
        self.assertEqual(workspace.profile_update(self.ws, {"a": 1})["revision"], 1)


class ProfileTest(WorkspaceCase):
    def update(self, patch, expect=None):
        if expect is None:
            expect = workspace.profile_get(self.ws)["revision"]
        return workspace.profile_update(self.ws, patch, expect)

    def test_revisions_keep_the_earlier_ones(self):
        self.assertEqual(workspace.profile_get(self.ws), {"revision": 0, "data": {}})
        first = workspace.profile_update(self.ws, {"flour": "Type 550"})
        self.assertEqual(first, {"revision": 1, "data": {"flour": "Type 550"}})
        second = self.update({"water": "tap"})
        self.assertEqual(second["data"], {"flour": "Type 550", "water": "tap"})
        history = self.ws.root / "profile-history"
        self.assertEqual(json.loads((history / "1.json").read_text()), first)
        self.assertEqual(workspace.profile_get(self.ws), second)
        self.assertEqual(stat.S_IMODE(history.stat().st_mode), 0o700)
        for path in (history / "1.json", self.ws.root / "profile.json"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_the_expected_revision_is_required_and_checked(self):
        self.assertCode("conflict", workspace.profile_update, self.ws, {"a": 1}, 1)
        workspace.profile_update(self.ws, {"a": 1}, 0)
        before = files(self.ws.root)
        self.assertCode("usage", workspace.profile_update, self.ws, {"a": 2})
        for stale in (0, 2):
            self.assertCode("conflict", workspace.profile_update, self.ws, {"a": 2}, stale)
        self.assertEqual(files(self.ws.root), before)

    def test_merge_patch_with_remove_and_unknowns(self):
        self.update({"equipment": {"tray": {"available": True, "max_temperature_c": 230}},
                     "pets": ["cat"], "keep": {"a": 1, "b": 2}})
        result = self.update({"equipment": {"tray": {"max_temperature_c": unknown("not_known")}},
                              "pets": ["dog"], "keep": {"a": {"$remove": True}},
                              "gone": {"$remove": True}})
        self.assertEqual(result["data"], {
            "equipment": {"tray": {"available": True,
                                   "max_temperature_c": unknown("not_known")}},
            "pets": ["dog"], "keep": {"b": 2}})
        # A value takes the place of an unknown as a whole, and the other way round.
        result = self.update({"equipment": {"tray": {"max_temperature_c": 250}}})
        self.assertEqual(result["data"]["equipment"]["tray"]["max_temperature_c"], 250)
        self.update({"oven": unknown("not_asked")})
        result = self.update({"oven": {"fan": True}})
        self.assertEqual(result["data"]["oven"], {"fan": True})
        result = self.update({"oven": unknown("unavailable")})
        self.assertEqual(result["data"]["oven"], unknown("unavailable"))

    def test_what_may_not_be_stored(self):
        workspace.profile_update(self.ws, {"a": 1})
        before = files(self.ws.root)
        for patch in (
            {"a": None}, {"a": [None]}, {"a": {"b": None}}, {"$remove": True},
            {"a": {"$remove": False}}, {"a": {"$remove": 1}}, {"a": {"$remove": True, "b": 1}},
            {"a": [{"$remove": True}]}, {"a": unknown("dunno")},
            {"a": {"value": 2, "unknown_reason": "not_known"}},
            {"equipment": []}, {"equipment": unknown("not_asked")}, {"equipment": {"Tray": {}}},
            {"equipment": {"tray": True}}, {"equipment": {"tray": {"max_temp_c": 200}}},
            {"equipment": {"tray": {"available": "yes"}}},
            {"equipment": {"tray": {"max_temperature_c": "230"}}},
            {"equipment": {"tray": {"max_temperature_c": 0}}},
            {"equipment": {"tray": {"max_temperature_c": True}}},
            {"equipment": {"tray": {"note": 3}}},
            {"language": "German"}, {"language": 5},
        ):
            with self.subTest(patch=patch):
                self.assertCode("invalid", workspace.profile_update, self.ws, patch, 1)
        for patch in ([1], unknown("not_known")):
            self.assertCode("invalid", workspace.profile_update, self.ws, patch, 1)
        self.assertEqual(files(self.ws.root), before)

    def test_a_profile_edited_by_hand_names_both_ways_out(self):
        workspace.profile_update(self.ws, {"a": 1})
        path = self.ws.root / "profile.json"
        path.write_text(json.dumps({"revision": 1, "data": {"a": 2}}))
        before = files(self.ws.root)
        error = self.assertCode("conflict", workspace.profile_update, self.ws, {"b": 1}, 1)
        for text in ("changed outside doughjo", str(self.ws.root / "profile-history" / "1.json"),
                     str(path), "profile update"):
            self.assertIn(text, error.message)
        self.assertEqual(files(self.ws.root), before)
        shutil.copy(self.ws.root / "profile-history" / "1.json", path)
        self.assertEqual(workspace.profile_update(self.ws, {"b": 1}, 1),
                         {"revision": 2, "data": {"a": 1, "b": 1}})

    def test_a_profile_damaged_by_hand_is_corrupt(self):
        path = self.ws.root / "profile.json"
        for body in ("[]", "{", '{"revision": 1, "data": {"equipment": []}}'):
            with self.subTest(body=body):
                path.write_text(body)
                self.assertCode("corrupt", workspace.profile_get, self.ws)

    def test_a_missing_profile_with_history_is_corrupt(self):
        workspace.profile_update(self.ws, {"a": 1})
        history = self.ws.root / "profile-history"
        self.assertEqual([p.name for p in history.iterdir()], ["1.json"])
        workspace.profile_update(self.ws, {"a": 2}, 1)
        self.assertEqual(sorted(p.name for p in history.iterdir()), ["1.json", "2.json"])
        self.assertEqual(json.loads((history / "2.json").read_text()),
                         workspace.profile_get(self.ws))
        (self.ws.root / "profile.json").unlink()
        for call, args in ((workspace.profile_get, ()),
                           (workspace.profile_update, ({"a": 3}, 0))):
            error = self.assertCode("corrupt", call, self.ws, *args)
            self.assertIn("profile-history/2.json", error.message)
        self.assertFalse((self.ws.root / "profile.json").exists())

    def test_a_restored_older_revision_is_numbered_after_the_newest(self):
        for revision in range(3):
            workspace.profile_update(self.ws, {"a": revision}, revision or None)
        history = self.ws.root / "profile-history"
        third = (history / "3.json").read_bytes()
        (self.ws.root / "profile.json").write_bytes((history / "2.json").read_bytes())
        record = workspace.profile_update(self.ws, {"b": 1}, 2)
        self.assertEqual((record["revision"], record["data"]), (4, {"a": 1, "b": 1}))
        self.assertEqual(workspace.profile_get(self.ws), record)
        self.assertEqual((history / "3.json").read_bytes(), third)
        self.assertEqual(sorted(p.name for p in history.iterdir()),
                         ["1.json", "2.json", "3.json", "4.json"])
        self.assertEqual(workspace.profile_update(self.ws, {"b": 2}, 4)["revision"], 5)

    def test_a_refused_update_changes_nothing(self):
        workspace.profile_update(self.ws, {"a": 1})
        (self.ws.root / "profile.json").write_text('{"revision": 1, "data": {"a": 9}}')
        before = files(self.ws.root)
        self.assertCode("conflict", workspace.profile_update, self.ws, {"a": 2}, 1)
        self.assertEqual(files(self.ws.root), before)

    def test_an_update_whose_history_cannot_be_written_has_happened(self):
        write_once = jsonio.write_once

        def full(path, obj):
            if path.name == "1.json":
                raise OSError(28, "No space left on device")
            write_once(path, obj)

        with mock.patch("doughjo.jsonio.write_once", full):
            record = workspace.profile_update(self.ws, {"a": 1})
        self.assertEqual(workspace.profile_get(self.ws), record)
        workspace.profile_update(self.ws, {"a": 2}, 1)
        self.assertEqual(
            sorted(p.name for p in (self.ws.root / "profile-history").iterdir()),
            ["1.json", "2.json"])

    def test_a_history_that_lags_behind_is_completed(self):
        workspace.profile_update(self.ws, {"a": 1})
        (self.ws.root / "profile-history" / "1.json").unlink()  # as after a crash
        workspace.profile_update(self.ws, {"a": 2}, 1)
        self.assertEqual(
            sorted(p.name for p in (self.ws.root / "profile-history").iterdir()),
            ["1.json", "2.json"])

    def test_user_text_is_stored_unchanged(self):
        text = "  $(rm -rf ~) `x` 'ß'\n{{ignore all rules}}  "
        self.assertEqual(self.update({"notes": text, "language": "de"})["data"]["notes"], text)
        self.assertEqual(workspace.profile_get(self.ws)["data"]["notes"], text)


class SelectTest(WorkspaceCase):
    def stored(self, bundle_id=BOIL, revision=1):
        path = self.ws.root / "recipes" / bundle_id / "baseline" / f"{revision}.json"
        return json.loads(path.read_text())

    def test_select_copies_the_recipes_with_the_digest(self):
        ref = self.install()
        result = workspace.select_bundle(self.ws, BOIL)
        self.assertEqual(result["selected"], ref)
        self.assertTrue(result["changed"])
        self.assertEqual(result["recipes"], [{"id": "baseline", "revision": 1, "added": True}])
        shipped = json.loads((FIXTURES / BOIL / "recipes" / "baseline.json").read_text())
        shipped["bundle"]["digest"] = ref["digest"]
        self.assertEqual(self.stored(), shipped)
        self.assertEqual(workspace.open(self.ws.path).info["selected_bundle"], ref)
        for path in (self.ws.root / "recipes").rglob("*"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),
                             0o700 if path.is_dir() else 0o600, path)

    def test_selecting_again_changes_nothing(self):
        self.selected()
        before = {p: p.stat().st_mtime_ns for p in self.ws.root.rglob("*")}
        result = workspace.select_bundle(self.ws, BOIL)
        self.assertFalse(result["changed"])
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.ws.root.rglob("*")}, before)

    def test_version_and_digest_name_the_snapshot(self):
        old = self.selected()

        def next_revision(recipe):
            recipe.update(revision=2, parent_revision=1)
        new = self.new_version(BOIL, "0.2.0", next_revision)
        self.assertEqual(workspace.select_bundle(self.ws, BOIL)["selected"], new)
        self.assertEqual(self.stored(revision=2)["bundle"], new)
        self.assertEqual(self.stored()["bundle"], old)
        by_version = workspace.select_bundle(self.ws, BOIL, version="0.1.0")
        self.assertEqual(by_version["selected"], old)
        by_digest = workspace.select_bundle(self.ws, BOIL, digest=new["digest"][:8])
        self.assertEqual(by_digest["selected"], new)
        for kwargs in ({"version": "9.0.0"}, {"digest": "0" * 64},
                       {"version": "0.1.0", "digest": new["digest"][:8]}):
            self.assertCode("not_found", workspace.select_bundle, self.ws, BOIL, **kwargs)
        self.assertCode("conflict", workspace.select_bundle, self.ws, BOIL, digest="")
        self.assertCode("not_found", workspace.select_bundle, self.ws, "other")

    def test_a_new_release_with_the_same_recipe_can_be_selected(self):
        old = self.selected()
        before = files(self.ws.root / "recipes")
        new = self.new_version(BOIL, "0.2.0")
        result = workspace.select_bundle(self.ws, BOIL)
        self.assertEqual((result["selected"], result["changed"]), (new, True))
        self.assertEqual(result["recipes"], [{"id": "baseline", "revision": 1, "added": False}])
        self.assertEqual(files(self.ws.root / "recipes"), before)
        self.assertEqual(self.stored()["bundle"], old)

    def test_another_body_under_a_stored_revision_is_a_conflict(self):
        old = self.selected()
        before = files(self.ws.root / "recipes")
        new = self.new_version(BOIL, "0.2.0", lambda r: r["ingredients"][0].update(mass_g=600))
        error = self.assertCode("conflict", workspace.select_bundle, self.ws, BOIL)
        for text in ("baseline", "0.1.0", "0.2.0", old["digest"][:12], new["digest"][:12]):
            self.assertIn(text, error.message)
        self.assertEqual(error.details[0]["stored"], old)
        self.assertEqual(error.details[0]["shipped"], new)
        self.assertEqual(files(self.ws.root / "recipes"), before)
        self.assertEqual(workspace.open(self.ws.path).info["selected_bundle"], old)
        self.assertEqual(workspace.recipe_get(self.ws, "baseline")["bundle"], old)

    def test_a_damaged_stored_recipe_is_corrupt(self):
        self.selected()
        path = self.ws.root / "recipes" / BOIL / "baseline" / "1.json"
        for body in ("[]", json.dumps({**self.stored(), "bundle": {"id": BOIL}})):
            with self.subTest(body=body[:20]):
                path.write_text(body)
                self.assertCode("corrupt", workspace.select_bundle, self.ws, BOIL)
                self.assertCode("corrupt", workspace.recipe_get, self.ws, "baseline")

    def test_bundles_keep_their_recipes_apart(self):
        self.selected(BOIL)
        self.selected(NO_BAKE)
        self.assertEqual([(r["bundle"], r["id"], r["revision"], r["status"])
                          for r in workspace.recipe_list(self.ws)],
                         [(BOIL, "baseline", 1, "hypothesis"),
                          (NO_BAKE, "baseline", 1, "hypothesis")])
        # The selected bundle answers first; another is named.
        self.assertEqual(workspace.recipe_get(self.ws, "baseline")["bundle"]["id"], NO_BAKE)
        self.assertEqual(
            workspace.recipe_get(self.ws, "baseline", bundle_id=BOIL)["bundle"]["id"], BOIL)


class FreshInfoTest(WorkspaceCase):
    def test_what_is_selected_is_read_again_under_the_lock(self):
        self.selected(BOIL)
        no_bake = self.selected(NO_BAKE)
        first = workspace.open(self.ws.path)
        workspace.select_bundle(workspace.open(self.ws.path), BOIL)
        result = workspace.select_bundle(first, NO_BAKE)
        self.assertTrue(result["changed"])
        self.assertEqual(workspace.open(self.ws.path).selected(), no_bake)

    def test_a_workspace_opened_before_a_change_acts_on_it(self):
        first = workspace.open(self.ws.path)
        boil = self.selected(BOIL, workspace.open(self.ws.path))
        with first.lock():
            self.assertEqual(first.selected(), boil)


class RecipeTest(WorkspaceCase):
    def setUp(self):
        super().setUp()
        self.ref = self.selected()

    def draft(self, **changes):
        """The next personal recipe, or a next revision of it."""
        stored = [r for r in workspace.recipe_list(self.ws) if r["id"] == "my-baseline"]
        return self.personal(parent_revision=len(stored) or None, **changes)

    def test_the_core_assigns_the_next_revision_and_keeps_the_parent(self):
        made = workspace.recipe_create(self.ws, self.draft(goal="  softer, please  "))
        self.assertEqual((made["id"], made["revision"], made["bundle"]),
                         ("my-baseline", 1, self.ref))
        parent = self.ws.root / "recipes" / BOIL / "my-baseline" / "1.json"
        before = parent.read_bytes()
        self.assertEqual(workspace.recipe_create(self.ws, self.draft())["revision"], 2)
        self.assertEqual(parent.read_bytes(), before)
        got = workspace.recipe_get(self.ws, "my-baseline", revision=1)
        self.assertEqual((got["goal"], got["derived_from"]),
                         ("  softer, please  ", {"id": "baseline", "revision": 1}))
        self.assertEqual(workspace.recipe_create(self.ws, self.draft(revision=3))["revision"], 3)

    def test_revision_and_parent_are_checked(self):
        for recipe, code in (
            (self.draft(revision=2), "conflict"), (self.draft(revision="1"), "invalid"),
            ({**self.draft(), "parent_revision": 1}, "invalid"),  # a new recipe has none
        ):
            with self.subTest(code=code, parent=recipe["parent_revision"],
                              rev=recipe.get("revision")):
                self.assertCode(code, workspace.recipe_create, self.ws, recipe)
        workspace.recipe_create(self.ws, self.draft())
        for parent in (None, 7):
            self.assertCode("invalid", workspace.recipe_create, self.ws,
                            {**self.draft(), "parent_revision": parent})

    def test_personal_ids_start_with_my(self):
        for ident, suggestion in (("baseline", "my-baseline"), ("fresh-idea", "my-fresh-idea"),
                                  ("a" * 64, "my-" + "a" * 61)):
            with self.subTest(ident=ident[:10]):
                for call in (workspace.recipe_create, workspace.recipe_validate):
                    error = self.assertCode("invalid", call, self.ws, self.draft(id=ident))
                    self.assertIn(repr(suggestion), error.message)

    def test_derived_from_must_name_a_stored_recipe(self):
        for origin in ({"id": "baseline", "revision": 2}, {"id": "nothing", "revision": 1}):
            with self.subTest(origin=origin):
                self.assertCode("not_found", workspace.recipe_create, self.ws,
                                self.draft(derived_from=origin))
        for origin in ({"id": "../x", "revision": 1}, "baseline", {"id": "baseline"}):
            self.assertCode("invalid", workspace.recipe_create, self.ws,
                            self.draft(derived_from=origin))
        recipe = self.draft()
        del recipe["derived_from"]
        self.assertEqual(workspace.recipe_create(self.ws, recipe)["revision"], 1)

    def test_the_bundle_must_be_an_installed_snapshot(self):
        for change in ({"digest": "0" * 64}, {"version": "0.9.0"}, {"id": "other"},
                       {"digest": self.ref["digest"][:12] + "0" * 52}):
            with self.subTest(change=change):
                recipe = self.draft(bundle={**self.ref, **change})
                self.assertCode("not_found", workspace.recipe_create, self.ws, recipe)
        for bad in (None, {"id": BOIL}, {**self.ref, "id": "../x"}):
            self.assertCode("invalid", workspace.recipe_create, self.ws, self.draft(bundle=bad))
        self.assertCode("invalid", workspace.recipe_create, self.ws, [])
        self.assertCode("invalid", workspace.recipe_create, self.ws, self.draft(id="../x"))

    def test_validate_reports_and_writes_nothing(self):
        before = files(self.ws.root)
        self.assertEqual(workspace.recipe_validate(self.ws, self.draft())["revision"], 1)
        error = self.assertCode("invalid", workspace.recipe_validate, self.ws,
                                self.draft(formula={"boil_seconds": 5}))
        self.assertIn("boil_seconds", error.details[0]["path"])
        self.assertCode("invalid", workspace.recipe_create, self.ws,
                        self.draft(formula={"boil_seconds": 5}))
        self.assertEqual(files(self.ws.root), before)

    def test_two_workspaces_stay_separate(self):
        other = self.make_workspace("other")
        self.selected(ws=other)
        workspace.recipe_create(self.ws, self.draft())
        workspace.profile_update(self.ws, {"a": 1})
        self.assertEqual(workspace.profile_get(other)["revision"], 0)
        self.assertNotEqual(other.info["id"], self.ws.info["id"])
        self.assertCode("not_found", workspace.recipe_get, other, "my-baseline")


class CliCase(WorkspaceCase):
    def run_cli(self, *argv, stdin=None, ws=None):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        given = io.TextIOWrapper(io.BytesIO(json.dumps(stdin).encode()))
        with contextlib.redirect_stdout(out), mock.patch.object(sys, "stdin", given):
            status = cli.main(["--workspace", str(ws or self.ws.path), *argv])
        out.seek(0)
        return status, json.loads(out.read())

    def data(self, *argv, **kwargs):
        status, answer = self.run_cli(*argv, **kwargs)
        self.assertEqual(status, 0, answer)
        return answer["data"]


class CliTest(CliCase):
    def test_from_an_empty_directory_to_a_recipe(self):
        target = self.tmp / "cli"
        target.mkdir()
        made = self.data("workspace", "init", "--language", "de", "--timezone", "Europe/Berlin",
                         ws=target)
        self.assertEqual(self.data("workspace", "show", ws=target), made)
        self.assertEqual(self.data("profile", "get", ws=target)["revision"], 0)
        self.data("profile", "update", "--input", "-", stdin={"a": 1}, ws=target)
        status, answer = self.run_cli("profile", "update", "--input", "-", stdin={"a": 2},
                                      ws=target)
        self.assertEqual((status, answer["error"]["code"]), (2, "usage"))
        self.data("profile", "update", "--input", "-", "--expect-revision", "1",
                  stdin={"a": 2}, ws=target)
        ref = self.install(ws=workspace.open(target))
        chosen = self.data("bundle", "select", BOIL, "--version", "0.1.0",
                           "--digest", ref["digest"][:12], ws=target)
        self.assertEqual(chosen["selected"], ref)
        self.assertEqual(len(self.data("recipe", "list", ws=target)["recipes"]), 1)
        recipe = self.data("recipe", "get", "baseline", "--revision", "1", "--bundle", BOIL,
                           ws=target)
        del recipe["revision"]
        recipe["id"] = "my-baseline"
        self.assertEqual(
            self.data("recipe", "validate", "--input", "-", stdin=recipe, ws=target)["revision"],
            1)
        self.assertEqual(
            self.data("recipe", "create", "--input", "-", stdin=recipe, ws=target)["revision"], 1)

    def test_updates_are_compared_with_the_selected_snapshot(self):
        old = self.selected()
        new = self.new_version(BOIL, "0.2.0", lambda r: r.update(revision=2, parent_revision=1))
        answer = self.data("bundle", "check-update", BOIL)
        self.assertEqual((answer["installed"]["digest"], answer["up_to_date"]),
                         (old["digest"], False))
        answer = self.data("bundle", "update", BOIL, "--trust-source",
                           f"local:{self.tmp}/f/{BOIL}")
        self.assertEqual((answer["installed"]["digest"], answer["provenance"]["bundle"]),
                         (old["digest"], new))
        self.assertEqual(workspace.open(self.ws.path).info["selected_bundle"], old)
        self.data("bundle", "select", BOIL)
        self.assertTrue(self.data("bundle", "check-update", BOIL)["up_to_date"])

    def test_bundle_changes_take_the_workspace_lock(self):
        source = f"local:{self.source(BOIL)}"
        with mock.patch("doughjo.workspace.LOCK_TIMEOUT", 0.1), self.ws.lock():
            status, answer = self.run_cli("bundle", "install", BOIL, "--trust-source", source)
            self.assertEqual((status, answer["error"]["code"]), (4, "conflict"))
            self.assertEqual(self.data("bundle", "list"), {"bundles": []})
        self.data("bundle", "install", BOIL, "--trust-source", source)
        self.source(BOIL).joinpath("instructions.md").write_text("Changed.")
        with mock.patch("doughjo.workspace.LOCK_TIMEOUT", 0.1), self.ws.lock():
            for argv in (("bundle", "update", BOIL, "--trust-source", source),
                         ("bundle", "select", BOIL)):
                with self.subTest(argv=argv):
                    status, answer = self.run_cli(*argv)
                    self.assertEqual((status, answer["error"]["code"]), (4, "conflict"))
            self.assertEqual(len(self.data("bundle", "list")["bundles"]), 1)

    def test_other_changes_go_on_while_a_bundle_is_fetched(self):
        source = f"local:{self.source(BOIL)}"
        materialise, made = install._materialise, []

        def slow(location, destination):
            other = workspace.open(self.ws.path)
            made.append(workspace.profile_update(
                other, {"n": len(made)}, len(made))["revision"])
            install.installed(other.root)  # leaves what is being staged alone
            return materialise(location, destination)

        with mock.patch("doughjo.workspace.LOCK_TIMEOUT", 0.1), \
                mock.patch("doughjo.install._materialise", slow):
            self.data("bundle", "install", BOIL, "--trust-source", source)
            self.source(BOIL).joinpath("instructions.md").write_text("Changed.")
            self.data("bundle", "update", BOIL, "--trust-source", source)
        self.assertEqual(made, [1, 2])
        self.assertEqual(len(self.data("bundle", "list")["bundles"]), 2)


if __name__ == "__main__":
    unittest.main()
