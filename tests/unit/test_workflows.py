"""A bundle with several workflows, from selecting it to an export."""

import json
import shutil

from doughjo import export, history, install, plan, run, workspace
from tests.unit.test_run import RunCase
from tests.unit.test_workspace import BOIL

ID = "two-ways"
THINGS = {name: {"available": True, "max_temperature_c": 250}
          for name in ("bowl", "jar", "oven", "tray")}


class WorkflowCase(RunCase):
    def setUp(self):
        super().setUp()
        self.ref = self.selected(ID)
        workspace.profile_update(self.ws, {"equipment": THINGS}, 1)

    def own(self, origin="slow", **changes):
        """A recipe of the person's own, made from a shipped one."""
        recipe = workspace.recipe_get(self.ws, origin, revision=1)
        del recipe["revision"]
        recipe.update(id=f"my-{origin}", derived_from={"id": origin, "revision": 1}, **changes)
        return {key: value for key, value in recipe.items() if value is not ...}

    def release(self, version, **changes):
        """Install and select another release; ``changes`` are functions by file."""
        def edit(name, change):
            self.edit(ID, name, change)
        edit("bundle.json", lambda m: m.update(version=version))
        for name in ("quick", "slow"):
            edit(f"recipes/{name}.json", lambda r: r["bundle"].update(version=version))
        for name, change in changes.items():
            edit(name, change)
        ref = self.install(ID)
        workspace.select_bundle(self.ws, ID, digest=ref["digest"])
        return ref

    def version_1(self, version, workflow="direct"):
        """Install and select a release with one workflow, in the older form."""
        def older(manifest):
            manifest.pop("workflows", None), manifest.pop("references", None)
            manifest.update(schema_version=1, workflow=f"workflows/{workflow}.json",
                            baseline_recipes=["recipes/old.json"])
        old = json.loads((self.tmp / "f" / ID / "recipes/quick.json").read_text())
        old.pop("workflow")
        old.update(id="old", bundle={"id": ID, "version": version})
        (self.tmp / "f" / ID / "recipes/old.json").write_text(json.dumps(old))
        return self.release(version, **{"bundle.json": older})

    def steps(self, made):
        return {s["id"]: s["duration_minutes"] for s in made["steps"]}


class WorkflowOfTest(WorkflowCase):
    def test_the_one_that_the_recipe_names(self):
        quick, slow = (plan.create(self.ws, name) for name in ("quick", "slow"))
        self.assertEqual([p["workflow"]["id"] for p in (quick, slow)], ["direct", "overnight"])
        # The same step has other times, and the override of each recipe went to its own.
        self.assertEqual(self.steps(quick)["rest"], {"min": 40, "max": 50, "earliest": 40})
        self.assertEqual(self.steps(slow)["rest"], {"min": 90, "max": 150, "earliest": 75})
        self.assertEqual(self.steps(slow)["ripen"], {"min": 700, "max": 760, "earliest": 700})

    def test_an_override_of_a_plan_belongs_to_the_workflow_of_its_recipe(self):
        change = {"step_overrides": {"ripen": {"duration_minutes": {"min": 500, "max": 600}}}}
        self.assertEqual(self.steps(plan.create(self.ws, "slow", overrides=change))["ripen"],
                         {"min": 500, "max": 600, "earliest": 500})
        error = self.assertCode("invalid", plan.create, self.ws, "quick", overrides=change)
        self.assertIn("there is no step or preparation 'ripen'; there are 'mix', 'rest'",
                      error.message)

    def test_a_workflow_that_the_selected_release_does_not_have(self):
        self.release("0.2.0", **{"bundle.json": lambda m: m.update(
            workflows=["workflows/direct.json"], baseline_recipes=["recipes/quick.json"],
            references=[])})
        error = self.assertCode("invalid", plan.create, self.ws, "slow")
        for word in ("'slow'", "'overnight'", "two-ways 0.1.0", "two-ways 0.2.0", "direct"):
            self.assertIn(word, error.message)
        self.assertEqual([f["path"] for f in error.details], ["recipe#/workflow"])

    def test_a_release_of_version_1_is_selected_again(self):
        self.version_1("0.0.9")
        made = plan.create(self.ws, "quick")
        self.assertEqual((made["bundle"]["version"], made["workflow"]["id"]), ("0.0.9", "direct"))
        error = self.assertCode("invalid", plan.create, self.ws, "slow")
        self.assertIn("'overnight'", error.message)

    def test_a_release_that_is_gone_is_not_called_installed(self):
        made_for = workspace.recipe_get(self.ws, "slow")["bundle"]
        self.version_1("0.0.9")
        gone = self.ws.root / f"bundles/two-ways/{made_for['version']}-{made_for['digest'][:12]}"
        gone.rename(self.ws.root / "elsewhere")
        error = self.assertCode("invalid", plan.create, self.ws, "slow")
        self.assertIn("Install the release it was made for again, or make a recipe", error.message)

    def test_a_damaged_recipe_gets_the_same_answer(self):
        loaded = workspace.snapshot(self.ws, self.version_1("0.0.9"))
        recipe = workspace.recipe_get(self.ws, "slow")
        del recipe["step_overrides"], recipe["ingredients"]
        error = self.assertCode("invalid", workspace.workflow_of, self.ws, recipe, loaded)
        self.assertIn("'overnight'", error.message)

    def test_the_ways_out_work(self):
        """What the message says to do is done here, for each kind of recipe and release."""
        mine = self.own()
        mine["ingredients"][2]["in_pieces"] = False
        workspace.recipe_create(self.ws, mine)
        for version, release, way, change in (
            ("0.2.0", lambda: self.release("0.2.0", **{"bundle.json": lambda m: m.update(
                workflows=["workflows/direct.json"], baseline_recipes=["recipes/quick.json"],
                references=[])}), " and 'workflow' to one of its workflows; leave out "
             "'based_on'", {"workflow": "direct"}),
            ("0.0.9", lambda: self.version_1("0.0.9"), "; leave out 'workflow', 'based_on'", {}),
        ):
            ref = release()
            for name, first, parent in (
                    ("slow", "make a recipe of your own from it", None),
                    ("my-slow", "store a new revision of it", 1)):
                with self.subTest(version=version, recipe=name):
                    error = self.assertCode("invalid", plan.create, self.ws, name)
                    self.assertIn("Select the release it was made for, which is still installed, "
                                  f"or {first} for two-ways {version}: set 'bundle' to the "
                                  "'selected_bundle' of "
                                  f"'doughjo workspace show'{way}", error.message)
                    self.assertIn("in 'step_overrides' keep only steps that its workflow has",
                                  error.message)
                    # Only a recipe that has the key is told so, and only if it is refused.
                    self.assertEqual((name, version) == ("my-slow", "0.0.9"),
                                     "'in_pieces'" in error.message)
                    ident = "my-other" if parent is None else name
                    new = {key: value for key, value in mine.items()
                           if key not in ("workflow", "based_on")}
                    if version == "0.0.9":
                        new["ingredients"] = [{k: v for k, v in i.items() if k != "in_pieces"}
                                              for i in new["ingredients"]]
                    workspace.recipe_create(self.ws, {
                        **new, "id": ident, "bundle": ref, "parent_revision": parent,
                        "step_overrides": {}, **change})
                    made = plan.create(self.ws, ident)
                    self.assertEqual(made["workflow"]["id"], "direct")
            shutil.rmtree(self.ws.root / "recipes" / ID / "my-other")
            (self.ws.root / "recipes" / ID / "my-slow" / "2.json").unlink()

    def test_validate_and_approve_find_the_workflow_of_the_plan(self):
        made = plan.create(self.ws, "slow", overrides={"step_overrides": {
            "ripen": {"settings": {"place": "window"}}}})
        for found in (plan.validate(self.ws, made["id"])["findings"],
                      self.approve(made)["findings"]):
            self.assertEqual([(f["code"], f["where"]) for f in found],
                             [("setting_added", ["ripen"])])

    def test_a_plan_whose_workflow_is_not_in_its_bundle_is_damaged(self):
        made = plan.create(self.ws, "slow")
        path = self.ws.root / "plans" / made["id"] / "1.json"
        for wrong in ({"id": "gone"}, {"id": []}, {}, 5):
            path.write_text(json.dumps({**made, "workflow": wrong}))
            with self.subTest(wrong=wrong):
                self.assertCode("corrupt", plan.validate, self.ws, made["id"])

    def test_a_recipe_of_another_workflow_than_the_plan_is_damaged(self):
        made = plan.create(self.ws, "slow")
        path = self.ws.root / "plans" / made["id"] / "1.json"
        for wrong in ("direct", "gone", None, []):
            path.write_text(json.dumps({**made, "recipe": {**made["recipe"], "workflow": wrong}}))
            with self.subTest(wrong=wrong):
                self.assertCode("corrupt", plan.validate, self.ws, made["id"])
                self.assertCode("corrupt", self.approve, made)

    def test_a_damaged_reference(self):
        made = plan.create(self.ws, "slow")
        path = self.ws.root / "plans" / made["id"] / "1.json"
        untitled = {key: value for key, value in made["reference"].items() if key != "title"}
        for number, wrong in enumerate((None, [], 5, {}, {**made["reference"], "id": "other"},
                                         untitled)):
            path.write_text(json.dumps({**made, "reference": wrong}))
            with self.subTest(wrong=wrong):
                self.assertCode("corrupt", plan.validate, self.ws, made["id"])
                self.assertCode("corrupt", export.export, self.ws, "plan", [made["id"]],
                                self.tmp / f"damaged-{number}")
                self.assertCode("corrupt", self.approve, made)

    def test_the_equipment_of_all_workflows(self):
        self.assertEqual(plan.equipment_of_bundle(self.ws), ["bowl", "jar", "oven", "tray"])
        answer = self.data("profile", "equipment", "jar", "--available", "yes",
                           "--expect-revision", "2")
        self.assertEqual([w["code"] for w in answer["warnings"]], ["rating_kept"])

    def test_a_limit_recorded_once_holds_in_both_workflows(self):
        workspace.profile_update(self.ws, {"equipment": {"tray": {"max_temperature_c": 200}}}, 2)
        for name in ("quick", "slow"):
            finding, = plan.create(self.ws, name)["findings"]
            self.assertEqual((finding["code"], finding["where"], finding["values"]["item"]),
                             ("temperature_exceeds_rating", ["bake", "heat-oven"], "tray"))

    def test_a_change_during_a_run(self):
        made = plan.create(self.ws, "slow")
        self.approve(made)
        self.id = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        for event in ({"type": "deviation_proposed", "id": "x", "data": {
                          "reason": "warm", "impact": "none", "changes": [{
                              "step_id": "ripen", "field": "duration_minutes",
                              "to": {"min": 500, "max": 600}}]}},
                      {"type": "deviation_approved", "data": {"proposal_id": "x",
                                                              "statement": "yes"}}):
            run.append(self.ws, self.id, event)
        steps, _ = plan.with_changes(made, self.state()["changes"])
        self.assertEqual(steps[1]["duration_minutes"]["min"], 500)


class RecipeOfTwoWaysTest(WorkflowCase):
    def refused(self, recipe, *words):
        for call in (workspace.recipe_validate, workspace.recipe_create):
            error = self.assertCode("invalid", call, self.ws, recipe)
            for word in words:
                self.assertIn(word, error.message)
        self.assertTrue(all(set(f) >= {"level", "path", "message"} for f in error.details))
        return error

    def test_it_has_to_name_a_workflow(self):
        for value in (..., "gone", None, [], 1):
            with self.subTest(value=value):
                error = self.refused(self.own(workflow=value), "two-ways 0.1.0",
                                     "direct, overnight", "comes from", "'overnight'")
                self.assertEqual([f["path"] for f in error.details], ["recipe#/workflow"])
        error = self.refused({**self.own(workflow=...), "derived_from": None}, "direct, overnight")
        self.assertNotIn("comes from", error.message)
        for wrong in ({}, {"id": "gone", "revision": 1}, {"id": "../x", "revision": 1},
                      {"id": "slow", "revision": []}, 5):
            self.refused({**self.own(workflow=...), "derived_from": wrong}, "direct, overnight")

    def test_a_later_revision_is_told_the_workflow_of_its_parent(self):
        workspace.recipe_create(self.ws, self.own(workflow="direct", step_overrides={}))
        later = self.own(parent_revision=1, workflow=...)
        error = self.refused(later, "comes from")
        self.assertIn("'direct'", error.message)
        self.assertNotIn("'overnight'", error.message)

    def test_another_workflow_than_the_origin_is_a_warning(self):
        other = self.own(workflow="direct", step_overrides={})
        for call in (workspace.recipe_validate, workspace.recipe_create):
            warning, = call(self.ws, other)["findings"]
            self.assertEqual({key: warning[key] for key in ("level", "code", "path", "values")}, {
                "level": "warning", "code": "workflow_changed", "path": "recipe#/workflow",
                "values": {"before": "overnight", "after": "direct"}})
            self.assertIn("another process", warning["message"])
        # A revision is compared with its parent, not with what that one came from.
        again = workspace.recipe_create(self.ws, {**other, "parent_revision": 1})
        self.assertEqual(again["findings"], [])
        self.assertEqual(workspace.recipe_create(self.ws, self.own("quick"))["findings"], [])

    def test_another_workflow_than_the_origin_in_a_version_1_bundle(self):
        workspace.recipe_create(self.ws, self.own())
        mine = self.own(workflow=..., based_on=..., step_overrides={})
        mine["bundle"] = self.version_1("0.0.9")
        for recipe in (mine | {"id": "my-first"}, mine | {"parent_revision": 1}):
            for call in (workspace.recipe_validate, workspace.recipe_create):
                warning, = call(self.ws, recipe)["findings"]
                self.assertEqual((warning["code"], warning["path"], warning["values"]),
                                 ("workflow_changed", "recipe#/workflow",
                                  {"before": "overnight", "after": "direct"}))
        again = {**mine, "parent_revision": 2}
        self.assertEqual(workspace.recipe_create(self.ws, again)["findings"], [])

    def test_the_reference_is_one_of_the_release(self):
        error = self.refused(self.own(based_on="gone"), "recipe#/based_on", "school")
        self.assertEqual([f["path"] for f in error.details], ["recipe#/based_on"])
        workspace.recipe_create(self.ws, self.own(based_on=...))

    def test_a_recipe_of_a_version_1_bundle_has_neither_key(self):
        self.selected(BOIL)
        recipe = self.personal(workflow="boil-and-bake", based_on="school")
        error = self.refused(recipe)
        self.assertEqual([(f["path"], f["message"]) for f in error.details],
                         [("recipe#/based_on", "unknown key"), ("recipe#/workflow", "unknown key")])

    def test_the_list_gives_the_workflow(self):
        self.selected(BOIL)
        self.assertEqual({r["id"]: r["workflow"] for r in workspace.recipe_list(self.ws)},
                         {"baseline": None, "quick": "direct", "slow": "overnight"})

    def test_the_list_says_what_the_selected_release_does_not_have(self):
        def listed(other=False):
            return {(r["bundle"], r["id"], r["revision"]): r.get("in_selected_bundle")
                    for r in workspace.recipe_list(self.ws) if other or r["bundle"] == ID}
        workspace.recipe_create(self.ws, self.own())
        mine = {(ID, "my-slow", 1): None}  # says nothing of a person's own
        self.assertEqual(listed(), {(ID, "quick", 1): True, (ID, "slow", 1): True, **mine})
        # An unchanged recipe keeps the version it came with first.
        self.release("0.2.0", **{"bundle.json": lambda m: m.update(
            workflows=["workflows/direct.json"], baseline_recipes=["recipes/quick.json"],
            references=[])})
        self.assertEqual(workspace.recipe_get(self.ws, "quick")["bundle"]["version"], "0.1.0")
        self.assertEqual(listed(), {(ID, "quick", 1): True, (ID, "slow", 1): False, **mine})
        self.release("0.3.0", **{"recipes/quick.json": lambda r: r.update(
            revision=2, parent_revision=1, goal="other")})
        self.assertEqual(listed(), {(ID, "quick", 1): False, (ID, "quick", 2): True,
                                    (ID, "slow", 1): False, **mine})
        self.selected(BOIL)
        self.assertEqual(listed(True)[BOIL, "baseline", 1], True)
        self.assertEqual(listed()[ID, "quick", 2], False)
        # Without the release it cannot be told, and the list still works.
        shutil.rmtree(self.ws.root / "bundles" / BOIL)
        self.assertEqual(set(listed(True).values()), {None})

    def test_a_recipe_that_changed_needs_a_new_revision(self):
        error = self.assertCode("conflict", self.release, "0.2.0", **{
            "recipes/slow.json": lambda r: r.pop("based_on")})
        self.assertIn("needs a new revision", error.message)


class OlderRecipeTest(WorkflowCase):
    """A recipe that names no workflow, planned with another release of version 1."""

    def setUp(self):
        super().setUp()
        self.old = self.version_1("0.0.8")

    def test_another_workflow_is_a_warning(self):
        self.version_1("0.0.9", "overnight")
        made = plan.create(self.ws, "old", 1)
        self.assertEqual(made["workflow"]["id"], "overnight")
        finding, = made["findings"]
        self.assertEqual((finding["level"], finding["code"], finding["where"], finding["values"]),
                         ("warning", "workflow_changed", ["recipe.bundle"],
                          {"before": "direct", "after": "overnight", "item": "old",
                           "recipe_version": "0.0.8", "plan_version": "0.0.9"}))
        self.assertIn("another process", finding["message"])
        self.assertEqual(plan.validate(self.ws, made["id"])["findings"], [finding])
        self.assertEqual(self.approve(made)["findings"], [finding])
        for language, words in (("en", "another process than"), ("de", "einen anderen Ablauf")):
            target = self.tmp / language
            export.export(self.ws, "plan", [made["id"]], target, language=language)
            self.assertIn(words, next(target.glob("*.md")).read_text("utf-8"))

    def test_the_same_workflow_with_other_steps_is_none(self):
        def longer(workflow):
            workflow["steps"][0]["duration_minutes"]["max"] += 5
        self.edit(ID, "workflows/direct.json", longer)
        self.version_1("0.0.9")
        made = plan.create(self.ws, "old", 1)
        self.assertEqual(made["findings"], [])
        self.assertNotIn("recipe_workflow", made)

    def test_without_its_release_it_is_not_known(self):
        self.version_1("0.0.9", "overnight")
        shutil.rmtree(
            self.ws.root / "bundles" / ID / f"0.0.8-{self.old['digest'][:12]}")
        self.assertEqual(plan.create(self.ws, "old", 1)["findings"], [])


class ReferenceTest(WorkflowCase):
    SCHOOL = {"id": "school", "title": {"en": "Overnight dough (synthetic)",
                                        "de": "Teig über Nacht (synthetisch)"},
              "publisher": "Example School (synthetic)",
              "source": "Worksheet 1, synthetic test data for Doughjo",
              "url": "https://example.org/worksheet-1", "read_on": "2027-01-02"}

    def test_a_plan_keeps_what_its_recipe_is_based_on(self):
        made = plan.create(self.ws, "slow")
        self.assertEqual((made["reference"], made["findings"]), (self.SCHOOL, []))
        seen = self.data("plan", "get", made["id"], "--language", "de")
        self.assertEqual(seen["reference"], {**self.SCHOOL, "title": self.SCHOOL["title"]["de"]})
        quick = plan.create(self.ws, "quick")
        self.assertNotIn("reference", quick)
        self.assertNotIn("reference", self.data("plan", "get", quick["id"]))

    def test_a_reference_without_an_address(self):
        self.release("0.2.0", **{"references/school.json": lambda r: r.pop("url")})
        made = plan.create(self.ws, "slow")
        self.assertNotIn("url", made["reference"])
        self.assertNotIn("http", self.sheet(made, "en"))

    def gone(self):
        self.release("0.2.0", **{
            "bundle.json": lambda m: m.pop("references"),
            "recipes/slow.json": lambda r: (r.pop("based_on"), r.update(
                revision=2, parent_revision=1))})
        return plan.create(self.ws, "slow", 1)

    def test_a_later_release_without_it_is_a_warning(self):
        made = self.gone()
        finding, = made["findings"]
        self.assertEqual((finding["level"], finding["code"], finding["where"], finding["values"]),
                         ("warning", "reference_missing", ["recipe.based_on"],
                          {"reference": "school", "plan_version": "0.2.0"}))
        self.assertNotIn("reference", made)
        self.assertEqual(plan.validate(self.ws, made["id"])["findings"], [finding])
        self.approve(made)
        for language, words in (("en", "based on “school”"), ("de", "beruht auf „school“")):
            self.assertIn(words, self.sheet(made, language))

    def sheet(self, made, language):
        target = self.tmp / f"sheet-{made['id']}-{language}"
        export.export(self.ws, "plan", [made["id"]], target, language=language)
        return next(target.glob("*.md")).read_text("utf-8")

    def test_the_sheet_says_that_the_recipe_is_not_the_original(self):
        made = plan.create(self.ws, "slow")
        for language, *words in (
                ("en", "A recipe of its own, not the original. It is based on: Overnight dough",
                 "read on 2027-01-02"),
                ("de", "Ein eigenständiges Rezept, nicht das Original. Grundlage: Teig über Nacht",
                 "gelesen am 2027-01-02")):
            text = self.sheet(made, language)
            line, = [line for line in text.splitlines() if words[0] in line]
            for word in (words[1], "Example School", "Worksheet 1", "example.org/worksheet-1"):
                self.assertIn(word, line)
        self.assertNotIn("not the original", self.sheet(plan.create(self.ws, "quick"), "en"))


class BakeCase(WorkflowCase):
    def bake(self, recipe):
        made = plan.create(self.ws, recipe)
        self.approve(made)
        self.id = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        for item in made["steps"]:
            self.done(item["id"])
        run.append(self.ws, self.id, {"type": "finished", "occurred_at": "now"})
        return self.id

    def exported(self, kind, ident, language="en"):
        target = self.tmp / f"{kind}-{ident}-{language}"
        export.export(self.ws, kind, [ident], target, language=language)
        page, record = (next(target.glob(f"*.{kind}")) for kind in ("md", "json"))
        return page.read_text("utf-8"), json.loads(record.read_text("utf-8"))


class ExportAndCompareTest(BakeCase):
    def test_a_recipe(self):
        text, record = self.exported("recipe", "slow")
        self.assertEqual((record["recipe"]["workflow"], record["recipe"]["based_on"]),
                         ("overnight", "school"))
        self.assertIn("- Process: With a preferment", text)
        self.assertIn("- Based on: Overnight dough", text)
        text, _ = self.exported("recipe", "slow", "de")
        self.assertIn("- Ablauf: Mit Vorteig", text)
        self.assertIn("- Beruht auf: Teig über Nacht", text)
        self.assertNotIn("Based on", self.exported("recipe", "quick")[0])

    def test_a_recipe_whose_release_is_gone_has_the_ids(self):
        shutil.rmtree(self.ws.root / "bundles" / ID)
        text, _ = self.exported("recipe", "slow")
        self.assertIn("- Process: overnight", text)
        self.assertIn("- Based on: school", text)

    def test_a_damaged_recipe(self):
        path = self.ws.root / "recipes" / ID / "slow" / "1.json"
        whole = json.loads(path.read_text("utf-8"))
        for number, wrong in enumerate((
                {"workflow": None}, {"workflow": []}, {"workflow": 5}, {"workflow": "gone"},
                {"based_on": []}, {"based_on": {}})):
            path.write_text(json.dumps({**whole, **wrong}))
            with self.subTest(wrong=wrong):
                self.assertCode("corrupt", export.export, self.ws, "recipe", ["slow"],
                                self.tmp / f"damaged-{number}")

    def test_a_run(self):
        ident = self.bake("slow")
        text, record = self.exported("run", ident)
        self.assertEqual((record["recipe"]["workflow"], record["recipe"]["based_on"]),
                         ("overnight", "school"))
        self.assertIn("- Process: With a preferment", text)
        self.assertIn("- Based on: Overnight dough", text)
        # Only the words of the approval: what the recipe names is no free note.
        self.assertIn({"what": "free notes", "count": 1}, record["left_out"])

    def test_two_runs_with_different_workflows(self):
        first, second = self.bake("quick"), self.bake("slow")
        found = history.compare(self.ws, first, second)
        self.assertIn({"kind": "workflow", "item": "workflow", "a": "direct", "b": "overnight"},
                      found["variables"])
        self.assertEqual(found["causal_note"], "several_changes")
        again = history.compare(self.ws, first, self.bake("quick"))
        self.assertNotIn("workflow", [v["kind"] for v in again["variables"]])


class NotInThePiecesTest(BakeCase):
    FAT = {"id": "fat", "name": {"en": "Fat", "de": "Fett"}, "role": "fat", "mass_g": 1500,
           "optional": False, "in_pieces": False}
    DUST = {**FAT, "id": "dust", "name": {"en": "For the board", "de": "Für das Brett"},
            "role": "flour", "mass_g": 30}

    def with_extras(self, *extras, name="my-quick", change=lambda ingredients: None):
        recipe = self.own("quick")
        recipe["id"] = name
        change(recipe["ingredients"])
        recipe["ingredients"] += extras
        workspace.recipe_create(self.ws, recipe)
        return name

    def test_a_plan_has_the_same_figures(self):
        plain = plan.create(self.ws, "quick")
        made = plan.create(self.ws, self.with_extras(self.FAT, self.DUST))
        self.assertEqual((made["computed"], made["findings"]),
                         (plain["computed"], plain["findings"]))
        shown = {i["id"]: i for i in self.data("plan", "get", made["id"])["ingredients"]}
        self.assertEqual(shown["fat"], {"id": "fat", "name": "Fat", "mass_g": 1500,
                                        "optional": False, "in_pieces": False})
        self.assertNotIn("in_pieces", shown["flour"])

    def test_the_comparison_with_the_pieces(self):
        def less(ingredients):
            ingredients[1]["mass_g"] = 100
        made = plan.create(self.ws, self.with_extras(self.FAT, change=less))
        finding, = made["findings"]
        self.assertEqual((finding["code"], finding["values"]["ingredients_total_g"]),
                         ("pieces_exceed_total", 610))
        self.assertIn("ingredients that count", finding["message"])
        for language, words in (("en", "extra is not counted"), ("de", "zählt hier nicht mit")):
            self.assertIn(words, self.exported("plan", made["id"], language)[0])

    def test_water_that_does_not_count_is_no_water(self):
        bath = {**self.FAT, "id": "bath", "role": "water"}
        made = plan.create(self.ws, self.with_extras(
            bath, change=lambda ingredients: ingredients[1].update(role="milk")))
        self.assertEqual(made["computed"]["water_g"],
                         {"value": None, "unknown_reason": "unavailable"})

    def test_a_recipe_of_a_version_1_bundle_does_not_have_it(self):
        self.selected(BOIL)
        recipe = self.personal()
        recipe["ingredients"][2]["in_pieces"] = False
        error = self.assertCode("invalid", workspace.recipe_create, self.ws, recipe)
        self.assertEqual([f["path"] for f in error.details], ["recipe#/ingredients/2/in_pieces"])

    def test_the_sheet_and_the_exports(self):
        name = self.with_extras(self.FAT, self.DUST)
        ident = self.bake(name)
        made = run.load(self.ws, ident).plan
        for language, fat, words, flour, water in (
                ("en", "Fat", "extra, not counted in the total", "of all flour in the total",
                 "Water in the total: 300 g"),
                ("de", "Fett", "extra, zählt nicht zur Gesamtmenge",
                 "auf das Mehl in der Gesamtmenge", "Wasser in der Gesamtmenge: 300 g")):
            sheet, _ = self.exported("plan", made["id"], language)
            self.assertIn(f"- [ ] {fat}: **1500 g**, {words}\n", sheet)
            self.assertIn(": 810 g\n", sheet)
            self.assertIn(flour, sheet)
            self.assertIn(water, sheet)
            for kind, one in (("recipe", name), ("run", ident)):
                page, record = self.exported(kind, one, language)
                self.assertIn(f"- {fat}: 1500 g, {words}\n", page)
                self.assertEqual(record["recipe"]["ingredients"][-2:], [self.FAT, self.DUST])
                self.assertNotIn("fat", record["bakers_percentages"])
        plain, _ = self.exported("plan", plan.create(self.ws, "quick")["id"])
        self.assertNotIn("in the total", plain)

    def test_only_what_does_not_count_differs(self):
        first = self.bake(self.with_extras(self.FAT))
        more = self.with_extras({**self.FAT, "mass_g": 2000}, name="my-more")
        self.assertEqual(self.variables(first, more),
                         [("ingredient", "fat", 1500, 2000)])

    def test_a_double_batch_in_the_same_fat(self):
        def twice(ingredients):
            for item in ingredients:
                item["mass_g"] *= 2
        first = self.bake(self.with_extras(self.FAT))
        self.assertEqual(self.variables(first, self.with_extras(
            self.FAT, name="my-double", change=twice)), [("batch_size", "total_g", 810, 1620)])
        self.assertEqual(self.variables(first, self.with_extras(
            {**self.FAT, "mass_g": 2000}, name="my-both", change=twice)),
            [("batch_size", "total_g", 810, 1620), ("ingredient", "fat", 1500, 2000)])

    def test_what_counts_now_and_did_not_before(self):
        first = self.bake(self.with_extras(self.FAT))
        found = self.variables(first, self.with_extras(
            {**self.FAT, "in_pieces": True}, name="my-in"))
        self.assertIn(("ingredient_in_pieces", "fat", False, True), found)
        self.assertNotIn("ingredient", [kind for kind, *_ in found])

    def variables(self, first, recipe):
        found = history.compare(self.ws, first, self.bake(recipe))["variables"]
        return [(v["kind"], v["item"], v["a"], v["b"]) for v in found]

    def test_the_status_of_a_run(self):
        made = plan.create(self.ws, self.with_extras(self.FAT))
        self.approve(made)
        ident = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        listed = self.data("run", "status", ident)["plan"]["ingredients"]
        fat, = [i for i in listed if i["name"] == "Fat"]
        self.assertIs(fat["in_pieces"], False)


class CompactPlanTest(WorkflowCase):
    def shown(self, recipe):
        made = plan.create(self.ws, recipe)
        return made, self.data("plan", "get", made["id"], "--language", "de")

    def test_it_names_the_workflow_if_there_are_several(self):
        made, shown = self.shown("slow")
        self.assertEqual(shown["workflow"],
                         {"id": "overnight", "title": "Mit Vorteig (synthetisch)"})
        self.assertEqual(made["workflows"], ["direct", "overnight"])

    def test_not_if_there_is_only_one(self):
        self.release("0.2.0", **{"bundle.json": lambda m: m.update(
            workflows=["workflows/direct.json"], baseline_recipes=["recipes/quick.json"],
            references=[])})
        made, shown = self.shown("quick")
        self.assertNotIn("workflow", shown)
        self.assertNotIn("workflows", made)


class BundleCommandsTest(WorkflowCase):
    def test_show(self):
        made = plan.create(self.ws, "slow")
        for argv in ((ID,), ("--plan", made["id"])):
            shown = self.data("bundle", "show", *argv)
            self.assertEqual(
                [(w["id"], w["title"]["de"], w["recipes"]) for w in shown["workflows"]],
                [("direct", "In einem Zug (synthetisch)", ["quick"]),
                 ("overnight", "Mit Vorteig (synthetisch)", ["slow"])])
            self.assertEqual(shown["references"], [{
                key: ReferenceTest.SCHOOL[key] for key in ("id", "title", "publisher")}])
        self.selected(BOIL)
        shown = self.data("bundle", "show", BOIL)
        self.assertEqual([(w["id"], w["recipes"]) for w in shown["workflows"]],
                         [(BOIL, ["baseline"])])
        self.assertEqual(shown["references"], [])

    def test_an_update_lists_workflows_and_references(self):
        folder = self.tmp / "f" / ID
        for name in ("workflows/direct.json", "workflows/overnight.json",
                     "references/school.json"):
            path = folder / name
            path.write_text(path.read_text("utf-8") + "\n", "utf-8")
        found = install.check_update(self.ws.root, ID)["changes"]
        self.assertEqual(found["workflow"]["changed"],
                         ["workflows/direct.json", "workflows/overnight.json"])
        self.assertEqual(found["references"]["changed"], ["references/school.json"])
        self.assertEqual(found["other"], {"added": [], "changed": [], "removed": []})

    def test_an_update_from_one_workflow_to_several(self):
        folder = self.tmp / "f" / ID
        manifest = json.loads((folder / "bundle.json").read_text("utf-8"))
        two = json.dumps(manifest)
        del manifest["workflows"], manifest["references"]
        manifest.update(schema_version=1, version="0.0.9", workflow="workflows/direct.json",
                        baseline_recipes=["recipes/quick.json"])
        (folder / "bundle.json").write_text(json.dumps(manifest))
        self.edit(ID, "recipes/quick.json", lambda r: (r.pop("workflow"), r["bundle"].update(
            version="0.0.9")))
        for name in ("workflows/overnight.json", "references/school.json"):
            (folder / name).rename(self.tmp / name.replace("/", "-"))
        install.install(self.ws.root, ID, trust_source=f"local:{folder}")
        for name in ("workflows/overnight.json", "references/school.json"):
            (self.tmp / name.replace("/", "-")).rename(folder / name)
        (folder / "bundle.json").write_text(two)
        self.edit(ID, "recipes/quick.json", lambda r: r.update(
            workflow="direct", bundle={"id": ID, "version": "0.1.0"}))
        found = install.check_update(self.ws.root, ID)["changes"]
        self.assertEqual(found["workflow"]["added"], ["workflows/overnight.json"])
        self.assertEqual(found["references"]["added"], ["references/school.json"])


class PicturesTest(RunCase):
    """The pictures of a bundle stay in it."""
    BUNDLE, ROLLS = "with-pictures", "recipes/rolls.json"

    def setUp(self):
        super().setUp()
        self.ref = self.selected(self.BUNDLE)

    def test_no_record_holds_any(self):
        stored = workspace.recipe_get(self.ws, "rolls")
        made = plan.create(self.ws, "rolls")
        for record in (stored, made, plan.view(self.ws, made["id"], 1, "en")):
            self.assertNotIn("images/", json.dumps(record))
        shipped = workspace.snapshot(self.ws, self.ref)
        self.assertIn("pictures", shipped.recipes[0])
        self.assertEqual(plan.validate(self.ws, made["id"])["findings"], made["findings"])

    def test_a_release_may_add_one_to_a_recipe_that_people_have(self):
        before = workspace.recipe_get(self.ws, "rolls")
        self.edit(self.BUNDLE, "bundle.json", lambda m: m.update(version="0.2.0"))
        self.edit(self.BUNDLE, self.ROLLS, lambda r: (
            r["bundle"].update(version="0.2.0"), r["pictures"].append(r["pictures"][0])))
        ref = self.install(self.BUNDLE)
        told = workspace.select_bundle(self.ws, self.BUNDLE, digest=ref["digest"])
        self.assertFalse(told["recipes"][0]["added"])
        self.assertEqual(workspace.recipe_get(self.ws, "rolls"), before)

    def test_a_recipe_of_their_own_has_none(self):
        own = {**workspace.recipe_get(self.ws, "rolls"), "id": "my-rolls",
               "derived_from": {"id": "rolls", "revision": 2}, "parent_revision": None}
        del own["revision"]
        shipped = workspace.snapshot(self.ws, self.ref).recipes[0]
        error = self.assertCode("invalid", workspace.recipe_create, self.ws,
                                {**own, "pictures": shipped["pictures"]})
        self.assertEqual(error.details[0]["path"], "recipe#/pictures")
        self.assertEqual(workspace.recipe_create(self.ws, own)["revision"], 1)
