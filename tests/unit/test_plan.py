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
IN_TIME = {}  # the fixture's own schedule works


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
        missing = ("error", "equipment_unavailable", ["a", "b"])
        # Its known rating counts all the same: it may yet turn up.
        for rating, more in ((200, [("error", "temperature_exceeds_rating", ["a"])]), (250, []),
                             (unknown("not_known"), [])):
            tray = {"tray": {"available": False, "max_temperature_c": rating}}
            self.assertEqual(self.findings(tray, steps), [missing, *more])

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


class TitleTest(unittest.TestCase):
    DECLARED = {"gloves": {"title": {"en": "oven gloves", "de": "Ofenhandschuhe"},
                           "heated": False},
                "tray": {"title": {"en": "baking tray", "de": "Backblech"}}}

    def findings(self, equipment, language="en"):
        steps = [step("a", equipment=["gloves", "tray"], temperature=220)]
        return plan.equipment_findings(steps, [], equipment, self.DECLARED, language)

    def test_what_is_not_heated_has_no_temperature_check(self):
        for rating in (250, unknown("not_known")):
            gloves = {"available": True, "max_temperature_c": rating}
            tray = {"available": True, "max_temperature_c": 250}
            self.assertEqual(self.findings({"gloves": gloves, "tray": tray}), [])
        result = self.findings({"tray": {"available": True, "max_temperature_c": 250}})
        self.assertEqual(found(result), [("warning", "equipment_unknown", ["a"])])
        self.assertNotIn("temperature", result[0]["message"])

    def test_a_recorded_rating_is_said_for_what_is_not_heated(self):
        gloves = {"available": True, "max_temperature_c": 100}
        tray = {"available": True, "max_temperature_c": 250}
        result = self.findings({"gloves": gloves, "tray": tray})
        self.assertEqual(found(result), [("warning", "rating_below_unheated", ["a"])])
        absent = self.findings({"gloves": {**gloves, "available": False}, "tray": tray})
        self.assertEqual([f["code"] for f in absent],
                         ["equipment_unavailable", "rating_below_unheated"])
        for text in ("100 °C", "220 °C", "oven gloves", "does not get that hot"):
            self.assertIn(text, result[0]["message"])
        for facts in ({"available": True, "max_temperature_c": 220},
                      {"available": True, "max_temperature_c": unknown("not_known")}):
            self.assertNotIn("rating_below_unheated", [
                f["code"] for f in self.findings({"gloves": facts, "tray": tray})])

    def test_findings_use_the_title_in_the_language(self):
        equipment = {"gloves": {"available": False},
                     "tray": {"available": True, "max_temperature_c": 200}}
        for language, titles in (("en", ("oven gloves", "baking tray")),
                                 ("de", ("Ofenhandschuhe", "Backblech")),
                                 ("de-AT", ("Ofenhandschuhe", "Backblech")),
                                 ("fr", ("oven gloves", "baking tray"))):
            messages = [f["message"] for f in self.findings(equipment, language)]
            for title, message in zip(titles, messages):
                self.assertIn(title, message)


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

    def test_an_optional_step_without_a_duration_excuses_nothing(self):
        steps = [step("a", 5), {**step("b"), "optional": True}, step("bake", 20)]
        self.assertEqual(found(plan.timing_findings(steps, [preparation("p", 30, "a", "bake")])),
                         [("error", "preparation_too_late", ["p"])])

    def test_minutes_are_added_exactly(self):
        steps = [step("a", 0.7), step("b", 0.1), step("c", 1)]
        self.assertEqual(plan.timing_findings(steps, [preparation("p", 0.8, "a", "c")]), [])
        entries = plan.schedule(steps, [])["entries"]
        self.assertEqual([e["earliest"] for e in entries], [0, 0.7, 0.8])

    def test_numbers_are_printed_as_they_are(self):
        tray = {"tray": {"available": True, "max_temperature_c": 220}}
        steps = [step("a", equipment=["tray"], temperature=220.0000001)]
        self.assertIn("220.0000001 °C",
                      plan.equipment_findings(steps, [], tray)[0]["message"])

    def proposed(self, finding):
        """The overrides that the hint prints, read out of the sentence."""
        text = finding["message"]
        return json.loads(text[text.index("{"):text.rindex("}") + 1])

    def test_the_latest_start_that_would_do_is_named(self):
        steps = [step("a", 10), step("b", 10.5), step("c", 10), step("bake", 1)]
        for needed, start in (
            (15, {"step": "b", "offset_minutes": 5}),   # 30.5 - 15 is 15.5
            (20.5, {"step": "b", "offset_minutes": 0}),
            (30.5, {"step": "a", "offset_minutes": 0}),
            (10.2, {"step": "b", "offset_minutes": 10}),
        ):
            with self.subTest(needed=needed):
                late = plan.timing_findings(
                    steps, [preparation("p", needed, "bake", "bake")])[0]
                self.assertEqual(self.proposed(late),
                                 {"step_overrides": {"p": {"start_at": start}}})
                self.assertEqual(late["values"]["start_at"], start)
                self.assertEqual(plan.timing_findings(
                    steps, [{**preparation("p", needed, "bake", "bake"), "start_at": start}]), [])

    def test_a_start_that_cannot_be_early_enough_is_not_proposed(self):
        steps = [step("a", 10), step("bake", 1)]
        late = plan.timing_findings(steps, [preparation("p", 99, "a", "bake")])[0]
        self.assertNotIn("start_at", late["message"])
        self.assertIn("take longer", late["message"])
        self.assertIsNone(late["values"]["start_at"])

    def test_findings_carry_their_values(self):
        steps = [step("a", 10), step("bake", 1, equipment=["tray"], temperature=220)]
        late = plan.timing_findings(steps, [preparation("p", 15, "a", "bake")])[0]
        self.assertEqual(late["values"], {
            "item": "p", "step": "bake", "minutes": 15, "available_minutes": 10,
            "start_at": None, "overrides": None})
        for facts, code, values in (
            ({"available": True, "max_temperature_c": 200}, "temperature_exceeds_rating",
             {"item": "tray", "rating": 200, "temperature": 220}),
            ({"available": True, "max_temperature_c": unknown("not_known")}, "rating_unknown",
             {"item": "tray", "temperature": 220}),
            ({"available": False}, "equipment_unavailable", {"item": "tray"}),
            ({}, "equipment_unknown", {"item": "tray", "temperature": 220}),
        ):
            with self.subTest(code=code):
                found_one = plan.equipment_findings(steps, [], {"tray": facts})[0]
                self.assertEqual((found_one["code"], found_one["values"]), (code, values))

    def test_an_unknown_rating_says_what_to_do(self):
        tray = {"tray": {"available": True, "max_temperature_c": unknown("not_known")}}
        steps = [step("a", equipment=["tray"], temperature=220)]
        self.assertEqual(
            plan.equipment_findings(steps, [], tray)[0]["message"],
            "It is not known how hot 'tray' may get. Look at the manual or the label, and "
            "record it.")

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
        self.assertEqual((starts["heat-oven"], starts["bake"]), (0, 36))

    def test_the_synthetic_bundle_plans_cleanly(self):
        self.kitchen()
        self.assertEqual(self.create()["findings"], [])

    def test_a_long_preheat_from_the_start_of_a_short_rest_is_a_conflict(self):
        def late(workflow):
            workflow["preparations"][1]["start_at"]["step"] = "prove"
        self.edit(BOIL, "workflows/main.json", late)
        self.selected()
        self.kitchen()
        made = self.create()
        self.assertEqual(found(made["findings"]),
                         [("error", "preparation_too_late", ["heat-oven"])])
        message = made["findings"][0]["message"]
        for text in ("26", "30", "start_at", '"prepare"'):
            self.assertIn(text, message)
        self.assertCode("illegal_transition", self.approve, made)
        moved = {"step_overrides": {"heat-oven": {
            "start_at": {"step": "prepare", "offset_minutes": 0}}}}
        made = self.create(moved, plan_id=made["id"])
        self.assertEqual(made["findings"], [])
        self.assertEqual(made["preparations"][1]["start_at"],
                         {"step": "prepare", "offset_minutes": 0})
        self.approve(made)

    def test_a_shortened_preparation_and_an_added_setting_are_said(self):
        self.kitchen()
        made = self.create({"step_overrides": {
            "heat-oven": {"duration_minutes": 26},
            "bake": {"settings": {"temperature_c": 220, "steam": True}}}})
        expected = [("warning", "setting_added", ["bake"]),
                    ("warning", "preparation_shortened", ["heat-oven"])]
        self.assertEqual(found(made["findings"]), expected)
        for text, finding in zip(("steam", "30"), made["findings"]):
            self.assertIn(text, finding["message"])
        self.assertEqual(found(plan.validate(self.ws, made["id"], 1)["findings"]), expected)
        self.assertEqual(found(self.approve(made)["findings"]), expected)
        longer = self.create({"step_overrides": {"heat-oven": {"duration_minutes": 31}}})
        self.assertEqual(longer["findings"], [])

    def test_an_added_temperature_is_not_called_unchecked(self):
        def bare(workflow):
            del workflow["steps"][3]["settings"]["temperature_c"]
        self.edit(BOIL, "workflows/main.json", bare)
        self.selected()
        self.kitchen()
        for settings, said, unsaid in (
            ({"temperature_c": 200}, "temperature_c", "Nothing checks"),
            ({"temperature_c": 200, "steam": True}, "Nothing checks steam", "checks it"),
            ({"steam": True}, "Nothing checks it", None),
        ):
            with self.subTest(settings=settings):
                made = self.create({"step_overrides": {"bake": {"settings": settings}}})
                message = next(f["message"] for f in made["findings"]
                               if f["code"] == "setting_added")
                self.assertIn(said, message)
                if unsaid:
                    self.assertNotIn(unsaid, message)

    def test_the_printed_overrides_can_be_pasted_back(self):
        def late(workflow):
            workflow["preparations"][1]["start_at"]["step"] = "prove"
        self.edit(BOIL, "workflows/main.json", late)
        self.selected()
        self.kitchen()
        message = self.create()["findings"][0]["message"]
        pasted = json.loads(message[message.index("{"):message.rindex("}") + 1])
        self.assertEqual(self.create(pasted)["findings"], [])

    def test_the_printed_overrides_keep_what_the_plan_changed_already(self):
        def late(workflow):
            workflow["preparations"][1]["start_at"]["step"] = "prove"
        self.edit(BOIL, "workflows/main.json", late)
        self.selected()
        self.kitchen()
        note = "für Oma {ohne Salz}"
        changed = {"note": note, "step_overrides": {
            "bake": {"settings": {"temperature_c": 210}},
            "heat-oven": {"settings": {"temperature_c": 210}}}}
        first = self.create(changed)
        message = first["findings"][0]["message"]
        pasted = json.loads(message[message.index("{"):message.rindex("}") + 1])
        self.assertEqual(pasted, {"note": note, "step_overrides": {
            "bake": {"settings": {"temperature_c": 210}},
            "heat-oven": {"settings": {"temperature_c": 210},
                          "start_at": {"step": "prepare", "offset_minutes": 6}}}})
        self.assertEqual(first["findings"][0]["values"]["overrides"], pasted)
        second = self.create(pasted, plan_id=first["id"])
        self.assertEqual((second["findings"], second["note"]), ([], note))
        self.assertEqual(second["steps"][3]["settings"]["temperature_c"], 210)
        self.assertEqual(first["overrides"], changed["step_overrides"])

    def test_every_finding_carries_values(self):
        self.tries = 0
        for mass in (100.1, 94.9):
            values = self.pieces(8, mass)[0]["values"]
            self.assertEqual((values["minutes"] if "minutes" in values else None,
                              values["pieces"], values["piece_mass_g"],
                              values["ingredients_total_g"]), (None, 8, mass, 800))
        made = self.create({"step_overrides": {
            "heat-oven": {"duration_minutes": 26},
            "bake": {"settings": {"steam": True, "temperature_c": 200}}}})
        by_code = {f["code"]: f["values"] for f in made["findings"]}
        self.assertEqual(by_code["preparation_shortened"],
                         {"item": "heat-oven", "minutes": 26, "workflow_minutes": 30})
        self.assertEqual(by_code["setting_added"], {"item": "bake", "settings": ["steam"]})
        self.assertEqual(by_code["preparation_temperature_differs"], {
            "item": "heat-oven", "temperature": 220, "step": "bake", "step_temperature": 200})

    def test_other_temperature_names_are_refused_in_overrides(self):
        error = self.assertCode("invalid", self.create, {"step_overrides": {
            "bake": {"settings": {"temperature_f": 500}}}})
        self.assertIn("temperature_c", error.message)

    def test_faults_in_overrides_are_said_in_plain_words(self):
        for overrides, words in (
            ({"bake": {"equipment": []}},
             ("step 'bake'", "equipment", "instruction, duration_minutes, settings")),
            ({"heat-oven": {"title": "x"}},
             ("preparation 'heat-oven'", "title", "start_at")),
            ({"fry": {}}, ("'fry'", "'bake'", "'heat-oven'")),
            ({"bake": {"settings": {"temperature_c": "hot"}}},
             ("step 'bake'", "settings/temperature_c", "number")),
        ):
            with self.subTest(overrides=overrides):
                error = self.assertCode("invalid", self.create, {"step_overrides": overrides})
                said = error.message + json.dumps(error.details)
                self.assertNotIn("recipe#", said)
                self.assertNotIn("step_overrides/", said)
                for word in words:
                    self.assertIn(word, error.message)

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
        workspace.recipe_create(self.ws, self.personal(parent_revision=None, step_overrides={
            "bake": {"instruction": "Bake in the pot.",
                     "settings": {"temperature_c": 200, "lid": True}}}))
        note = "  my own words  "
        made = plan.create(self.ws, "my-baseline", overrides={"note": note, "step_overrides": {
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
        self.assertEqual(made["recipe"]["id"], "my-baseline")
        self.assertEqual(self.create(recipe_revision=1)["recipe"]["id"], "baseline")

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
        ident = f"my-{self.tries}"
        self.tries += 1
        workspace.recipe_create(self.ws, self.personal(
            id=ident, parent_revision=None, pieces={"count": count, "target_mass_g": mass}))
        self.kitchen()
        return plan.create(self.ws, ident)["findings"]

    def test_piece_total_against_the_ingredient_total(self):
        self.tries = 0
        # The ingredients are 800 g.
        for count, mass, expected, words in (
            (8, 100, [], ()), (8, 95, [], ()),
            (8, 100.1, [("error", "pieces_exceed_total")], ("800.8 g", "0.8 g")),
            (8, 94.9, [("warning", "pieces_below_total")], ("759.2 g", "40.8 g")),
            (1000, 1000, [("error", "pieces_exceed_total")], ("1000000 g", "999200 g")),
        ):
            with self.subTest(mass=mass):
                findings = self.pieces(count, mass)
                self.assertEqual([(f["level"], f["code"]) for f in findings], expected)
                for word in words:
                    self.assertIn(word, findings[0]["message"])

    def test_a_shipped_recipe_is_planned_with_the_selected_snapshot(self):
        def longer(workflow):
            workflow["steps"][0]["duration_minutes"] = {"min": 12, "max": 20}
        self.edit(BOIL, "workflows/main.json", longer)
        new = self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, version="0.2.0")
        self.kitchen()
        made = self.create()
        self.assertEqual(made["bundle"]["digest"], new["digest"])
        self.assertEqual(made["recipe"]["bundle"], self.ref)
        self.assertEqual(made["steps"][0]["duration_minutes"]["min"], 12)
        self.assertEqual(made["findings"], [])

    def test_a_personal_recipe_from_another_version_is_said_each_time(self):
        workspace.recipe_create(self.ws, self.personal(parent_revision=None))
        self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, version="0.2.0")
        self.kitchen()
        made = plan.create(self.ws, "my-baseline")
        self.assertEqual(made["bundle"]["version"], "0.2.0")
        expected = [("warning", "recipe_from_other_version", ["recipe.bundle"])]
        for findings in (made["findings"], plan.validate(self.ws, made["id"], 1)["findings"],
                         self.approve(made)["findings"]):
            self.assertEqual(found(findings), expected)
            self.assertIn("0.1.0", findings[0]["message"])
            self.assertIn("0.2.0", findings[0]["message"])

    def test_a_recipe_that_does_not_fit_the_selected_snapshot_is_refused(self):
        workspace.recipe_create(self.ws, self.personal(
            parent_revision=None, step_overrides={"boil": {"instruction": "gently"}}))

        def renamed(workflow):
            workflow["steps"][2]["id"] = "simmer"
            workflow["preparations"][0]["before_step"] = "simmer"
        self.edit(BOIL, "workflows/main.json", renamed)
        self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, version="0.2.0")
        error = self.assertCode("invalid", plan.create, self.ws, "my-baseline")
        for text in ("0.1.0", "0.2.0", "boil"):
            self.assertIn(text, error.message)
        self.assertFalse((self.ws.root / "plans").exists())
        workspace.select_bundle(self.ws, BOIL, version="0.1.0")
        self.assertEqual(plan.create(self.ws, "my-baseline")["findings"][-1]["level"], "warning")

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

    def test_a_further_revision_of_a_damaged_plan(self):
        self.kitchen()
        first = self.create()
        for change in ({"recipe": {}}, {"recipe": {"id": "baseline", "bundle": {}}},
                       {"bundle": []}):
            with self.subTest(change=change):
                self.path(first).write_text(json.dumps({**first, **change}))
                self.assertCode("corrupt", self.create, plan_id=first["id"])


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
        # Once the profile finds nothing wrong, the revision may be approved.
        self.kitchen()
        self.assertEqual(self.approve(made)["findings"], [])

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

    def test_a_plan_whose_figures_were_changed_is_not_approved(self):
        self.kitchen()
        made = self.create()
        entries = made["schedule"]["entries"]
        early = [{**entries[0], "earliest": -5}, *entries[1:]]
        for change in ({"schedule": {**made["schedule"], "entries": early}}, {"schedule": {}},
                       {"computed": {**made["computed"], "total_g": 1.0}}):
            with self.subTest(change=list(change)):
                self.path(made).write_text(json.dumps({**made, **change}))
                self.assertCode("corrupt", self.approve, made)
                self.assertCode("corrupt", plan.validate, self.ws, made["id"], 1)
        missing = {k: v for k, v in made.items() if k not in ("schedule", "computed")}
        self.path(made).write_text(json.dumps(missing))
        self.assertCode("corrupt", self.approve, made)

    def test_warnings_about_overrides_cannot_be_edited_away(self):
        self.kitchen()
        made = self.create({"step_overrides": {
            "heat-oven": {"duration_minutes": 26},
            "bake": {"settings": {"steam": True}}}})
        expected = found(made["findings"])
        self.assertEqual(len(expected), 2)
        self.path(made).write_text(json.dumps({**made, "findings": []}))
        self.assertEqual(found(plan.validate(self.ws, made["id"], 1)["findings"]), expected)
        self.assertEqual(found(self.approve(made)["findings"]), expected)

    def test_without_its_bundle_a_plan_cannot_be_approved_anew(self):
        self.kitchen()
        approved, open_one = self.create(), self.create()
        self.approve(approved)
        for path in (self.ws.root / "bundles").rglob("*"):
            path.chmod(0o700)
        shutil.rmtree(self.ws.root / "bundles")
        self.assertEqual(self.approve(approved)["findings"], [])
        self.assertEqual(plan.validate(self.ws, open_one["id"], 1)["findings"], [])
        self.assertCode("not_found", self.approve, open_one)

    def test_an_approved_plan_is_validated_without_reading_its_bundle(self):
        self.kitchen()
        approved, open_one = self.create({"step_overrides": {
            "heat-oven": {"duration_minutes": 26}}}), self.create()
        self.approve(approved)
        for path in (self.ws.root / "bundles").rglob("main.json"):
            path.chmod(0o600)
            path.write_text("{")
        self.assertEqual(found(plan.validate(self.ws, approved["id"], 1)["findings"]),
                         [("warning", "preparation_shortened", ["heat-oven"])])
        self.assertCode("corrupt", plan.validate, self.ws, open_one["id"], 1)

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
    def test_create_get_validate_approve(self):
        self.kitchen()
        made = self.data("plan", "create", "--recipe", "baseline", "--revision", "1")
        self.assertEqual((made["findings"], made["approved"], made["approval"]), ([], False, None))
        again = self.data("plan", "create", "--recipe", "baseline", "--bundle", BOIL,
                          "--plan", made["id"])
        self.assertEqual(again["revision"], 2)
        self.assertEqual(self.data("plan", "get", made["id"], "--revision", "1"), made)
        self.assertEqual(self.data("plan", "get", made["id"]), again)
        full = self.data("plan", "get", made["id"], "--revision", "1", "--full")
        self.assertEqual(full, {"plan": json.loads(self.path(made).read_text()),
                                "approved": False, "approval": None})
        checked = self.data("plan", "validate", made["id"], "--revision", "1")
        self.assertEqual({**made, "profile_revision": 1}, checked)
        status, answer = self.run_cli("plan", "approve", made["id"], "--input", "-",
                                      stdin={"statement": "ok"})
        self.assertEqual((status, answer["error"]["code"]), (2, "usage"))
        approved = self.data("plan", "approve", made["id"], "--revision", "1", "--input", "-",
                             stdin={"statement": "ok"})
        view = self.data("plan", "get", made["id"], "--revision", "1")
        self.assertEqual((view["approved"], view["approval"]), (True, approved["approval"]))
        full = self.data("plan", "get", made["id"], "--revision", "1", "--full")
        self.assertEqual((full["approved"], full["approval"]), (True, approved["approval"]))

    def test_the_view_is_in_one_language(self):
        self.kitchen(bowl={"available": False})
        english = self.data("plan", "create", "--recipe", "baseline")
        self.assertEqual(english["language"], "en")
        self.assertEqual(english["steps"][0]["instruction"], "Put the parts together.")
        current = workspace.profile_get(self.ws)["revision"]
        workspace.profile_update(self.ws, {"language": "de"}, current)
        german = self.data("plan", "get", english["id"])
        self.assertEqual(german["language"], "de")
        self.assertEqual(german["steps"][0]["instruction"], "Alles zusammenfügen.")
        self.assertEqual(german["steps"][1]["instruction"], "Let it rest.")  # no German text
        self.assertEqual(self.data("plan", "get", english["id"], "--language", "en"), english)
        status, answer = self.run_cli("plan", "get", english["id"], "--language", "German")
        self.assertEqual((status, answer["error"]["code"]), (2, "invalid"))

    def test_the_language_of_the_workspace_comes_before_english(self):
        other = self.tmp / "deutsch"
        other.mkdir()
        workspace.init(other, language="de")
        ws = workspace.open(other)
        self.assertEqual(plan.language_of(ws), "de")
        self.assertEqual(plan.language_of(ws, "en"), "en")
        workspace.profile_update(ws, {"language": "fr"})
        self.assertEqual(plan.language_of(ws), "fr")
        self.assertEqual(plan.language_of(self.ws), "en")

    def test_the_view_shows_what_is_not_heated(self):
        def gloves(workflow):
            workflow["equipment"] = {"bowl": {"title": {"en": "bowl"}, "heated": False},
                                     "tray": {"title": {"en": "tray"}}}
        self.edit(BOIL, "workflows/main.json", gloves)
        self.selected()
        self.kitchen()
        shown = self.data("plan", "create", "--recipe", "baseline")["equipment"]
        self.assertIs(shown["bowl"]["heated"], False)
        self.assertNotIn("heated", shown["tray"])

    def test_the_view_holds_what_is_needed_to_agree(self):
        self.kitchen()
        view = self.data("plan", "create", "--recipe", "baseline", "--language", "de")
        self.assertEqual(view["recipe"], {"bundle": BOIL, "id": "baseline", "revision": 1})
        self.assertEqual((view["goal"], view["hypothesis"], view["changes"]),
                         ("Synthetic test data for Doughjo. It is not a recipe to make.",
                          "The tests stay green.", []))
        self.assertEqual(view["ingredients"][0],
                         {"id": "flour", "name": "Mehl", "mass_g": 500, "percent": 100.0,
                          "optional": False})
        self.assertEqual(view["pieces"], {"count": 8, "target_mass_g": 95, "total_g": 760.0})
        self.assertEqual(view["totals"]["hydration_percent"], 58.0)
        self.assertEqual(view["totals"]["total_g"], 800.0)
        self.assertEqual(view["schedule"]["total"]["earliest"], 54)
        bake = view["steps"][3]
        self.assertEqual(
            (bake["id"], bake["title"], bake["duration_minutes"], bake["settings"],
             bake["equipment"]),
            ("bake", "Bake", {"min": 18, "max": 22, "earliest": 18},
             {"temperature_c": 220, "mode": "top-bottom"}, ["oven", "tray"]))
        self.assertEqual(view["steps"][1]["readiness"], ["It has grown."])
        self.assertEqual(view["preparations"][1]["start_at"],
                         {"step": "prepare", "offset_minutes": 0})
        self.assertNotIn("evaluation_schema", view)


if __name__ == "__main__":
    unittest.main()
