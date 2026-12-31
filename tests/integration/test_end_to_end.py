"""A whole bake through ``bin/doughjo``, each command in a process of its own.

Nothing here imports the package. Two Git repositories, one with the catalogue and one with the
bundle, are made in a temporary directory, and so are HOME and XDG_*. Everything a later command
knows, it knows from the workspace.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "bundles" / "boil-and-bake"
ID = "boil-and-bake"
AT = f"grain/{ID}"
# What of this repository a plugin needs. The copy has nothing else.
PLUGIN = (".claude-plugin", "bin", "catalogs", "core", "knowledge", "skills")
EQUIPMENT = {"oven": {"available": True, "max_temperature_c": 250},
             "tray": {"available": True, "max_temperature_c": 230},
             "pot": {"available": True, "max_temperature_c": 200},
             "bowl": {"available": True}}
NEW_TEXT = "Bake as the second version says."


def real_bundles():
    """The checkout with the Brötchen bundle, or None."""
    given = os.environ.get("DOUGHJO_BUNDLES")
    path = Path(given) if given else ROOT.parent / "doughjo-bundles"
    return path if (path / "catalog.json").is_file() else None


class EndToEndCase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doughjo-e2e-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.plugin = ROOT
        self.home("home")
        self.work = self.tmp / "baking"
        self.work.mkdir()

    def home(self, name):
        """Use a HOME of this name, empty if it is new."""
        home = self.tmp / name
        home.mkdir(exist_ok=True)
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(home), "LC_ALL": "C.UTF-8",
            "XDG_CONFIG_HOME": str(home / "config"), "XDG_CACHE_HOME": str(home / "cache"),
            "DOUGHJO_ALLOW_FILE_GIT": "1",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.org",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.org"}

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, repo):
        if not (repo / ".git").exists():
            self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "A version")
        return self.git(repo, "rev-parse", "HEAD")

    def raw(self, *args, given=None):
        body = given if given is None or isinstance(given, str) else json.dumps(given)
        done = subprocess.run([str(self.plugin / "bin" / "doughjo"), *map(str, args)],
                              cwd=self.work, env=self.env, input=body or "",
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.stderr, "", args)
        return done.returncode, json.loads(done.stdout)

    def do(self, *args, given=None):
        code, answer = self.raw(*args, given=given)
        self.assertEqual((code, answer["ok"]), (0, True), answer)
        return answer["data"]

    def refused(self, status, code, *args, given=None):
        got, answer = self.raw(*args, given=given)
        self.assertEqual((got, answer["ok"], answer["error"]["code"]),
                         (status, False, code), answer)
        return answer["error"]

    def tell(self, run, *events):
        return self.do("run", "event", run, "--input", "-", given=list(events))

    def assertMinutes(self, found, expected):
        """The tests take a while themselves: up to two minutes more is right."""
        self.assertGreaterEqual(found, expected)
        self.assertLess(found, expected + 2)

    def files(self, below):
        return {p.relative_to(below).as_posix(): p.read_bytes()
                for p in below.rglob("*") if p.is_file()}


class SyntheticCase(EndToEndCase):
    def setUp(self):
        super().setUp()
        self.bundles, self.catalogue = self.tmp / "bundles", self.tmp / "catalogue"
        shutil.copytree(FIXTURE, self.bundles / AT)
        self.first = self.commit(self.bundles)
        self.source = f"git:file://{self.bundles}@main:{AT}"
        self.catalogue.mkdir()
        (self.catalogue / "breads.json").write_text(json.dumps(self.catalogue_text()))
        self.commit(self.catalogue)

    def catalogue_text(self):
        return {"catalog_version": 1, "bundles": [{
            "id": ID, "title": {"en": "Synthetic"}, "description": {"en": "For tests"},
            "version": "0.1.0", "subjects": ["synthetic"],
            "source": {"type": "git", "url": f"file://{self.bundles}", "ref": "main",
                       "path": AT}}]}

    def publish_second_version(self):
        folder = self.bundles / AT
        manifest = json.loads((folder / "bundle.json").read_text())
        manifest["version"] = "0.2.0"
        (folder / "bundle.json").write_text(json.dumps(manifest))
        recipe = json.loads((folder / "recipes/baseline.json").read_text())
        recipe.update(revision=2, parent_revision=1)
        recipe["bundle"]["version"] = "0.2.0"
        recipe["ingredients"][1]["mass_g"] = 300
        (folder / "recipes/baseline.json").write_text(json.dumps(recipe))
        workflow = json.loads((folder / "workflows/main.json").read_text())
        bake = next(s for s in workflow["steps"] if s["id"] == "bake")
        bake["instruction"] = {"en": NEW_TEXT}
        bake["settings"]["temperature_c"] = 200
        (folder / "workflows/main.json").write_text(json.dumps(workflow))
        return self.commit(self.bundles)

    def add_catalogue(self):
        self.do("catalog", "remove", "builtin")
        added = self.do("catalog", "add", "--input", "-", given={"id": "mine", "source": {
            "type": "git", "url": f"file://{self.catalogue}", "ref": "main",
            "path": "breads.json"}})
        self.assertEqual(added["status"]["status"], "fresh")

    def install(self, catalogue):
        """From an empty folder to an installed and selected bundle."""
        self.refused(3, "not_found", "run", "status")
        made = self.do("workspace", "init", "--language", "en", "--timezone", "Europe/Berlin")
        self.assertIsNone(made["selected_bundle"])
        offer, = self.do("catalog", "discover")["bundles"]
        self.assertEqual((offer["catalog"], offer["id"], offer["version"], offer["source"]),
                         (catalogue, ID, "0.1.0", self.source))
        self.assertEqual(self.do("bundle", "list")["bundles"], [])
        self.assertEqual(self.do("bundle", "inspect", ID)["source"], self.source)
        self.assertEqual(self.refused(8, "untrusted_source", "bundle", "install", ID)
                         ["details"]["source"], self.source)
        self.assertFalse((self.work / ".doughjo" / "bundles" / ID).exists())
        put = self.do("bundle", "install", ID, "--trust-source", self.source)
        self.assertEqual((put["commit"], put["bundle"]["version"]), (self.first, "0.1.0"))
        self.do("bundle", "select", ID)
        return put["bundle"]["digest"]

    def plan(self):
        """A plan that a tray stops first, and that is agreed to after a change."""
        cool = {**EQUIPMENT, "tray": {"available": True, "max_temperature_c": 200}}
        self.assertEqual(self.do("profile", "update", "--input", "-", given={
            "equipment": cool, ID: {"room-temperature": 21}})["revision"], 1)
        plan = self.do("plan", "create", "--recipe", "baseline")
        finding, = plan["findings"]
        self.assertEqual((finding["level"], finding["code"], finding["where"], finding["values"]),
                         ("error", "temperature_exceeds_rating", ["bake"],
                          {"item": "tray", "rating": 200, "temperature": 220}))
        self.refused(5, "illegal_transition", "plan", "approve", plan["id"], "--revision", 1,
                     "--input", "-", given={"statement": "yes"})
        self.do("profile", "update", "--expect-revision", 1, "--input", "-",
                given={"equipment": {"tray": {"max_temperature_c": 230}}})
        plan = self.do("plan", "create", "--recipe", "baseline", "--plan", plan["id"])
        self.assertEqual((plan["revision"], plan["findings"], plan["approved"]), (2, [], False))
        self.assertEqual([(i["id"], i["mass_g"], i["percent"]) for i in plan["ingredients"]],
                         [("flour", 500, 100.0), ("water", 290, 58.0), ("salt", 10, 2.0)])
        self.assertEqual((plan["totals"]["total_g"], plan["pieces"]["total_g"]), (800.0, 760.0))
        self.assertEqual({k: plan["schedule"]["total"][k]
                          for k in ("earliest", "usual_min", "usual_max")},
                         {"earliest": 54, "usual_min": 59, "usual_max": 99})
        self.refused(5, "not_approved", "run", "start", "--plan", plan["id"], "--revision", 2)
        said = self.do("plan", "approve", plan["id"], "--revision", 2, "--input", "-",
                       given={"statement": "yes, \"exactly\" so – $5 it's worth"})
        self.assertEqual(said["approval"]["statement"], "yes, \"exactly\" so – $5 it's worth")
        return plan["id"]

    def start(self, plan, minutes_ago):
        begun = self.do("run", "start", "--plan", plan, "--revision", 2,
                        "--minutes-ago", minutes_ago)
        self.assertEqual((begun["step_number"], begun["step_total"], begun["state_version"]),
                         (1, 5, 1))
        self.assertEqual([p["id"] for p in begun["preparations_due_now"]], ["heat-oven"])
        return begun["run_id"]


class WholeBakeTest(SyntheticCase):
    def test_from_two_repositories_to_an_export(self):
        self.add_catalogue()
        digest = self.install("mine")
        plan = self.plan()
        run = self.start(plan, 90)
        again = self.do("run", "start", "--plan", plan, "--revision", 2, "--at", "now")
        self.assertEqual((again["run_id"], again["state_version"], again["created"]),
                         (run, 1, False))
        self.assertMinutes(again["elapsed"]["minutes"], 90)

        # Prepare, and what happens while it proves.
        seen = self.do("run", "advance", run, "--step", "prepare", "--basis", "user_reported",
                       "--minutes-ago", 80)
        self.assertEqual((seen["current_step"]["id"], seen["step_number"]), ("prove", 2))
        self.refused(5, "illegal_transition", "run", "advance", run, "--step", "bake",
                     "--basis", "user_reported")
        self.tell(run, {"type": "preparation_started", "minutes_ago": 70,
                        "data": {"preparation_id": "heat-oven"}},
                  {"type": "observation", "minutes_ago": 60,
                   "data": {"kind": "look", "note": "Klebt noch, \"wie Honig\" 🥖"}})

        # A new version comes out and is installed while the bake goes on.
        second = self.publish_second_version()
        news = self.do("bundle", "check-update", ID)
        self.assertEqual((news["up_to_date"], news["available"]["version"]), (False, "0.2.0"))
        put = self.do("bundle", "update", ID, "--trust-source", self.source)["provenance"]
        self.assertEqual((put["commit"], put["bundle"]["version"]), (second, "0.2.0"))
        self.do("bundle", "select", ID)
        self.assertEqual(self.do("workspace", "show")["selected_bundle"]["version"], "0.2.0")
        self.assertEqual({b["bundle"]["version"] for b in self.do("bundle", "list")["bundles"]},
                         {"0.1.0", "0.2.0"})
        shown = self.do("bundle", "show", "--run", run)
        self.assertEqual((shown["version"], shown["digest"]), ("0.1.0", digest))
        self.assertNotIn(NEW_TEXT, (Path(shown["path"]) / "workflows/main.json").read_text())

        # The computer is off for a while: another place, an empty HOME, and no repositories.
        before = self.do("run", "status")
        self.move_away()
        after = self.do("run", "status")
        for seen in (before, after):
            for part in (seen, *seen["preparations_outstanding"]):
                part.pop("now", None), part.pop("elapsed", None)
        self.assertEqual(after, before)
        self.assertMinutes(self.do("run", "status")["elapsed"]["minutes"], 80)
        self.assertEqual(after["recent_observations"][0]["note"], "Klebt noch, \"wie Honig\" 🥖")

        # A change that is asked for, one that is not possible, and one that just happened.
        warned = self.tell(run, {"type": "deviation_proposed", "id": "hot", "data": {
            "reason": "Faster", "impact": "The tray is at its limit",
            "changes": [{"step_id": "bake", "field": "settings.temperature_c", "to": 240}]}})
        self.assertIn("proposal_exceeds_rating", [w["code"] for w in warned["warnings"]])
        self.refused(5, "illegal_transition", "run", "event", run, "--input", "-",
                     given={"type": "deviation_approved",
                            "data": {"proposal_id": "hot", "statement": "yes"}})
        self.tell(run, {"type": "deviation_rejected", "data": {"proposal_id": "hot"}},
                  {"type": "deviation_proposed", "id": "cooler", "data": {
                      "reason": "Browns too fast", "impact": "Takes longer",
                      "changes": [{"step_id": "bake", "field": "settings.temperature_c",
                                   "to": 210}]}})
        self.assertEqual(self.do("run", "status")["open_deviations"][0]["id"], "cooler")
        self.tell(run, {"type": "deviation_approved",
                        "data": {"proposal_id": "cooler", "statement": "ja, mach das"}})
        self.tell(run, {"type": "step_completed", "step_id": "prove", "minutes_ago": 40,
                        "data": {"basis": "user_confirmed"}})
        self.do("run", "pause", run)
        self.assertEqual(self.do("run", "status")["status"], "paused")
        self.do("run", "resume", run)
        seen = self.do("run", "advance", run, "--step", "boil", "--basis", "user_reported",
                       "--minutes-ago", 38)
        baking = seen["current_step"]
        self.assertEqual((baking["id"], baking["instruction"], baking["settings"]),
                         ("bake", "Bake until browned.",
                          {"temperature_c": 210, "mode": "top-bottom"}))
        self.assertMinutes(seen["elapsed"]["minutes"], 38)
        self.refused(5, "illegal_transition", "run", "finish", run)
        self.tell(run, {"type": "step_completed", "step_id": "bake", "minutes_ago": 18,
                        "data": {"basis": "user_reported"}},
                  {"type": "step_skipped", "step_id": "cool", "data": {"reason": "Eaten warm"}})
        over = self.do("run", "finish", run, "--at", "now")
        self.assertEqual(over["status"], "finished")

        # The approved plan is as it was, and the journal has everything in order.
        stored = json.loads((self.work / f".doughjo/runs/{run}/plan.json").read_text())
        step = next(s for s in stored["steps"] if s["id"] == "bake")
        self.assertEqual((step["settings"]["temperature_c"], stored["bundle"]["version"],
                          stored["revision"]), (220, "0.1.0", 2))
        journal = [json.loads(line) for line in
                   (self.work / f".doughjo/runs/{run}/events.jsonl").read_text().splitlines()]
        self.assertEqual([e["type"] for e in journal], [
            "run_started", "step_completed", "preparation_started", "observation",
            "deviation_proposed", "deviation_rejected", "deviation_proposed",
            "deviation_approved", "step_completed", "paused", "resumed", "step_completed",
            "step_completed", "step_skipped", "finished"])
        self.assertEqual([e["seq"] for e in journal], list(range(1, 16)))

        self.review_and_change(run)
        self.export(run)

    def move_away(self):
        shutil.rmtree(self.bundles)
        shutil.rmtree(self.catalogue)
        moved = self.tmp / "other" / "place"
        moved.parent.mkdir()
        self.work.rename(moved)
        self.work = moved
        self.home("second-home")

    def review_and_change(self, run):
        """A review, and a recipe that follows from it and leaves the old one as it is."""
        self.assertEqual([f["path"] for f in self.do("review", "form", run)["fields"]], [["chew"]])
        body = {"target": "chewy", "evaluation": {"chew": 2},
                "cooling_minutes": {"value": None, "unknown_reason": "not_measured"},
                "observations": ["Soft after an hour"],
                "hypotheses": [{"statement": "Boiled too briefly", "confidence": "low",
                                "support": ["soft"], "alternatives": ["eaten warm"]}],
                "masses": {"cooled_g": 650, "cooled_cohort": "all eight"},
                "next_experiment": {"change": "Boil for 60 seconds", "hypothesis": "Chewier",
                                    "predicted_effect": "A firmer bite",
                                    "judged_by": "Biting"}}
        self.refused(2, "invalid", "review", "save", run, "--input", "-",
                     given={**body, "evaluation": {"chew": 9}})
        self.do("review", "save", run, "--input", "-", given=body)
        kept = self.do("review", "show", run)
        self.assertEqual(kept["bake_loss"],
                         {"percent": None, "reason": "not given: input_g, input_cohort"})
        compared = kept["comparison"]
        self.assertEqual((compared["skipped"], [d["event_id"] for d in compared["deviations"]]),
                         (["cool"], ["cooler"]))
        self.assertEqual([(s["step_id"], s["actual"]["minutes"] and round(s["actual"]["minutes"]))
                          for s in compared["steps"] if s["step_id"] != "boil"],
                         [("prepare", 10), ("prove", 40), ("bake", 20), ("cool", None)])
        # Said once more with a correction: a second review of the same bake.
        self.do("review", "save", run, "--input", "-",
                given={**body, "evaluation": {"chew": 3}})
        self.assertEqual(self.do("review", "show", run)["numbers"], [1, 2])
        (bake,) = self.do("history", "list")["runs"]
        self.assertEqual((bake["reviews"], bake["status"], bake["bundle"]["version"]),
                         ([1, 2], "finished", "0.1.0"))
        old = self.do("recipe", "get", "baseline", "--revision", 1)
        recipe = {k: v for k, v in old.items() if k != "revision"}
        recipe.update(id="my-chewy", parent_revision=None, title="Chewy", status="hypothesis",
                      changes=["Boil for 60 seconds instead of 40"], hypothesis="Chewier",
                      derived_from={"id": "baseline", "revision": 1},
                      formula={"boil_seconds": 60})
        self.do("recipe", "create", "--input", "-", given=recipe)
        self.do("recipe", "create", "--input", "-", given={
            **recipe, "parent_revision": 1, "formula": {"boil_seconds": 70}})
        self.assertEqual(self.do("recipe", "get", "baseline", "--revision", 1), old)
        self.assertEqual(self.do("recipe", "get", "my-chewy", "--revision", 1)["formula"],
                         {"boil_seconds": 60})
        self.assertEqual(self.do("recipe", "get", "my-chewy")["revision"], 2)

    def export(self, run):
        to = self.tmp / "export"
        self.do("export", "run", run, "--to", to)
        texts = {name: body.decode() for name, body in self.files(to).items()}
        self.assertEqual(sorted(name.rsplit(".", 1)[1] for name in texts), ["json", "md"])
        page = next(text for name, text in texts.items() if name.endswith(".md"))
        data = json.loads(next(text for name, text in texts.items() if name.endswith(".json")))
        self.assertIn("210", page)
        for text in texts.values():
            self.assertNotIn("Honig", text)  # a free note stays at home
            self.assertNotIn(str(self.tmp), text)
        self.assertTrue(data["left_out"])
        self.refused(4, "conflict", "export", "run", run, "--to", to)
        self.do("export", "run", run, "--to", self.tmp / "all", "--include-personal")
        self.assertIn("Honig", b"".join(self.files(self.tmp / "all").values()).decode())
        self.do("export", "review", run, "--to", self.tmp / "review")
        self.assertIn("Boiled too briefly",
                      b"".join(self.files(self.tmp / "review").values()).decode())

    def test_without_a_newer_version_nothing_is_offered(self):
        self.add_catalogue()
        self.install("mine")
        self.assertTrue(self.do("bundle", "check-update", ID)["up_to_date"])


class CopiedPluginTest(SyntheticCase):
    def test_the_first_part_from_a_copy_elsewhere(self):
        self.plugin = self.tmp / "installed" / "doughjo" / "0.1.0"
        for part in PLUGIN:
            shutil.copytree(ROOT / part, self.plugin / part, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        # The copy lists the synthetic bundle, so that an answer from the checkout would show.
        (self.plugin / "catalogs" / "builtin.json").write_text(json.dumps(self.catalogue_text()))
        self.env["PATH"] = os.pathsep.join(
            p for p in self.env["PATH"].split(os.pathsep) if not Path(p).is_relative_to(ROOT))
        self.assertNotIn(str(ROOT), " ".join(self.env.values()))
        self.install("builtin")
        run = self.start(self.plan(), 20)
        seen = self.do("run", "advance", run, "--step", "prepare", "--basis", "user_reported",
                       "--minutes-ago", 5)
        self.assertEqual(seen["current_step"]["id"], "prove")
        self.assertMinutes(seen["elapsed"]["minutes"], 5)

    def test_a_link_to_the_program_works(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "doughjo").symlink_to(ROOT / "bin" / "doughjo")
        self.plugin = self.tmp
        self.refused(3, "not_found", "workspace", "show")


class RealBundleTest(EndToEndCase):
    """The Brötchen bundle, from a copy of its checkout in a repository of its own."""

    def setUp(self):
        super().setUp()
        checkout = real_bundles()
        if checkout is None:
            self.skipTest("doughjo-bundles is not there: put its checkout beside this one or name "
                          "it in DOUGHJO_BUNDLES")
        self.bundles = self.tmp / "bundles"
        self.bundles.mkdir()
        shutil.copy(checkout / "catalog.json", self.bundles)
        shutil.copytree(checkout / "broetchen", self.bundles / "broetchen")
        self.commit(self.bundles)

    def test_every_step_from_the_catalogue_to_the_review(self):
        self.do("workspace", "init", "--language", "de", "--timezone", "Europe/Berlin")
        self.do("catalog", "add", "--input", "-", given={"id": "bundles", "source": {
            "type": "git", "url": f"file://{self.bundles}", "ref": "main",
            "path": "catalog.json"}})
        source = self.do("bundle", "inspect", "broetchen", "--catalog", "bundles")["source"]
        self.do("bundle", "install", "broetchen", "--catalog", "bundles", "--trust-source", source)
        self.do("bundle", "select", "broetchen")
        gear = {name: {"available": True} for name in
                ("scale", "bowl", "knife", "wire-rack", "oven-gloves", "tea-towel")}
        self.do("profile", "update", "--input", "-", given={"equipment": {
            **gear, "oven": {"available": True, "max_temperature_c": 250},
            "baking-tray": {"available": True, "max_temperature_c": 230}}})
        plan = self.do("plan", "create", "--recipe", "direct-baseline")
        self.assertEqual([f for f in plan["findings"] if f["level"] == "error"], [])
        self.assertEqual(plan["totals"]["total_g"], 830)
        self.assertEqual(plan["title"], "Einfache Weizenbrötchen von Hand (Ausgangsrezept)")
        self.do("plan", "approve", plan["id"], "--revision", 1, "--input", "-",
                given={"statement": "ja, genau so"})
        seen = self.do("run", "start", "--plan", plan["id"], "--revision", 1, "--at", "now")
        run, due = seen["run_id"], []
        for number, step in enumerate(plan["steps"], 1):
            with self.subTest(step=step["id"]):
                self.assertEqual((seen["current_step"]["id"], seen["step_number"],
                                  seen["step_total"]), (step["id"], number, len(plan["steps"])))
                self.assertTrue(seen["current_step"]["instruction"])
            for preparation in seen["preparations_due_now"]:
                due.append((step["id"], preparation["id"]))
                self.tell(run, {"type": "preparation_done", "occurred_at": "now",
                                "data": {"preparation_id": preparation["id"]}})
            seen = self.do("run", "advance", run, "--step", step["id"], "--basis",
                           "user_reported", "--at", "now")
        self.assertEqual(due, [("bulk", "lay-out-tools"), ("bulk", "prepare-tray"),
                               ("bench-rest", "prepare-moisture"), ("shape", "preheat"),
                               ("bake-closed", "clear-hot-place")])
        self.assertTrue(seen["can_finish"])
        self.do("run", "finish", run, "--at", "now")
        self.do("review", "save", run, "--input", "-", given={
            "target": "knusprig",
            "cooling_minutes": {"value": None, "unknown_reason": "not_measured"},
            "evaluation": {
                "style_target": {"description": "knusprig"},
                "cooled": {"minutes_after_baking": None}, "match_to_target": 4}})
        self.assertEqual(datetime.fromisoformat(
            self.do("history", "list")["runs"][0]["ended"]["occurred_at"]).tzinfo is None, False)


if __name__ == "__main__":
    unittest.main()
