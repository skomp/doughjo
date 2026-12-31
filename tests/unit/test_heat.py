"""What the person says a thing is set to now holds for that thing, wherever it is used."""

import json
import unittest

from doughjo import export, history, plan, review, run, workspace
from tests.unit.test_deviation import HOT, NOW, DeviationCase
from tests.unit.test_run import STEPS
from tests.unit.test_workspace import BOIL, unknown

GIVEN = {"target": "crisp", "evaluation": {"chew": 3}, "cooling_minutes": 40}


class HeatCase(DeviationCase):
    """The oven and the tray, which can stand 230 °C, are used in "bake" and then in "cool"."""

    def setUp(self):
        super().setUp()
        self.changed(lambda workflow: None)
        self.kitchen(tray={"available": True, "max_temperature_c": 230})

    def changed(self, more, version="0.2.0"):
        def change(workflow):
            workflow["steps"][4].update(equipment=["oven", "tray"],
                                        settings={"temperature_c": 220})
            more(workflow)
        self.edit(BOIL, "workflows/main.json", change)
        self.new_version(BOIL, version)
        workspace.select_bundle(self.ws, BOIL, version)

    def heat(self, degrees, equipment="oven", clock=None, **more):
        return self.tell("deviation_reported", clock=clock, data={
            "statement": f"set to {degrees}",
            "heat": {"equipment": equipment, "temperature_c": degrees}}, **more)

    def over(self, *steps):
        for step_id in steps:
            self.done(step_id)

    def excess(self, answer=None):
        """``{equipment: temperature}`` of what is said to be too hot."""
        return {w["values"]["item"]: w["values"]["temperature"]
                for w in (answer or self.see())["warnings"]
                if w["code"] == "temperature_exceeds_rating"}

    def degrees(self):
        """What each step and preparation is set to."""
        found = run.load(self.ws, self.id)
        steps, preparations = plan.with_changes(found.plan, found.state["changes"])
        return {item["id"]: item["settings"].get("temperature_c")
                for item in (*steps, *preparations)}

    def now_set(self):
        return {h["equipment"]: h["temperature_c"] for h in self.see()["heat_now"]}


class ReportedHeatTest(HeatCase):
    def test_said_during_a_step_that_does_not_use_it(self):
        self.begin()
        self.assertEqual(self.see()["heat_now"], [])
        told = self.heat(240, clock="10:05", **NOW)
        self.assertEqual(self.excess(told), {"tray": 240})
        self.assertEqual(self.excess(), {"tray": 240})
        self.assertEqual(self.see()["heat_now"], [{
            "equipment": "oven", "title": "oven", "temperature_c": 240,
            "since": self.time("10:05"), "precision": "exact"}])
        self.over(*STEPS[:3])
        step = self.see()["current_step"]
        self.assertEqual(step["settings"]["temperature_c"], 240)
        self.assertEqual(step["changed"], [{"field": HOT, "from": 220, "to": 240,
                                            "by": "reported"}])
        self.assertEqual(self.excess(), {"tray": 240})

    def test_it_goes_on_in_the_next_step(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240)
        self.over("bake")
        self.assertEqual(self.see()["current_step"]["settings"]["temperature_c"], 240)
        self.assertEqual(self.excess(), {"tray": 240})
        self.over("cool")
        self.assertEqual((self.excess(), self.now_set()), ({}, {"oven": 240}))

    def test_a_preparation_under_way(self):
        self.begin()
        self.oven("started", "10:05", **NOW)
        self.heat(220, clock="10:06")
        self.assertEqual(self.ready("10:10"), 25.0)
        self.heat(240)
        self.assertEqual(self.degrees(), {"prepare": None, "prove": None, "boil": 100, "bake": 240,
                                          "cool": 240, "heat-water": 100, "heat-oven": 240})
        self.assertIsNone(self.ready())
        self.assertEqual(self.excess(), {"tray": 240})

    def test_a_preparation_that_starts_at_another_temperature(self):
        for degrees, minutes in ((240, None), (220, 25.0)):
            self.begin()
            self.heat(degrees, clock="10:05")
            self.oven("started", "10:05", **NOW)
            self.assertEqual(self.ready("10:10"), minutes)
            self.oven("started", "10:10", minutes_ago=2, late=True)
            self.assertEqual(self.ready("10:10"), minutes and 28.0)
            self.tell("abandoned")

    def ready(self, clock=None):
        return next(p for p in self.see(clock)["preparations_outstanding"]
                    if p["id"] == "heat-oven")["ready_in_minutes"]

    def test_turned_back_down(self):
        self.begin()
        self.heat(240)
        self.over(*STEPS[:3])
        self.heat(220)
        self.assertEqual((self.excess(), self.now_set()), ({}, {"oven": 220}))
        self.assertNotIn("changed", self.see()["current_step"])
        self.over("bake")
        self.assertEqual(self.see()["current_step"]["settings"]["temperature_c"], 220)

    def test_a_finished_preparation_whose_heat_is_in_use(self):
        self.changed(lambda w: w["preparations"][1].update(equipment=["oven", "stone"]), "0.3.0")
        self.kitchen(stone={"available": True, "max_temperature_c": 235})
        self.begin()
        self.oven("done")
        self.heat(240)
        self.assertEqual(self.excess(), {"stone": 240})
        self.assertEqual(self.degrees()["heat-oven"], 220)  # that is what it was done at
        self.over(*STEPS)
        self.assertEqual(self.excess(), {})

    def test_two_things_that_are_heated(self):
        self.begin()
        self.heat(90, "pot")
        self.heat(225)
        self.assertEqual(self.degrees(), {"prepare": None, "prove": None, "boil": 90, "bake": 225,
                                          "cool": 225, "heat-water": 90, "heat-oven": 225})
        self.assertEqual(self.now_set(), {"pot": 90, "oven": 225})
        # Two things of one step: what is hotter counts, so that nothing is hidden.
        self.heat(240)
        self.heat(200, "tray")
        self.assertEqual((self.degrees()["bake"], self.excess()), (240, {"tray": 240}))

    def test_a_thing_that_is_not_heated(self):
        self.changed(lambda w: (
            w.update(equipment={"tray": {"title": {"en": "Tray"}, "heated": False}}),
            w["steps"][3].update(equipment=["oven", "tray"])), "0.3.0")
        self.begin()
        self.assertEqual(self.excess(self.heat(240)), {})
        self.assertRefused("invalid", "deviation_reported", data={
            "statement": "x", "heat": {"equipment": "tray", "temperature_c": 240}},
            words=("'tray'", "oven, pot"))

    def test_what_is_refused(self):
        self.begin()
        for heat, word in (({"equipment": "kiln", "temperature_c": 1}, "oven, pot, tray"),
                           ({"equipment": "bowl", "temperature_c": 1}, "oven, pot, tray"),
                           ({"equipment": ["oven"], "temperature_c": 1}, "oven, pot, tray"),
                           ({"equipment": "oven"}, "temperature_c"), (240, "temperature_c"),
                           ({"equipment": "oven", "temperature_c": "hot"}, "number"),
                           ({"equipment": "oven", "temperature_c": 1, "x": 1}, "temperature_c")):
            with self.subTest(heat=heat):
                self.assertRefused("invalid", "deviation_reported",
                                   data={"statement": "x", "heat": heat}, words=(word,))

    def test_an_unknown_rating(self):
        self.kitchen(tray={"available": True, "max_temperature_c": unknown("not_known")})
        self.begin()
        self.assertEqual(self.codes(self.heat(220)), [])
        self.assertEqual(self.codes(self.heat(200)), [])
        self.assertEqual(self.codes(self.heat(240)), ["rating_unknown"])
        self.assertEqual(self.codes(self.see()), ["rating_unknown"])

    def test_told_late(self):
        self.begin()
        self.heat(220, clock="10:20", **NOW)
        self.heat(240, clock="10:25", minutes_ago=15, late=True)  # before it was at 220
        self.assertEqual(self.now_set(), {"oven": 220})
        self.heat(240, clock="10:30", minutes_ago=5, late=True)
        self.assertEqual(self.now_set(), {"oven": 240})

    def test_a_clock_that_was_set_back(self):
        self.begin()
        self.heat(240, clock="10:20", **NOW)
        self.tell("observation", clock="09:00", data={"kind": "look"})
        heat, = self.see()["heat_now"]
        self.assertEqual((heat["temperature_c"], heat["since"], heat["precision"]),
                         (240, None, "unknown"))


class ApprovedAfterHeatTest(HeatCase):
    def test_of_the_current_step_replaces_it(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240)
        self.agree(("bake", HOT, 225))
        self.assertEqual((self.degrees()["bake"], self.degrees()["cool"], self.now_set()),
                         (225, 220, {}))
        self.assertEqual(self.excess(), {})

    def test_of_a_later_step_does_so_once_that_step_begins(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240)
        self.agree(("cool", HOT, 200))
        self.assertEqual((self.degrees()["bake"], self.degrees()["cool"]), (240, 200))
        self.assertEqual((self.excess(), self.now_set()), ({"tray": 240}, {"oven": 240}))
        self.over("bake")
        self.assertEqual((self.excess(), self.now_set()), ({}, {}))
        # Turned up again after that.
        self.heat(235)
        self.assertEqual((self.degrees()["cool"], self.excess()), (235, {"tray": 235}))

    def test_of_the_preparation_replaces_it_everywhere(self):
        self.begin()
        self.heat(240)
        self.agree(("heat-oven", HOT, 225))
        self.assertEqual((self.degrees()["heat-oven"], self.degrees()["bake"], self.now_set()),
                         (225, 220, {}))

    def test_of_a_step_that_was_passed_over_does_so_too(self):
        self.begin()
        self.heat(240)
        self.agree(("bake", HOT, 225))
        self.assertEqual(self.now_set(), {"oven": 240})
        self.tell("reconciled", "cool", data={"reason": "it is done"})
        self.assertEqual((self.now_set(), self.degrees()["cool"]), ({}, 220))

    def test_of_something_else_does_not(self):
        self.begin()
        self.heat(240)
        self.agree(("boil", HOT, 95))
        self.agree(("bake", "duration_minutes", {"min": 20, "max": 25}))
        self.assertEqual((self.now_set(), self.excess()), ({"oven": 240}, {"tray": 240}))


class HeatAndStepsTest(HeatCase):
    def test_a_reopened_step(self):
        self.begin()
        self.over(*STEPS[:4])
        self.heat(240)
        self.assertEqual(self.degrees()["bake"], 220)
        self.tell("step_reopened", "bake", data={"reason": "too early"})
        self.assertEqual((self.degrees()["bake"], self.degrees()["cool"]), (240, 240))
        self.assertEqual((self.now_set(), self.excess()), ({"oven": 240}, {"tray": 240}))

    def test_steps_opened_again_have_what_is_set_now(self):
        self.begin()
        self.heat(240)
        self.tell("reconciled", "cool", data={"reason": "it is done"})
        self.heat(220)
        self.assertEqual(self.degrees()["bake"], 240)
        self.tell("step_reopened", "prepare", data={"reason": "it is not"})
        self.assertEqual((self.degrees()["bake"], self.excess()), (220, {}))

    def test_it_takes_the_place_of_what_was_said_of_a_later_step(self):
        self.begin()
        self.assertEqual(self.excess(self.report(("bake", HOT, 240))), {"tray": 240})
        self.heat(220)
        self.assertEqual(self.excess(), {})

    def test_a_reconciled_past_the_hot_steps(self):
        self.changed(lambda w: w["steps"][4].update(equipment=[], settings={}), "0.3.0")
        self.begin()
        self.heat(240)
        self.tell("reconciled", "cool", data={"reason": "it is done"})
        self.assertEqual((self.excess(), self.degrees()["bake"]), ({}, 240))
        self.assertEqual(self.now_set(), {"oven": 240})  # nobody said that it was turned off

    def test_a_report_about_one_step_names_the_others(self):
        self.begin()
        self.over(*STEPS[:3])
        told = self.report(("bake", HOT, 225))
        said, = [w for w in told["warnings"] if w["code"] == "reported_for_one_step"]
        self.assertEqual(said["values"], {
            "step": "bake", "temperature": 225, "equipment": ["oven", "tray"],
            "others": [{"id": "cool", "temperature": 220}, {"id": "heat-oven",
                                                            "temperature": 220}]})
        self.assertIn("heat", said["message"])
        self.report(("cool", HOT, 225))
        self.oven("done")
        self.assertNotIn("reported_for_one_step",
                         self.codes(self.report(("bake", HOT, 220))))

    def test_nor_is_it_silent_for_a_step_that_heats_nothing(self):
        self.begin()
        said = [w for w in self.report(("prepare", HOT, 240))["warnings"]
                if w["code"] == "reported_for_one_step"]
        self.assertEqual([o["id"] for o in said[0]["values"]["others"]],
                         ["boil", "bake", "cool", "heat-water", "heat-oven"])

    def test_a_report_about_a_later_step_hides_no_heat(self):
        self.begin()
        self.heat(240)
        self.report(("bake", HOT, 225), ("cool", HOT, 225))
        self.assertEqual(self.excess(), {"tray": 240})

    def test_both_in_one_report(self):
        self.begin()
        self.over(*STEPS[:3])
        told = self.tell("deviation_reported", data={
            "statement": "x", "changes": self.changes([("bake", HOT, 225), ("cool", HOT, 210)]),
            "heat": {"equipment": "oven", "temperature_c": 240}})
        self.assertNotIn("reported_for_one_step", self.codes(told))
        self.assertEqual((self.degrees()["bake"], self.degrees()["cool"]), (225, 240))
        self.assertEqual(self.excess(), {"tray": 240})

    def test_the_review_the_comparison_and_the_export(self):
        self.begin()
        self.over(*STEPS)
        self.tell("finished")
        first = self.id
        self.begin("12:00")
        self.heat(220)  # which is what the plan says
        self.over(*STEPS)
        self.assertEqual(self.now_set(), {"oven": 220})
        self.tell("finished")
        self.assertEqual(self.now_set(), {})  # nobody says anything of it any more
        self.assertEqual(history.compare(self.ws, first, self.id)["variables"], [])
        self.begin("13:00")
        self.over(*STEPS[:3])
        told = self.heat(225)
        self.over("bake", "cool")
        self.tell("finished")
        saved = review.save(self.ws, self.id, GIVEN)
        self.assertEqual(saved["comparison"]["deviations"], [{
            "event_id": told["recorded"][0]["id"], "status": "reported", "changes": [],
            "heat": {"equipment": "oven", "temperature_c": 225}}])
        found = history.compare(self.ws, first, self.id)["variables"]
        self.assertEqual([(v["kind"], v["item"], v["a"], v["b"], v["where"]) for v in found],
                         [("setting", "temperature_c", 220, 225, ["bake", "cool", "heat-oven"])])
        export.export(self.ws, "run", [self.id], self.tmp / "out")
        record = json.loads((self.tmp / "out" / f"run-{self.id}.json").read_text())
        self.assertIn({"heat": {"equipment": "oven", "temperature_c": 225}},
                      [event["data"] for event in record["events"]])


class ProposalTest(HeatCase):
    def test_a_proposal_that_would_be_too_hot_is_no_excess(self):
        self.begin()
        proposed = self.propose(("bake", HOT, 240))
        self.assertEqual(self.excess(proposed), {})
        said, = [w for w in proposed["warnings"] if w["code"] == "proposal_exceeds_rating"]
        self.assertEqual(said["values"], {"item": "tray", "rating": 230, "temperature": 240,
                                          "steps": ["bake"]})
        for words in ("cannot be approved", "has set nothing", "230", "240"):
            self.assertIn(words, said["message"])
        self.assertEqual(self.see()["warnings"], [])
        error = self.assertRefused("illegal_transition", "deviation_approved",
                                   data=self.answer(proposed), words=("230", "240"))
        self.assertEqual([f["code"] for f in error.details], ["proposal_exceeds_rating"])

    def test_beside_a_real_excess_both_are_said(self):
        self.begin()
        self.heat(250)
        proposed = self.propose(("bake", HOT, 240))
        self.assertEqual(self.excess(proposed), {"tray": 250})
        self.assertIn("proposal_exceeds_rating", self.codes(proposed))

    def test_the_command_says_everything_once(self):
        self.changed(lambda w: w.update(equipment={"tray": {"title": {
            "en": "Tray", "de": "Blech"}}}), "0.3.0")
        self.begin()
        self.heat(240)
        told = self.data("run", "event", self.id, "--language", "de", "--input", "-", stdin={
            "type": "deviation_reported", "data": {"statement": "x", "heat": {
                "equipment": "oven", "temperature_c": 241}}})
        self.assertEqual(self.codes(told), ["temperature_exceeds_rating"])
        self.assertIn("Blech", told["warnings"][0]["message"])  # as the status says it


if __name__ == "__main__":
    unittest.main()
