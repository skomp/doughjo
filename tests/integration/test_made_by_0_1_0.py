"""A workspace that the program of 0.1.0 made: its records go on unchanged."""

import json
import shutil
from unittest import mock

from doughjo import workspace
from tests import ROOT
from tests.unit.test_catalog import entry
from tests.unit.test_workspace import CliCase, files

FIXTURE = ROOT / "tests" / "fixtures" / "workspaces" / "made-by-0.1.0"
ID = "two-ways"
CONFIRMED = ("--basis", "user_confirmed", "--at", "now")


class OldWorkspaceCase(CliCase):
    def setUp(self):
        super().setUp()
        self.expected = json.loads((FIXTURE / "expected.json").read_text("utf-8"))
        self.clock = self.expected["clock"]
        patch = mock.patch.object(workspace.Workspace, "now",
                                  lambda ws: f"2026-12-30T{self.clock}:00+01:00")
        patch.start()
        self.addCleanup(patch.stop)
        target = self.tmp / "old"
        shutil.copytree(FIXTURE / "workspace", target / ".doughjo")
        (target / ".doughjo" / ".gitignore").write_text("*\n")
        (target / ".doughjo" / "lock").touch()
        self.ws = workspace.open(target)
        self.old = self.ws.selected()
        self.plans = self.expected["plans"]

    def update(self, version="0.2.0", change=lambda manifest: None, recipe=lambda recipe: None):
        """Install and select a release with several workflows, as 'bundle select' does."""
        folder = self.tmp / "releases" / version
        shutil.copytree(ROOT / "tests" / "fixtures" / "bundles" / ID, folder)

        def edit(name, change):
            value = json.loads((folder / name).read_text("utf-8"))
            change(value)
            (folder / name).write_text(json.dumps(value), "utf-8")
        for name in ("quick", "slow"):
            edit(f"recipes/{name}.json", lambda r: r["bundle"].update(version=version))
        edit("recipes/quick.json", lambda r: r.update(revision=2, parent_revision=1))
        edit("recipes/quick.json", recipe)
        edit("bundle.json", lambda m: m.update(version=version))
        edit("bundle.json", change)
        self.configure((f"v{version[2]}", self.file_catalog(f"c{version}", entry(
            ID, {"type": "local", "path": str(folder)}))))
        self.data("bundle", "install", ID, "--trust-source", f"local:{folder}")
        self.data("bundle", "select", ID, "--version", version)

    def assertRefused(self, status, code, *argv, words=(), **kwargs):
        before = files(self.ws.root)
        found, answer = self.run_cli(*argv, **kwargs)
        self.assertEqual((found, answer.get("error", {}).get("code")), (status, code), answer)
        for word in words:
            self.assertIn(word, answer["error"]["message"])
        self.assertEqual(files(self.ws.root), before)
        return answer["error"]

    def times(self, plan, *idents):
        found = {s["id"]: s["duration_minutes"] for s in plan["steps"]}
        return [(found[ident]["min"], found[ident]["max"]) for ident in idents]


class SameAnswersTest(OldWorkspaceCase):
    def check(self, but=()):
        for argv, status, answer in self.expected["answers"]:
            if argv not in but:
                with self.subTest(argv=argv):
                    self.assertEqual(self.run_cli(*argv), (status, answer))
        for name, export in self.expected["exported"].items():
            if export["argv"] in but:
                continue
            target = self.tmp / f"{self.ws.selected()['version']}-{name}"
            self.data("export", *export["argv"], "--to", str(target))
            self.assertEqual({p.name for p in target.iterdir()}, set(export["files"]))
            for file, body in export["files"].items():
                with self.subTest(name=name, file=file):
                    found = (target / file).read_text("utf-8")
                    if file.endswith(".json"):
                        found, body = json.loads(found), json.loads(body)
                        del found["exported_at"], body["exported_at"]
                    self.assertEqual(found, body)

    def test_as_0_1_0_gave_them(self):
        self.check()

    def test_also_with_a_newer_release_selected(self):
        before = files(self.ws.root)
        self.update()
        self.check(but=[["recipe", "get", "quick"]])  # the newest revision is another one now
        now = files(self.ws.root)
        self.assertEqual({name for name in before if now[name] != before[name]},
                         {"workspace.json"})


class GoOnTest(OldWorkspaceCase):
    OLD_BAKE, NEW_BAKE = (8, 12), (10, 15)  # minutes, in the release of then and of now

    def setUp(self):
        super().setUp()
        self.update()

    def test_the_run_in_the_middle(self):
        run = self.expected["running"]
        seen = self.data("run", "status", run)
        self.assertEqual(seen["current_step"]["id"], "rest")
        self.clock = "14:20"
        self.data("run", "prepare", run, "--preparation", "heat-oven", "--started", "--at", "now")
        self.clock = "14:55"
        seen = self.data("run", "advance", run, "--step", "rest", *CONFIRMED)
        self.assertEqual(seen["current_step"]["settings"], {"temperature_c": 210})
        self.data("run", "event", run, "--input", "-", stdin=[
            {"type": "deviation_proposed", "id": "longer", "data": {
                "reason": "pale", "impact": "none", "changes": [{
                    "step_id": "bake", "field": "duration_minutes",
                    "to": {"min": 15, "max": 20}}]}},
            {"type": "deviation_approved", "data": {"proposal_id": "longer",
                                                    "statement": "yes"}}])
        self.clock = "15:15"
        self.data("run", "advance", run, "--step", "bake", *CONFIRMED)
        self.assertEqual(self.data("run", "finish", run, "--at", "now")["status"], "finished")
        self.data("review", "save", run, "--input", "-", stdin={
            "target": "soft", "evaluation": {"crumb": 4}, "cooling_minutes": 30,
            "observations": [], "hypotheses": []})
        self.data("history", "compare", self.expected["finished"], run)
        self.data("export", "run", run, "--to", str(self.tmp / "out"))

    def test_the_approved_plan_that_waits(self):
        self.data("run", "advance", self.expected["running"], "--step", "rest", *CONFIRMED)
        self.data("run", "abandon", self.expected["running"])
        ident = self.plans["waiting"]
        begun = self.data("run", "start", "--plan", ident, "--revision", "1", "--at", "now")
        kept = self.ws.read(f"runs/{begun['run_id']}/plan.json")
        self.assertEqual(self.times(kept, "rest", "bake"), [(45, 50), self.OLD_BAKE])
        self.assertEqual(kept["bundle"]["version"], "0.1.0")

    def test_the_plan_that_nobody_approved(self):
        ident = self.plans["open"]
        for _ in range(2):
            made = self.data("plan", "validate", ident, "--full")
            self.assertEqual(self.times(made["plan"], "bake"), [self.OLD_BAKE])
            self.assertEqual(made["findings"], [])
            self.data("plan", "approve", ident, "--revision", "1", "--statement", "yes")

    def test_a_recipe_without_a_workflow_keeps_the_one_it_was_made_with(self):
        made = self.data("plan", "create", "--recipe", "quick", "--revision", "1", "--full")
        self.assertEqual((made["bundle"]["version"], made["workflow"]["id"]), ("0.2.0", "direct"))
        self.assertEqual([s["id"] for s in made["steps"]], ["mix", "rest", "bake"])
        made = self.data("plan", "create", "--recipe", "my-quick", "--full")
        self.assertEqual(made["workflow"]["id"], "direct")
        self.assertEqual(self.times(made, "rest", "bake"), [(45, 50), self.NEW_BAKE])
        self.data("plan", "approve", made["id"], "--revision", "1", "--statement", "yes")

    def test_it_is_not_the_first_of_the_list(self):
        self.update("0.3.0", lambda m: m["workflows"].reverse())
        made = self.data("plan", "create", "--recipe", "my-quick", "--full")
        self.assertEqual((made["bundle"]["version"], made["workflow"]["id"]), ("0.3.0", "direct"))

    def test_a_release_without_that_workflow(self):
        def drop(manifest):
            manifest.update(workflows=["workflows/overnight.json"],
                            baseline_recipes=["recipes/slow.json"])
        self.update("0.3.0", drop)
        error = self.assertRefused(2, "invalid", "plan", "create", "--recipe", "my-quick", words=(
            "'my-quick'", "'direct'", "two-ways 0.1.0", "two-ways 0.3.0", "overnight", "Select"))
        self.assertEqual([f["path"] for f in error["details"]], ["recipe#/workflow"])
        self.data("bundle", "select", ID, "--version", "0.1.0")
        made = self.data("plan", "create", "--recipe", "my-quick", "--full")
        self.assertEqual(made["bundle"]["version"], "0.1.0")

    def test_the_release_it_was_made_for_is_gone(self):
        shutil.rmtree(self.ws.root / "bundles" / ID /
                      f"{self.old['version']}-{self.old['digest'][:12]}")
        self.assertRefused(3, "not_found", "plan", "create", "--recipe", "my-quick", words=(
            "0.1.0", "is not installed", "Install", "new revision", "direct, overnight"))
        # What was resolved already needs no bundle.
        self.data("plan", "validate", self.plans["open"])
        self.data("run", "advance", self.expected["running"], "--step", "rest", *CONFIRMED)
        # The way out that the message names.
        own = self.data("recipe", "get", "my-quick")
        del own["revision"]
        own.update(parent_revision=2, workflow="direct", bundle=self.ws_selected())
        self.data("recipe", "create", "--input", "-", stdin=own)
        made = self.data("plan", "create", "--recipe", "my-quick", "--full")
        self.assertEqual(made["workflow"]["id"], "direct")

    def ws_selected(self):
        return workspace.open(self.ws.path).selected()


class ShippedRecipeTest(OldWorkspaceCase):
    def test_a_recipe_that_only_gained_its_workflow_needs_a_new_revision(self):
        def as_before(recipe):
            stored = self.data("recipe", "get", "quick")
            recipe.clear()
            recipe.update(stored, workflow="direct",
                          bundle={"id": ID, "version": "0.2.0"})
        with self.assertRaises(AssertionError) as caught:
            self.update(recipe=as_before)
        self.assertIn("new revision", str(caught.exception))
        self.assertEqual(workspace.open(self.ws.path).selected(), self.old)
        self.assertRefused(4, "conflict", "bundle", "select", ID, "--version", "0.2.0",
                           words=("'quick' revision 1", "needs a new revision"))
