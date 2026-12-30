import json
import shutil
import stat
import unittest
from unittest import mock

from doughjo import jsonio, plan, workspace
from tests.unit.test_workspace import BOIL, NO_BAKE, CliCase, files, unknown

# What the synthetic "boil-and-bake" needs, all there and rated high enough.
KITCHEN = {name: {"available": True, "max_temperature_c": 250}
           for name in ("bowl", "pot", "oven", "tray")}
# Its own schedule is too tight; this gives the preparation enough time.
IN_TIME = {"step_overrides": {"heat-oven": {"duration_minutes": 26}}}


def step(ident, earliest=None, equipment=(), temperature=None, **extra):
    duration = None if earliest is None else {"min": earliest, "max": earliest,
                                              "earliest": earliest}
    return {"id": ident, "duration_minutes": duration, "equipment": list(equipment),
            "optional_equipment": [], "optional": False,
            "settings": {} if temperature is None else {"temperature_c": temperature}, **extra}


def preparation(ident, minutes, start, before, offset=0, equipment=(), temperature=None):
    return {**step(ident, None, equipment, temperature), "duration_minutes": minutes,
            "start_at": {"step": start, "offset_minutes": offset}, "before_step": before}


def found(findings):
    return [(f["level"], f["code"], f["where"]) for f in findings]


class EquipmentFindingsTest(unittest.TestCase):
    def findings(self, equipment, steps, preparations=()):
        return found(plan.equipment_findings(steps, list(preparations), equipment))

    def test_a_temperature_above_a_rating_is_an_error(self):
        steps = [step("a", equipment=["tray"], temperature=240),
                 step("b", equipment=["tray"], temperature=230),
                 step("c", equipment=["tray"], temperature=250)]
        tray = {"tray": {"available": True, "max_temperature_c": 230}}
        self.assertEqual(self.findings(tray, steps),
                         [("error", "temperature_exceeds_rating", ["a", "c"])])
        message = plan.equipment_findings(steps, [], tray)[0]["message"]
        for text in ("tray", "230", "250"):
            self.assertIn(text, message)

    def test_a_preparation_temperature_counts_too(self):
        heat = preparation("heat", 5, "a", "a", equipment=["pan"], temperature=300)
        pan = {"pan": {"available": True, "max_temperature_c": 200}}
        self.assertEqual(self.findings(pan, [step("a")], [heat]),
                         [("error", "temperature_exceeds_rating", ["heat"])])

    def test_unavailable_equipment_is_an_error(self):
        steps = [step("a", equipment=["tray"], temperature=240), step("b", equipment=["tray"])]
        for rating in (200, unknown("not_known")):
            tray = {"tray": {"available": False, "max_temperature_c": rating}}
            self.assertEqual(self.findings(tray, steps),
                             [("error", "equipment_unavailable", ["a", "b"])])

    def test_unknown_presence_and_rating_warn_once_per_item(self):
        steps = [step("a", equipment=["bowl", "tray"]),
                 step("b", equipment=["tray"], temperature=200),
                 step("c", equipment=["tray"], temperature=220)]
        for equipment in ({}, {"tray": {"available": unknown("not_known")}}):
            self.assertEqual(self.findings(equipment, steps), [
                ("warning", "equipment_unknown", ["a"]),
                ("warning", "equipment_unknown", ["a", "b", "c"])])
        # Present, rating unknown: it matters only where there is a temperature.
        equipment = {"bowl": {"available": True}, "tray": {"available": True}}
        self.assertEqual(self.findings(equipment, steps),
                         [("warning", "rating_unknown", ["b", "c"])])
        equipment["tray"]["max_temperature_c"] = 220
        self.assertEqual(self.findings(equipment, steps), [])

    def test_optional_equipment(self):
        steps = [step("a", temperature=220, optional_equipment=["liner"])]
        self.assertEqual(self.findings({}, steps), [])
        self.assertEqual(self.findings({"liner": {"available": False,
                                                  "max_temperature_c": 100}}, steps), [])
        for facts in ({"available": True, "max_temperature_c": 200}, {"max_temperature_c": 200}):
            self.assertEqual(self.findings({"liner": facts}, steps),
                             [("error", "temperature_exceeds_rating", ["a"])])
        self.assertEqual(self.findings({"liner": {"available": True}}, steps),
                         [("warning", "rating_unknown", ["a"])])
        # A way out that a beginner cannot be expected to know is said.
        hot = {"liner": {"available": True, "max_temperature_c": 200}}
        self.assertIn("optional", plan.equipment_findings(steps, [], hot)[0]["message"])
        needed = [step("a", equipment=["liner"], temperature=220)]
        self.assertNotIn("optional", plan.equipment_findings(needed, [], hot)[0]["message"])


class ScheduleTest(unittest.TestCase):
    def test_offsets_add_up_and_optional_steps_may_be_left_out_at_the_earliest(self):
        steps = [step("a", 5), {**step("b"), "duration_minutes":
                                {"min": 10, "max": 20, "earliest": 8}},
                 {**step("c", 3), "optional": True}, step("d", 1)]
        result = plan.schedule(steps, [preparation("p", 4, "b", "d", offset=2)])
        offsets = {e["id"]: (e["earliest"], e["usual_min"], e["usual_max"], e["lower_bound"])
                   for e in result["entries"]}
        self.assertEqual(offsets, {"a": (0, 0, 0, False), "b": (5, 5, 5, False),
                                   "c": (13, 15, 25, False), "d": (13, 18, 28, False),
                                   "p": (7, 7, 7, False)})
        self.assertEqual(result["total"], {"earliest": 14, "usual_min": 19, "usual_max": 29,
                                           "lower_bound": False})
        self.assertEqual(result["steps_without_duration"], [])

    def test_a_step_without_duration_makes_later_offsets_lower_bounds(self):
        steps = [step("a", 5), step("b"), step("c", 1)]
        result = plan.schedule(steps, [preparation("p", 1, "c", "c")])
        self.assertEqual({e["id"]: e["lower_bound"] for e in result["entries"]},
                         {"a": False, "b": False, "c": True, "p": True})
        self.assertEqual(result["steps_without_duration"], ["b"])
        self.assertTrue(result["total"]["lower_bound"])

    def test_a_preparation_that_cannot_finish(self):
        steps = [step("prove", 25), step("bake", 20)]
        late = plan.timing_findings(steps, [preparation("heat", 30, "prove", "bake")])
        self.assertEqual(found(late), [("error", "preparation_too_late", ["heat"])])
        self.assertIn("25", late[0]["message"])
        self.assertIn("30", late[0]["message"])
        self.assertEqual(plan.timing_findings(
            steps, [preparation("heat", 25, "prove", "bake")]), [])
        self.assertEqual(found(plan.timing_findings(
            steps, [preparation("heat", 25, "prove", "bake", offset=1)])),
            [("error", "preparation_too_late", ["heat"])])

    def test_an_unknown_duration_in_between_is_said_and_no_error(self):
        steps = [step("a", 5), step("b"), step("c", 1)]
        result = plan.timing_findings(steps, [preparation("p", 30, "a", "c")])
        self.assertEqual(found(result), [("warning", "preparation_timing_unknown", ["p"])])
        self.assertEqual(plan.timing_findings(steps, [preparation("p", 5, "a", "c")]), [])

    def test_a_preparation_at_another_temperature_than_the_step_it_serves(self):
        steps = [step("shape", 30, ["knife"]), step("load", 1, ["box"], 200)]
        heat = preparation("heat", 5, "shape", "load", equipment=["box"], temperature=220)
        result = plan.timing_findings(steps, [heat])
        self.assertEqual(found(result),
                         [("warning", "preparation_temperature_differs", ["heat", "load"])])
        self.assertIn("220", result[0]["message"])
        self.assertIn("200", result[0]["message"])
        heat["settings"]["temperature_c"] = 200
        self.assertEqual(plan.timing_findings(steps, [heat]), [])


class PlanCase(CliCase):
    def setUp(self):
        super().setUp()
        self.ref = self.selected()

    def kitchen(self, **changes):
        current = workspace.profile_get(self.ws)["revision"]
        patch = {**KITCHEN, **changes}
        workspace.profile_update(self.ws, {"equipment": patch}, current)

    def create(self, overrides=None, **kwargs):
        return plan.create(self.ws, "baseline", overrides=overrides, **kwargs)

    def approve(self, made, statement="yes, bake it"):
        return plan.approve(self.ws, made["id"], made["revision"], statement)

    def path(self, made, suffix=".json"):
        return self.ws.root / "plans" / made["id"] / f"{made['revision']}{suffix}"


class CreateTest(PlanCase):
    def test_the_plan_is_self_contained(self):
        self.kitchen()
        made = self.create()
        self.assertEqual(json.loads(self.path(made).read_text()), made)
        self.assertEqual(stat.S_IMODE(self.path(made).stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path(made).parent.stat().st_mode), 0o700)
        self.assertEqual(made["revision"], 1)
        self.assertEqual(made["recipe"], workspace.recipe_get(self.ws, "baseline"))
        self.assertEqual(made["bundle"]["digest"], self.ref["digest"])
        self.assertEqual([s["id"] for s in made["steps"]],
                         ["prepare", "prove", "boil", "bake", "cool"])
        self.assertEqual([p["id"] for p in made["preparations"]], ["heat-water", "heat-oven"])
        self.assertEqual(made["steps"][0]["instruction"],
                         {"en": "Put the parts together.", "de": "Alles zusammenfügen."})
        self.assertEqual(made["steps"][1]["duration_minutes"],
                         {"min": 30, "max": 60, "earliest": 25})
        self.assertEqual(made["steps"][0]["duration_minutes"],
                         {"min": 10, "max": 15, "earliest": 10})
        self.assertIsNone(made["steps"][4]["duration_minutes"])
        self.assertEqual([p["id"] for p in made["phases"]],
                         ["preparing", "proving", "boiling", "baking", "cooling"])
        self.assertIn("boil", made["operations"])
        self.assertIn("water_temperature", made["measurements"])
        self.assertIn("chew", made["evaluation_schema"]["required"])
        self.assertEqual(made["profile"]["revision"], 1)
        self.assertEqual(made["profile"]["equipment"]["pot"],
                         {"available": True, "max_temperature_c": 250})
        self.assertEqual(sorted(made["profile"]["equipment"]), ["bowl", "oven", "pot", "tray"])
        computed = made["computed"]
        self.assertEqual(
            (computed["total_g"], computed["flour_g"], computed["water_g"],
             computed["hydration_percent"], computed["bakers_percentages"]["salt"],
             computed["pieces"]),
            (800.0, 500.0, 290.0, 58.0, 2.0,
             {"count": 8, "target_mass_g": 95, "total_g": 760.0}))
        starts = {e["id"]: e["earliest"] for e in made["schedule"]["entries"]}
        self.assertEqual((starts["heat-oven"], starts["bake"]), (10, 36))

    def test_the_synthetic_schedule_is_too_tight_until_overridden(self):
        self.kitchen()
        self.assertEqual(found(self.create()["findings"]),
                         [("error", "preparation_too_late", ["heat-oven"])])
        self.assertEqual(self.create(IN_TIME)["findings"], [])

    def test_a_bundle_without_heat_plans_cleanly(self):
        self.selected(NO_BAKE)
        workspace.profile_update(self.ws, {"equipment": {"fridge": {"available": True}}})
        made = plan.create(self.ws, "baseline")
        self.assertEqual(made["findings"], [])
        self.assertEqual(made["computed"],
                         {"formula": "none", "total_g": 440.0, "pieces": None})
        self.assertEqual(made["schedule"]["total"],
                         {"earliest": 95, "usual_min": 125, "usual_max": 250,
                          "lower_bound": True})
        self.assertEqual(made["schedule"]["steps_without_duration"], ["serve"])

    def test_an_empty_profile_gives_warnings_not_invented_facts(self):
        made = self.create(IN_TIME)
        self.assertEqual(made["profile"]["revision"], 0)
        self.assertEqual(made["profile"]["equipment"]["oven"],
                         {"available": unknown("not_asked"),
                          "max_temperature_c": unknown("not_asked")})
        self.assertEqual([(f["level"], f["code"]) for f in made["findings"]],
                         [("warning", "equipment_unknown")] * 4)

    def test_overrides_merge_key_by_key_and_are_recorded_apart(self):
        draft = workspace.recipe_get(self.ws, "baseline")
        del draft["revision"]
        draft.update(parent_revision=1, step_overrides={
            "bake": {"instruction": "Bake in the pot.",
                     "settings": {"temperature_c": 200, "lid": True}}})
        workspace.recipe_create(self.ws, draft)
        note = "  my own words  "
        made = self.create({"note": note, "step_overrides": {
            "bake": {"settings": {"temperature_c": 210}},
            "prove": {"duration_minutes": {"min": 40, "max": 50}},
            "heat-oven": {"duration_minutes": 26, "settings": {"temperature_c": 210}}}})
        steps = {s["id"]: s for s in made["steps"] + made["preparations"]}
        self.assertEqual(steps["bake"]["settings"],
                         {"temperature_c": 210, "mode": "top-bottom", "lid": True})
        self.assertEqual(steps["bake"]["instruction"], "Bake in the pot.")
        self.assertEqual(steps["prove"]["duration_minutes"],
                         {"min": 40, "max": 50, "earliest": 40})
        self.assertEqual(steps["heat-oven"]["duration_minutes"], 26)
        self.assertEqual(made["note"], note)
        self.assertEqual(made["overrides"]["bake"], {"settings": {"temperature_c": 210}})
        self.assertEqual(made["recipe"]["step_overrides"]["bake"]["settings"]["temperature_c"],
                         200)
        self.assertEqual(made["recipe"]["revision"], 2)
        self.assertEqual(self.create(recipe_revision=1)["recipe"]["revision"], 1)

    def test_overrides_are_checked(self):
        for overrides in ({"step_overrides": {"nope": {}}}, {"step_overrides": []},
                          {"step_overrides": {"bake": {"equipment": []}}},
                          {"step_overrides": {"bake": {"settings": {"temperature_c": "hot"}}}},
                          {"note": 5}, {"bake": {}}, []):
            with self.subTest(overrides=overrides):
                self.assertCode("invalid", self.create, overrides)
        error = self.assertCode("invalid", self.create, {"step_overrides": {"nope": {}}})
        self.assertIn("the overrides have", error.message)
        self.assertFalse((self.ws.root / "plans").exists())
        self.assertCode("not_found", plan.create, self.ws, "nope")
        self.assertCode("not_found", self.create, recipe_revision=9)

    def pieces(self, count, mass):
        draft = workspace.recipe_get(self.ws, "baseline")
        del draft["revision"]
        draft.update(parent_revision=1, pieces={"count": count, "target_mass_g": mass})
        workspace.recipe_create(self.ws, draft)
        self.kitchen()
        return [(f["level"], f["code"]) for f in self.create(IN_TIME)["findings"]]

    def test_piece_total_against_the_ingredient_total(self):
        # The ingredients are 800 g.
        for count, mass, expected in (
            (8, 100, []), (8, 100.1, [("error", "pieces_exceed_total")]),
            (8, 95, []), (8, 94.9, [("warning", "pieces_below_total")]),
        ):
            with self.subTest(mass=mass):
                self.assertEqual(self.pieces(count, mass), expected)

    def test_another_recipe_snapshot_than_the_selected_one_is_said(self):
        self.new_version(BOIL, "0.2.0", lambda r: r.update(revision=2, parent_revision=1))
        workspace.select_bundle(self.ws, BOIL)
        self.kitchen()
        self.assertEqual(found(self.create(IN_TIME)["findings"]), [])
        made = self.create(IN_TIME, recipe_revision=1)
        self.assertEqual(made["bundle"]["version"], "0.1.0")
        self.assertEqual(found(made["findings"]),
                         [("warning", "recipe_bundle_not_selected", ["recipe.bundle"])])

    def test_a_further_revision_of_a_plan(self):
        self.kitchen()
        first = self.create(IN_TIME)
        second = self.create(IN_TIME, plan_id=first["id"])
        self.assertEqual((second["id"], second["revision"]), (first["id"], 2))
        self.assertNotEqual(self.create()["id"], first["id"])
        self.assertCode("not_found", self.create, plan_id="plan-nope")
        self.assertCode("invalid", self.create, plan_id="../x")
        self.selected(NO_BAKE)
        self.assertCode("invalid", plan.create, self.ws, "baseline", plan_id=first["id"])


class ApproveTest(PlanCase):
    def test_approval_stores_the_digest_the_words_and_the_time(self):
        self.kitchen()
        made = self.create(IN_TIME)
        self.assertCode("not_approved", plan.load_approved, self.ws, made["id"], 1)
        words = "  Ja, so machen wir das!\n"
        result = self.approve(made, words)
        record = result["approval"]
        self.assertEqual(record["statement"], words)
        self.assertEqual(record["plan_digest"], jsonio.digest(made))
        self.assertTrue(record["approved_at"].endswith("+00:00"), record)
        self.assertEqual(json.loads(self.path(made, ".approval.json").read_text()), record)
        self.assertEqual(plan.load_approved(self.ws, made["id"], 1), made)
        self.assertEqual(self.approve(made, words)["approval"], record)
        self.assertCode("conflict", self.approve, made, "something else")

    def test_times_use_the_workspace_zone(self):
        other = self.make_workspace("tz", timezone="Asia/Kolkata")
        self.selected(ws=other)
        self.assertTrue(plan.create(other, "baseline")["created_at"].endswith("+05:30"))

    def test_a_statement_is_required(self):
        self.kitchen()
        made = self.create(IN_TIME)
        for statement in (None, "", "   \n", 1, ["yes"]):
            with self.subTest(statement=statement):
                self.assertCode("invalid", self.approve, made, statement)
        self.assertFalse(self.path(made, ".approval.json").exists())

    def test_an_error_finding_blocks_approval(self):
        self.kitchen(tray={"available": True, "max_temperature_c": 210})
        made = self.create(IN_TIME)
        error = self.assertCode("illegal_transition", self.approve, made)
        self.assertEqual(found(error.details),
                         [("error", "temperature_exceeds_rating", ["bake"])])
        self.assertFalse(self.path(made, ".approval.json").exists())
        # A better tray does not mend the revision that was made without it.
        self.kitchen()
        self.assertCode("illegal_transition", self.approve, made)
        self.approve(self.create(IN_TIME, plan_id=made["id"]))

    def test_equipment_that_changed_since_blocks_approval(self):
        self.kitchen()
        made = self.create(IN_TIME)
        self.kitchen(oven={"available": True, "max_temperature_c": 200})
        error = self.assertCode("illegal_transition", self.approve, made)
        self.assertEqual(found(error.details), [
            ("error", "temperature_exceeds_rating", ["bake", "heat-oven"])])
        self.assertIn("200", error.message)

    def test_new_warnings_are_returned_with_the_approval(self):
        self.kitchen()
        made = self.create(IN_TIME)
        self.kitchen(pot={"available": unknown("not_known")})
        self.assertEqual(found(self.approve(made)["findings"]),
                         [("warning", "equipment_unknown", ["boil", "heat-water"])])

    def test_an_edit_is_a_new_unapproved_revision(self):
        self.kitchen()
        first = self.create(IN_TIME)
        self.approve(first)
        second = self.create({"note": "more time", **IN_TIME}, plan_id=first["id"])
        self.assertCode("not_approved", plan.load_approved, self.ws, first["id"], 2)
        self.assertEqual(plan.load_approved(self.ws, first["id"], 1), first)
        self.approve(second)
        self.assertEqual(plan.load_approved(self.ws, first["id"], 2), second)

    def test_a_plan_edited_by_hand_is_corrupt(self):
        self.kitchen()
        made = self.create(IN_TIME)
        self.approve(made)
        path = self.path(made)
        for body in (json.dumps({**made, "note": "x"}), "{", "[]"):
            with self.subTest(body=body[:5]):
                path.write_text(body)
                self.assertCode("corrupt", plan.load_approved, self.ws, made["id"], 1)
        path.write_text(json.dumps(made, indent=4))  # the same plan, laid out differently
        self.assertEqual(plan.load_approved(self.ws, made["id"], 1), made)
        self.path(made, ".approval.json").write_text("{}")
        self.assertCode("corrupt", plan.load_approved, self.ws, made["id"], 1)

    def test_an_approved_plan_outlives_its_bundle(self):
        self.kitchen()
        made = self.create(IN_TIME)
        self.approve(made)
        for path in (self.ws.root / "bundles").rglob("*"):
            path.chmod(0o700)
        shutil.rmtree(self.ws.root / "bundles")
        shutil.rmtree(self.ws.root / "recipes")
        self.assertEqual(plan.load_approved(self.ws, made["id"], 1), made)

    def test_what_is_not_there(self):
        for call in (plan.load_approved, plan.validate):
            self.assertCode("not_found", call, self.ws, "plan-nope", 1)
            self.assertCode("invalid", call, self.ws, "../x", 1)
        self.kitchen()
        made = self.create(IN_TIME)
        for revision in (2, 0, True, "1"):
            self.assertCode("not_found", plan.approve, self.ws, made["id"], revision, "yes")

    def test_a_damaged_plan_without_approval_is_corrupt(self):
        self.kitchen()
        made = self.create(IN_TIME)
        self.path(made).write_text(json.dumps({**made, "steps": [{}]}))
        self.assertCode("corrupt", self.approve, made)
        self.assertCode("corrupt", plan.validate, self.ws, made["id"], 1)

    def test_validate_uses_the_profile_of_now(self):
        self.kitchen()
        made = self.create(IN_TIME)
        self.assertEqual(plan.validate(self.ws, made["id"], 1),
                         {"id": made["id"], "revision": 1, "approved": False,
                          "profile_revision": 1, "findings": []})
        self.kitchen(bowl={"available": False})
        result = plan.validate(self.ws, made["id"], 1)
        self.assertEqual(found(result["findings"]),
                         [("error", "equipment_unavailable", ["prepare"])])

    def test_changes_take_the_workspace_lock(self):
        self.kitchen()
        made = self.create(IN_TIME)
        before = files(self.ws.root)
        with mock.patch("doughjo.workspace.LOCK_TIMEOUT", 0.1), self.ws.lock():
            self.assertCode("conflict", self.create, IN_TIME)
            self.assertCode("conflict", self.approve, made)
        self.assertEqual(files(self.ws.root), before)


class PlanCliTest(PlanCase):
    def test_create_show_validate_approve(self):
        self.kitchen()
        made = self.data("plan", "create", "--recipe", "baseline", "--revision", "1",
                         "--input", "-", stdin=IN_TIME)
        self.assertEqual(made["findings"], [])
        again = self.data("plan", "create", "--recipe", "baseline", "--bundle", BOIL,
                          "--plan", made["id"])
        self.assertEqual(again["revision"], 2)
        self.assertEqual(self.data("plan", "show", made["id"], "--revision", "1"),
                         {"plan": made, "approval": None})
        self.assertEqual(self.data("plan", "show", made["id"])["plan"], again)
        self.assertFalse(self.data("plan", "validate", made["id"], "--revision", "1")["approved"])
        status, answer = self.run_cli("plan", "approve", made["id"], "--input", "-",
                                      stdin={"statement": "ok"})
        self.assertEqual((status, answer["error"]["code"]), (2, "usage"))
        status, answer = self.run_cli("plan", "approve", made["id"], "--revision", "2",
                                      "--input", "-", stdin={"statement": "ok"})
        self.assertEqual((status, answer["error"]["code"]), (5, "illegal_transition"))
        approved = self.data("plan", "approve", made["id"], "--revision", "1", "--input", "-",
                             stdin={"statement": "ok"})
        self.assertEqual(approved["approval"]["statement"], "ok")
        self.assertEqual(self.data("plan", "show", made["id"], "--revision", "1")["approval"],
                         approved["approval"])


if __name__ == "__main__":
    unittest.main()
