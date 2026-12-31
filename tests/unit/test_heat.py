"""What the person says a thing is set to now holds for that thing, wherever it is used."""

import json
import random
import unittest

from doughjo import export, history, plan, review, run, workspace
from doughjo.errors import DoughjoError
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
        return {h["equipment"]: "off" if h.get("off") else h["temperature_c"]
                for h in self.see()["heat_now"]}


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
        self.assertEqual(step["changed"], [{
            "field": HOT, "from": 220, "to": 240, "by": "reported", "in_words": {
                "title": "Temperature", "from": 220, "to": 240, "unit": "C"}}])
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
            self.assertIsNone(self.ready("10:10"))  # told late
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

    def test_a_clock_that_was_set_back(self):
        self.begin()
        self.heat(240, clock="10:20", **NOW)
        self.tell("observation", clock="09:00", data={"kind": "look"})
        heat, = self.see()["heat_now"]
        self.assertEqual((heat["temperature_c"], heat["since"], heat["precision"]),
                         (240, None, "unknown"))


class HiddenHeatTest(HeatCase):
    """A known excess ends with a newer statement or an approval, not with the form or the order
    of what is recorded."""

    def tray(self, degrees):
        self.kitchen(tray={"available": True, "max_temperature_c": degrees})

    def test_nor_an_approval_in_between(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240, "tray")
        self.agree(("bake", HOT, 215))
        self.assertEqual((self.degrees()["bake"], self.now_set(), self.excess()), (215, {}, {}))
        self.heat(230)
        self.assertEqual((self.degrees()["bake"], self.now_set()), (230, {"oven": 230}))

    def late(self, degrees, at, **more):
        return self.heat(degrees, occurred_at=self.time(at), time_precision="exact", late=True,
                         **more)

    def test_a_time_that_became_unknown(self):
        self.begin()
        self.heat(240, clock="11:10", **NOW)
        self.tell("observation", clock="10:12", data={"kind": "look"})
        self.late(200, "10:12")
        self.assertEqual((self.now_set(), self.excess()), ({"oven": 240}, {"tray": 240}))

    def test_a_late_report_whose_time_is_lost(self):
        for degrees, kept in ((260, 260), (200, 240)):
            with self.subTest(degrees=degrees):
                self.begin("10:00")
                self.heat(240, clock="11:10", occurred_at=self.time("11:10"),
                          time_precision="exact")
                self.tell("observation", clock="10:12", data={"kind": "look"})
                told = self.heat(degrees, minutes_ago=5, late=True)
                self.assertIsNone(told["recorded"][0]["occurred_at"])
                self.assertEqual((self.now_set(), self.excess()["tray"]), ({"oven": kept}, kept))
                self.tell("abandoned")

    def test_neither_time_known(self):
        for degrees, kept in ((260, 260), (200, 240)):
            with self.subTest(degrees=degrees):
                self.begin("10:00")
                self.tell("observation", clock="11:30", data={"kind": "look"},
                          occurred_at=self.time("11:30"), time_precision="exact")
                self.heat(240)
                self.tell("observation", clock="10:12", data={"kind": "look"})
                told = self.heat(degrees, minutes_ago=5, late=True)
                self.assertIsNone(told["recorded"][0]["occurred_at"])
                self.assertEqual(self.now_set(), {"oven": kept})
                self.tell("abandoned")


class SwitchedOffTest(HeatCase):
    def off(self, equipment="oven", clock=None, **more):
        return self.tell("deviation_reported", clock=clock, data={
            "statement": "I switched it off",
            "heat": {"equipment": equipment, "off": True}}, **more)

    def needed(self, answer=None):
        return [w["values"] for w in (answer or self.see())["warnings"]
                if w["code"] == "heat_is_off"]

    def ready(self):
        return {p["id"]: (p["status"], p.get("ready_in_minutes"))
                for p in self.see()["preparations_outstanding"] if p["id"] == "heat-oven"}

    def test_it_ends_the_heat_and_says_what_needs_it(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240)
        told = self.off(clock="10:30", **NOW)
        self.assertEqual(self.see()["heat_now"], [{
            "equipment": "oven", "title": "oven", "off": True, "since": self.time("10:30"),
            "precision": "exact"}])
        self.assertEqual((self.excess(told), self.degrees()["bake"]), ({}, 220))
        self.assertNotIn("changed", self.see()["current_step"])
        self.assertEqual(self.needed(told), [
            {"equipment": "oven", "needed_by": ["bake", "cool", "heat-oven"]}])
        said, = [w["message"] for w in told["warnings"] if w["code"] == "heat_is_off"]
        self.assertIn("'bake'", said)
        self.over(*STEPS[3:])
        self.assertEqual(self.needed(), [])

    def reason(self):
        return next(p for p in self.see()["preparations_outstanding"]
                    if p["id"] == "heat-oven")["ready_reason"]

    def test_a_proposal_does_not_count_on_a_done_one(self):
        self.begin()
        self.oven("done")
        shorter = ("prove", "duration_minutes", {"min": 1, "max": 2})
        self.assertNotIn("preparation_timing_unknown", self.codes(self.propose(shorter)))
        self.off()
        self.assertIn("preparation_timing_unknown", self.codes(self.propose(shorter)))

    def test_what_replaces_it(self):
        self.begin()
        self.over(*STEPS[:3])
        self.off()
        self.agree(("cool", HOT, 210))
        self.assertEqual(self.needed()[0]["needed_by"], ["bake", "heat-oven"])
        self.agree(("bake", HOT, 215))
        self.assertEqual((self.needed(), self.now_set()), ([], {}))
        self.off()
        self.heat(240)
        self.assertEqual((self.needed(), self.excess()), ([], {"tray": 240}))

    def test_what_is_refused(self):
        self.begin()
        for more in ({"off": True, "temperature_c": 200}, {"off": False}, {"off": 1},
                     {"off": None}):
            with self.subTest(more=more):
                self.assertRefused("invalid", "deviation_reported", words=("off",), data={
                    "statement": "x", "heat": {"equipment": "oven", **more}})

    def test_the_review_the_comparison_and_the_export(self):
        self.begin()
        self.over(*STEPS)
        self.off()  # as everybody does in the end
        self.tell("finished")
        first = self.id
        self.begin("12:00")
        self.over(*STEPS)
        self.tell("finished")
        self.assertEqual(history.compare(self.ws, first, self.id)["variables"], [])
        self.begin("13:00")
        self.over(*STEPS[:4])
        self.off()
        self.over(*STEPS[4:])
        self.tell("finished")
        found = history.compare(self.ws, first, self.id)["variables"]
        self.assertEqual([(v["kind"], v["a"], v["b"]) for v in found],
                         [("deviation", None, "I switched it off")])
        off = {"equipment": "oven", "off": True}
        saved = review.save(self.ws, self.id, GIVEN)
        self.assertEqual(saved["comparison"]["deviations"][0]["heat"], off)
        export.export(self.ws, "run", [self.id], self.tmp / "out")
        record = json.loads((self.tmp / "out" / f"run-{self.id}.json").read_text())
        self.assertIn({"heat": off}, [event["data"] for event in record["events"]])


class LateHeatTest(HeatCase):
    """A report that is not late is the newest word; a late one counts only if it is higher."""

    def late(self, heat, at="11:05", clock=None):
        return self.tell("deviation_reported", clock=clock, data={
            "statement": "x", "heat": {"equipment": "oven", **heat}}, late=True,
            occurred_at=self.time(at), time_precision="exact")

    def not_applied(self, told):
        return [w["values"] for w in told["warnings"] if w["code"] == "late_heat_not_applied"]

    def test_after_a_clock_correction_what_is_said_now_counts(self):
        for first, now, shown in (({"temperature_c": 230}, {"temperature_c": 250}, 250),
                                  ({"temperature_c": 250}, {"off": True}, "off"),
                                  ({"temperature_c": 250}, {"temperature_c": 225}, 225)):
            with self.subTest(now=now):
                self.begin("10:00")
                self.late(first, clock="11:10")
                self.tell("observation", clock="10:20", data={"kind": "look"})
                self.tell("deviation_reported", clock="10:30", **NOW, data={
                    "statement": "x", "heat": {"equipment": "oven", **now}})
                self.assertEqual(self.now_set(), {"oven": shown})
                self.assertEqual("tray" in self.excess(), shown == 250)
                self.tell("abandoned")

    def test_a_stated_time_does_not_matter_either(self):
        self.begin()
        self.late({"temperature_c": 240}, clock="11:10")
        self.heat(220, occurred_at=self.time("10:30"), time_precision="exact")
        self.assertEqual((self.now_set(), self.excess()), ({"oven": 220}, {}))

    def test_against_a_reported_heat(self):
        self.begin()
        self.heat(240, clock="11:00")
        for heat in ({"temperature_c": 200}, {"off": True}):
            told = self.late(heat, clock="11:10")
            self.assertEqual(self.not_applied(told), [
                {"equipment": "oven", "heat": {"equipment": "oven", **heat}, "counts": 240}])
            self.assertEqual((self.now_set(), self.excess()), ({"oven": 240}, {"tray": 240}))
        self.assertEqual(self.not_applied(self.late({"temperature_c": 240})), [])
        self.assertEqual(self.not_applied(self.late({"temperature_c": 250}, "10:10")), [])
        self.assertEqual(self.now_set(), {"oven": 250})

    def test_against_the_plan_and_what_was_agreed(self):
        self.begin()
        self.assertEqual(self.not_applied(self.late({"temperature_c": 200}, clock="11:10"))[0][
            "counts"], 220)
        self.assertEqual(self.now_set(), {})
        self.over(*STEPS[:3])
        self.heat(250)
        self.agree(("bake", HOT, 225))
        self.late({"temperature_c": 223})
        self.assertEqual((self.now_set(), self.degrees()["bake"]), ({}, 225))
        self.late({"temperature_c": 240})
        self.assertEqual((self.now_set(), self.excess()), ({"oven": 240}, {"tray": 240}))

    def test_against_what_a_done_preparation_heated(self):
        self.kitchen(tray={"available": True, "max_temperature_c": 250})
        self.begin()
        self.agree(("heat-oven", HOT, 250))
        self.oven("done")
        self.kitchen(oven={"available": True, "max_temperature_c": 235},
                     tray={"available": True, "max_temperature_c": 250})
        self.assertEqual(self.excess(), {"oven": 250})
        told = self.late({"temperature_c": 230}, clock="11:10")
        self.assertEqual(self.not_applied(told)[0]["counts"], 250)
        self.assertEqual(self.excess(), {"oven": 250})
        self.over(*STEPS[:3])
        self.agree(("bake", HOT, 200))  # from now on it is not that hot any more
        self.late({"temperature_c": 230})
        self.assertEqual(self.now_set(), {"oven": 230})

    def test_against_what_is_off(self):
        self.begin()
        self.tell("deviation_reported", clock="11:00", data={
            "statement": "x", "heat": {"equipment": "oven", "off": True}})
        self.assertEqual(self.not_applied(self.late({"off": True}, clock="11:10")), [])
        told = self.late({"temperature_c": 200})
        self.assertEqual(self.not_applied(told), [{
            "equipment": "oven", "heat": {"equipment": "oven", "temperature_c": 200},
            "counts": "off"}])
        self.assertIn("is off", next(w["message"] for w in told["warnings"]
                                     if w["code"] == "late_heat_not_applied"))
        self.assertEqual((self.now_set(), self.degrees()["bake"]), ({"oven": "off"}, 220))
        self.assertIn("heat_is_off", self.codes(self.see()))

    def test_a_late_heat_after_off_may_still_be_there(self):
        self.begin()
        self.kitchen(oven={"available": True, "max_temperature_c": unknown("not_known")},
                     tray={"available": True, "max_temperature_c": 230})
        self.heat({"off": True})
        self.late({"temperature_c": 240}, clock="11:10")
        self.late({"temperature_c": 235})
        self.assertEqual((self.now_set(), self.excess()), ({"oven": "off"}, {"tray": 240}))
        self.assertLessEqual({"heat_is_off", "rating_unknown"}, set(self.codes(self.see())))
        self.heat({"off": True})
        self.assertEqual(self.excess(), {})
        self.assertNotIn("rating_unknown", self.codes(self.see()))


class OneWayToSayItTest(HeatCase):
    def test_where_nothing_is_heated(self):
        def cold(workflow):
            for item in (*workflow["steps"], *workflow["preparations"]):
                item["settings"] = {}
        self.changed(cold, "0.3.0")
        self.begin()
        self.report(("prepare", HOT, 30))
        self.assertEqual(self.degrees()["prepare"], 30)

    def test_no_temperature_of_what_is_heated_as_a_change(self):
        self.changed(lambda w: (w.update(equipment={"mat": {
            "title": {"en": "Mat"}, "heated": False}}),
            w["steps"][1].update(settings={"temperature_c": 26}, equipment=["mat"]),
            w["steps"][0].update(equipment=["mat"])), "0.3.0")
        self.begin()
        # "prepare" heats nothing and has no temperature: 240 would be that of something else.
        for ident in ("prepare", "bake", "cool", "boil", "heat-oven"):
            with self.subTest(ident=ident):
                self.assertRefused("invalid", "deviation_reported", data={
                    "statement": "x", "changes": self.changes([(ident, HOT, 240)])},
                    words=(repr(ident), "heat", "oven, pot, tray"))
        self.done("prepare")
        self.report(("prove", HOT, 30))
        self.assertEqual(self.degrees()["prove"], 30)
        self.agree(("bake", HOT, 225))  # a proposal is about the step


class TwoThingsTest(HeatCase):
    def test_a_step_without_a_temperature_makes_nothing_hot(self):
        self.changed(lambda w: w["steps"][4].update(equipment=["tray", "rack"], settings={}),
                     "0.3.0")
        self.kitchen(tray={"available": True, "max_temperature_c": 300},
                     rack={"available": True, "max_temperature_c": 100})
        self.begin()
        self.heat(240, "tray")
        self.assertEqual(self.excess(), {})

    def test_what_is_optional_may_be_off(self):
        self.changed(lambda w: [w["steps"][i].update(
            equipment=["oven"], optional_equipment=["tray"]) for i in (3, 4)], "0.3.0")
        self.begin()
        self.tell("deviation_reported", data={
            "statement": "x", "heat": {"equipment": "tray", "off": True}})
        self.assertNotIn("heat_is_off", self.codes(self.see()))

    def test_a_step_ahead_does_not_cool_what_a_preparation_heated(self):
        self.begin()
        self.agree(("heat-oven", HOT, 230))
        self.oven("done")
        self.kitchen(oven={"available": True, "max_temperature_c": 225},
                     tray={"available": True, "max_temperature_c": 230})
        self.agree(("bake", HOT, 200))
        self.assertEqual(self.excess(), {"oven": 230})
        self.over(*STEPS[:3])
        self.assertNotIn(230, self.excess().values())

    def test_a_step_opened_again_follows_the_heat_only(self):
        self.begin()
        self.over("prepare", "prove")
        self.heat(96, "pot")
        self.assertEqual(self.degrees()["boil"], 96)
        self.tell("step_reopened", "prove", data={"reason": "x"})
        self.assertEqual((self.degrees()["boil"], self.state()["not_applied"]), (96, []))

    def test_what_is_said_of_one_thing_says_nothing_of_the_other(self):
        for more in ({"off": True}, {"temperature_c": 200}):
            with self.subTest(more=more):
                self.begin("10:00")
                self.over(*STEPS[:3])
                self.heat(260)
                self.heat(250, "tray")
                self.tell("deviation_reported", data={
                    "statement": "x", "heat": {"equipment": "tray", **more}})
                self.assertEqual(self.excess(), {"oven": 260, "tray": 260})
                self.assertEqual(self.degrees()["bake"], 260)
                self.tell("abandoned")

    def test_nor_of_what_a_done_preparation_heated(self):
        self.begin()
        self.oven("done")
        self.over(*STEPS[:3])
        self.kitchen(oven={"available": True, "max_temperature_c": 210},
                     tray={"available": True, "max_temperature_c": 230})
        self.heat(200, "tray")
        self.assertEqual(self.excess(), {"oven": 220})
        self.heat(200)
        self.assertEqual(self.excess(), {})

    def test_an_agreed_temperature_of_a_later_step_and_a_newer_heat(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240)
        self.agree(("cool", HOT, 200))
        self.heat(210, "tray")
        self.assertEqual((self.degrees()["bake"], self.degrees()["cool"]), (240, 210))


class OnlyOneReportedTest(HeatCase):
    CODE = "heat_reported_in_part"

    def test_a_tray_says_nothing_of_the_oven(self):
        self.begin()
        self.over(*STEPS[:3])
        self.assertIn(self.CODE, self.codes(self.heat(150, "tray")))
        said, = [w for w in self.see()["warnings"] if w["code"] == self.CODE]
        self.assertEqual(said["values"], {
            "equipment": "tray", "temperature_c": 150, "steps": ["bake", "cool"],
            "as_planned": [{"equipment": "oven", "temperature_c": 220}]})
        self.kitchen(oven={"available": True, "max_temperature_c": 210},
                     tray={"available": True, "max_temperature_c": 230})
        self.assertEqual(self.excess()["oven"], 220)
        self.over("bake")
        self.assertEqual([w["values"]["steps"] for w in self.see()["warnings"]
                          if w["code"] == self.CODE], [["cool"]])
        self.heat(200)
        self.assertNotIn(self.CODE, self.codes(self.see()))
        self.assertEqual(self.excess(), {})

    def test_where_there_is_nothing_to_say(self):
        off = {"off": True}
        for heats in ([(200, "oven")], [(220, "tray")], [(240, "tray")], [(off, "tray")],
                      [(off, "oven"), (150, "tray")], [(90, "pot")]):
            with self.subTest(heats=heats):
                self.begin("10:00")
                self.over(*STEPS[:2])
                for heat in heats:
                    self.heat(*heat)
                self.assertNotIn(self.CODE, self.codes(self.see()))
                self.tell("abandoned")

    def test_what_counts_for_the_step_is_named(self):
        self.begin()
        self.over(*STEPS[:3])
        self.agree(("bake", HOT, 160))
        self.heat(150, "tray")
        said, = [w["values"] for w in self.see()["warnings"] if w["code"] == self.CODE]
        self.assertEqual((said["steps"], said["as_planned"]), (
            ["bake", "cool"], [{"equipment": "oven", "temperature_c": 160}]))

    def test_a_temperature_agreed_since(self):
        self.begin()
        self.over(*STEPS[:4])
        self.heat(150, "tray")
        self.agree(("cool", HOT, 200))
        self.assertNotIn(self.CODE, self.codes(self.see()))

    def test_a_step_ahead_that_was_agreed_to_since(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(150, "tray")
        self.agree(("cool", HOT, 200))
        self.assertEqual([w["values"]["steps"] for w in self.see()["warnings"]
                          if w["code"] == self.CODE], [["bake"]])

    def test_what_one_preparation_heats_together(self):
        self.changed(lambda w: w["preparations"][1].update(equipment=["oven", "tray"]), "0.3.0")
        self.begin()
        self.heat(200)
        self.assertNotIn(self.CODE, self.codes(self.see()))


class ReadinessTest(HeatCase):
    OFF = {"equipment": "oven", "off": True}

    def said(self, heat, clock=None, **more):
        return self.tell("deviation_reported", clock=clock,
                         data={"statement": "x", "heat": heat}, **more)

    def ready(self, clock=None):
        """``(status, minutes, code)`` of the preparation, ``None`` if there is nothing to say."""
        return next(((p["status"], p.get("ready_in_minutes"), p.get("ready_reason_code"))
                     for p in self.see(clock)["preparations_outstanding"]
                     if p["id"] == "heat-oven"), None)

    def test_a_late_start_is_never_marked_exact(self):
        for heat in (self.OFF, {"equipment": "oven", "temperature_c": 200}):
            with self.subTest(heat=heat):
                self.begin("10:00")
                self.said(heat, "10:10", **NOW)
                self.heat(220, clock="10:40", **NOW)
                self.oven("started", "10:41", occurred_at=self.time("10:01"),
                          time_precision="exact", late=True)
                shown, = [p for p in self.see()["preparations_outstanding"]
                          if p["id"] == "heat-oven"]
                self.assertEqual({k: shown[k] for k in (
                    "ready_in_minutes", "ready_at_earliest", "ready_precision",
                    "ready_reason_code")}, {
                        "ready_in_minutes": None, "ready_at_earliest": None,
                        "ready_precision": "unknown", "ready_reason_code": "told_late"})
                self.tell("abandoned")

    def test_nor_is_one_that_was_not_said_to_be_now(self):
        exactly = {"occurred_at": self.time("10:01"), "time_precision": "exact"}
        for heats, more, kind, told in (
                ((self.OFF, 220), {}, "started", exactly),
                ((150, 220), {}, "started", exactly),
                ((220,), {}, "started", exactly),  # maybe it was set only then
                ((self.OFF, 220), {}, "started", {"minutes_ago": 44}),
                ((self.OFF, 220), {}, "done", {"minutes_ago": 40}),
                ((self.OFF, 220), {}, "done", {}),
                ((self.OFF, 220), NOW, "started", {"minutes_ago": 40})):
            with self.subTest(heats=heats, kind=kind, told=told):
                self.begin("10:00", occurred_at=None)
                for minute, heat in zip(("10:10", "10:40"), heats):
                    self.heat(self.degrees_of(heat), clock=minute, **more)
                if more:  # the clock is corrected
                    self.tell("observation", clock="10:20", data={"kind": "look"})
                self.oven(kind, "10:21" if more else "10:45", **told)
                self.assertEqual(self.ready(), (kind, None, "not_said_now"))
                self.oven(kind, **NOW)
                self.assertEqual(self.ready(), None if kind == "done" else ("started", 30.0, None))
                self.tell("abandoned")

    @staticmethod
    def degrees_of(heat):
        return {"off": True} if isinstance(heat, dict) else heat

    def test_a_late_report_and_an_agreed_temperature_are_words_about_it_too(self):
        self.begin("10:00", occurred_at=None)
        self.said(self.OFF, "10:20", minutes_ago=5, late=True)
        self.oven("started", "10:30", minutes_ago=20)
        self.assertEqual(self.ready(), ("started", None, "not_said_now"))
        self.tell("abandoned")
        self.begin("10:00", occurred_at=None)
        self.agree(("heat-oven", HOT, 250), ("bake", HOT, 230))
        self.oven("started", "10:30", minutes_ago=20)
        self.assertEqual(self.ready(), ("started", None, "not_said_now"))
        self.oven("started", **NOW)
        self.assertEqual(self.ready(), ("started", 30.0, None))

    def test_each_thing_that_it_heats_counts(self):
        self.changed(lambda w: w["preparations"][1].update(equipment=["oven", "stone"]), "0.3.0")
        self.begin()
        self.heat(220)
        self.heat(150, "stone")
        self.oven("started", **NOW)
        self.assertEqual(self.ready(), ("started", None, "other_temperature"))

    def test_a_shorter_wait_for_what_may_not_be_ready(self):
        def approve(least):
            proposed = self.propose(("prove", "duration_minutes", {"min": least, "max": 60}))
            return proposed, {"data": self.answer(proposed)}
        self.begin("10:00")
        self.tell("preparation_done", data={"preparation_id": "heat-water"})
        self.done("prepare", "10:25", **NOW)
        self.oven("started", late=True, occurred_at=self.time("10:20"), time_precision="exact")
        proposed, answer = approve(1)
        self.assertIn("preparation_too_late", self.codes(proposed))
        self.assertRefused("illegal_transition", "deviation_approved", **answer,
                           words=("25", "'bake'"))
        # 25 more minutes at best: long enough for that, but nobody knows.
        for least, codes in ((29, []), (27, ["preparation_timing_unknown"]), (28, [])):
            proposed, answer = approve(least)
            told = self.tell("deviation_approved", **answer)
            self.assertEqual((self.codes(proposed), self.codes(told)), (codes, codes))
        self.oven("done", minutes_ago=1, late=True)
        proposed, answer = approve(5)  # it may be ready, so nothing refuses it
        self.assertEqual(self.codes(self.tell("deviation_approved", **answer)),
                         ["preparation_timing_unknown"])

    def test_too_late_even_if_the_step_began_just_now(self):
        for told in ({"late": True, "minutes_ago": 1}, {"minutes_ago": 1}, NOW):
            with self.subTest(told=told):
                self.begin("10:00")
                self.tell("preparation_done", data={"preparation_id": "heat-water"})
                self.done_sometime("prepare")
                self.oven("started", "10:20", **told)
                # "prove" and then "boil", which takes a minute.
                self.refused(("prove", "duration_minutes", {"min": 5, "max": 20}),
                             words=("30" if told is NOW else "29", "begin in 6"))
                self.agree(("prove", "duration_minutes", {"min": 29, "max": 40}))
                self.refused(("prove", "duration_minutes", {"min": 27, "max": 40}))
                self.tell("abandoned")

    def test_not_certainly_too_late(self):
        self.changed(lambda w: w["steps"][2].pop("duration_minutes"), "0.3.0")
        self.begin("10:00")
        self.tell("preparation_done", data={"preparation_id": "heat-water"})
        self.done_sometime("prepare")
        self.oven("started", "10:20", **NOW)  # how long "boil" takes is not known
        told = self.agree(("prove", "duration_minutes", {"min": 5, "max": 20}))
        self.assertEqual(self.codes(told), ["preparation_timing_unknown"])

    def test_a_start_without_a_time_may_have_been_long_ago(self):
        self.begin("10:00")
        self.tell("preparation_done", data={"preparation_id": "heat-water"})
        self.oven("started")
        told = self.agree(("prove", "duration_minutes", {"min": 5, "max": 20}))
        self.assertEqual(self.codes(told), ["preparation_timing_unknown"])

    def test_what_was_there_already_is_not_said_again(self):
        self.begin()
        self.assertEqual(self.codes(self.agree(("bake", HOT, 225))),
                         ["preparation_temperature_differs"])
        self.assertEqual(self.codes(self.agree(("prove", "instruction", "Wait."))), [])

    def test_a_shorter_step_that_nobody_knows_the_start_of(self):
        self.begin("10:00")
        self.tell("preparation_done", data={"preparation_id": "heat-water"})
        self.done_sometime("prepare")
        for least, codes in ((20, ["preparation_timing_unknown"]),
                             (10, ["preparation_timing_unknown"]), (12, [])):
            told = self.agree(("prove", "duration_minutes", {"min": least, "max": 60}))
            self.assertEqual(self.codes(told), codes)
        told = self.agree(("heat-oven", "duration_minutes", 45))
        self.assertEqual(self.codes(told), ["preparation_timing_unknown"])

    def test_how_a_time_in_the_past_is_told(self):
        self.begin("10:00")
        self.tell("observation", clock="10:40", data={"kind": "look"}, **NOW)
        for kind, data in (("deviation_reported", {"statement": "x", "heat": self.OFF}),
                           ("preparation_started", {"preparation_id": "heat-oven"}),
                           ("preparation_done", {"preparation_id": "heat-oven"})):
            self.assertRefused("invalid", kind, data=data, minutes_ago=20, words=(
                "leave the time out if it still holds", "late", "only if it is over"))
        self.tell("abandoned")
        self.changed(lambda w: w["preparations"][1].update(settings={}), "0.3.0")
        self.begin("10:00")
        for kind, data in (("observation", {"kind": "look"}),
                           ("preparation_done", {"preparation_id": "heat-oven"})):
            self.tell("observation", clock="10:40", data={"kind": "look"}, **NOW)
            error = self.assertRefused("invalid", kind, data=data, minutes_ago=20,
                                       words=('mark it with "late": true',))
            self.assertNotIn("still holds", error.message)

    def test_only_what_was_said_is_given_as_the_reason(self):
        self.begin("11:00")
        self.oven("started", "11:01", **NOW)
        self.heat(200, clock="11:05", **NOW)
        self.assertEqual(self.ready(), ("started", None, "other_temperature"))
        self.oven("done", "11:45", occurred_at=self.time("11:40"), time_precision="exact",
                  late=True)
        self.assertEqual(self.ready(), ("done", None, "told_late"))
        self.assertNotIn("switched off", json.dumps(self.see()))

    def test_it_is_said_while_the_step_needs_it(self):
        self.begin()
        self.oven("done", "10:05", **NOW)
        self.assertIsNone(self.ready())
        self.said(self.OFF)
        self.heat(220)
        self.assertEqual(self.ready(), ("done", None, "switched_off"))
        self.assertNotIn("readiness_unknown", self.codes(self.see()))
        self.over(*STEPS[:3])
        said, = [w for w in self.see()["warnings"] if w["code"] == "readiness_unknown"]
        self.assertEqual(said["values"], {"preparation_id": "heat-oven", "step": "bake",
                                          "status": "done", "reason": "switched_off"})
        self.assertIn("switched off", said["message"])
        self.heat(220)  # that it is set says nothing about being hot
        self.assertIn("readiness_unknown", self.codes(self.see()))
        self.oven("done", **NOW)
        self.assertEqual((self.codes(self.see()), self.ready()),
                         (["preparation_not_recorded"], None))  # the other preparation
        self.said(self.OFF)
        self.assertIn("readiness_unknown", self.codes(self.see()))
        self.done("bake")
        self.assertNotIn("readiness_unknown", self.codes(self.see()))
        self.assertIsNone(self.ready())

    def test_an_approval_that_shortens_the_wait_says_that_it_is_not_known(self):
        self.begin()
        self.tell("preparation_done", data={"preparation_id": "heat-water"})
        self.oven("started", "10:01", **NOW)
        self.heat(240)
        self.refused(("prove", "duration_minutes", {"min": 12, "max": 20}), words=("30", "22"))
        told = self.agree(("prove", "duration_minutes", {"min": 22, "max": 30}))
        self.assertIn("preparation_timing_unknown", self.codes(told))

    def test_what_is_not_started_has_no_ready_time(self):
        self.changed(lambda w: w["preparations"][1].update(
            start_at={"step": "prepare", "offset_minutes": 5}), "0.3.0")
        self.begin()
        shown = next(p for p in self.see()["preparations_outstanding"] if p["id"] == "heat-oven")
        self.assertEqual((shown["status"], shown["due_in_minutes"], shown["ready_in_minutes"]),
                         ("not_started", 5.0, None))

    def test_what_leaves_it_known(self):
        self.begin()
        self.oven("started", "10:05", **NOW)
        self.heat(220)
        self.heat(300, "pot")
        self.assertEqual(self.ready("10:10"), ("started", 25.0, None))
        self.tell("abandoned")
        self.begin()
        self.heat(300, "pot")
        self.oven("started", "10:28", occurred_at=self.time("10:27"), time_precision="exact")
        self.assertEqual(self.ready("10:30"), ("started", 27.0, None))

    def test_what_is_told_late_makes_it_unknown_though_it_does_not_count(self):
        for heat, code in ((self.OFF, "switched_off"),
                           ({"equipment": "oven", "temperature_c": 200}, "other_temperature")):
            with self.subTest(code=code):
                self.begin("10:00")
                self.oven("started", "10:05", **NOW)
                self.said(heat, "10:20", minutes_ago=5, late=True)
                self.assertEqual((self.ready(), self.now_set()), (("started", None, code), {}))
                self.tell("abandoned")

    def test_a_start_while_it_is_off_or_at_another_temperature(self):
        self.begin()
        self.said(self.OFF)
        self.oven("started")
        self.assertEqual(self.ready(), ("started", None, "switched_off"))
        self.oven("done")
        self.assertEqual(self.ready(), ("done", None, "switched_off"))
        self.heat(200)
        self.oven("started")
        self.assertEqual(self.ready(), ("started", None, "other_temperature"))
        self.oven("done", **NOW)  # whoever says so has looked
        self.assertIsNone(self.ready())
        self.heat(220)
        self.oven("started", "10:20", **NOW)
        self.assertEqual(self.ready("10:30"), ("started", 20.0, None))

    def test_a_preparation_without_a_temperature_is_as_ready_as_said(self):
        self.changed(lambda w: w["preparations"][1].update(settings={}), "0.3.0")
        self.begin()
        self.oven("started", "10:05", **NOW)
        self.oven("done", "10:15", occurred_at=self.time("10:10"), time_precision="exact",
                  late=True)
        self.heat(240)
        self.assertIsNone(self.ready())

    def test_a_late_start_leaves_what_is_done_as_it_is(self):
        self.begin()
        self.oven("done", "10:30", **NOW)
        self.oven("started", occurred_at=self.time("10:02"), time_precision="exact", late=True)
        self.assertIsNone(self.ready())


class FirstUseTest(HeatCase):
    """The oven is to be hot before "boil", which does not use it; "bake" is the first that does."""

    def setUp(self):
        super().setUp()
        self.before_boil()

    def before_boil(self, version="0.3.0", **more):
        self.changed(lambda w: w["preparations"][1].update(before_step="boil", **more), version)
        self.begin()

    def unready(self, kind="done", name="oven"):
        """Say during "prove" that it is done, and that it was off since."""
        self.over("prepare")
        self.oven(kind)
        self.tell("deviation_reported", data={
            "statement": "x", "heat": {"equipment": name, "off": True}})
        self.heat(220, name)

    def said(self):
        """``(step of the warning, code in the list)``, each ``None`` if it is not there."""
        seen = self.see()
        steps = [w["values"]["step"] for w in seen["warnings"] if w["code"] == "readiness_unknown"]
        listed = [p["ready_reason_code"] for p in seen["preparations_outstanding"]
                  if p["id"] == "heat-oven" and "ready_reason_code" in p]
        self.assertLessEqual(max(len(steps), len(listed)), 1)
        return next(iter(steps), None), next(iter(listed), None)

    def test_it_is_said_until_the_first_use_is_over(self):
        for kind in ("done", "started"):
            with self.subTest(kind=kind):
                self.unready(kind)
                self.assertEqual(self.said(), (None, "switched_off"))
                for step_id in ("prove", "boil"):  # "boil" and then "bake" are under way
                    self.over(step_id)
                    self.assertEqual(self.said(), ("bake", "switched_off"))
                self.over("bake")
                self.assertEqual(self.said(), (None, None))
                self.tell("step_reopened", "bake", data={"reason": "x"})
                self.assertEqual(self.said(), ("bake", "switched_off"))
                self.oven("done", **NOW)
                self.assertEqual(self.said(), (None, None))
                self.tell("abandoned")
                self.begin()

    def test_one_that_is_not_ready_yet(self):
        def told(clock):
            seen = self.see(clock)
            return [w["values"] for w in seen["warnings"]
                    if w["code"] == "preparation_not_ready"], self.ready_in(seen)
        self.over("prepare")
        self.oven("started", "10:05", **NOW)
        self.assertEqual(told("10:06"), ([], 29.0))
        for step_id in ("prove", "boil"):
            self.over(step_id)
            self.assertEqual(told("10:10"), ([{
                "preparation_id": "heat-oven", "step": "bake", "ready_in_minutes": 25.0,
                "ready_at": self.time("10:35"), "precision": "exact"}], 25.0))
        self.assertIn("10:35", next(w["message"] for w in self.see()["warnings"]
                                    if w["code"] == "preparation_not_ready"))
        self.assertEqual(told("10:35")[0], [])
        self.at("10:10")
        self.over("bake")
        self.assertEqual(told("10:10"), ([], None))

    def ready_in(self, seen):
        return next((p["ready_in_minutes"] for p in seen["preparations_outstanding"]
                     if p["id"] == "heat-oven"), None)

    def test_one_that_was_started_at_an_unknown_time(self):
        self.over("prepare")
        self.oven("started")
        self.assertEqual(self.said(), (None, "start_unknown"))
        self.over("prove")
        self.assertEqual(self.said(), ("bake", "start_unknown"))
        self.over("boil")
        self.assertEqual(self.said(), ("bake", "start_unknown"))
        shown = next(p for p in self.see()["preparations_outstanding"] if p["id"] == "heat-oven")
        self.assertEqual((shown["ready_in_minutes"], shown["ready_at_earliest"]), (None, None))
        self.oven("started", "10:20", **NOW)
        self.tell("observation", clock="09:30", data={"kind": "look"})  # the clock was wrong
        self.assertEqual(self.said(), ("bake", "start_unknown"))
        self.over("bake")
        self.assertEqual(self.said(), (None, None))

    def test_one_that_was_never_recorded(self):
        self.over("prepare", "prove")
        for step_id in ("boil", "bake"):
            self.assertIn("heat-oven", [w["values"]["preparation_id"] for w in
                                        self.see()["warnings"]
                                        if w["code"] == "preparation_not_recorded"])
            self.over(step_id)

    def test_what_has_no_temperature_is_needed_by_its_step_alone(self):
        self.tell("abandoned")
        self.before_boil("0.4.0", settings={})
        self.over("prepare")
        self.oven("started", "10:05", **NOW)
        self.over("prove")
        self.assertIn("preparation_not_ready", self.codes(self.see("10:10")))
        self.over("boil")
        self.assertNotIn("preparation_not_ready", self.codes(self.see()))

    def test_a_skipped_use_uses_nothing(self):
        self.unready()
        self.over("prove", "boil")
        self.tell("step_skipped", "bake", data={"reason": "x"})
        self.assertEqual(self.said(), ("cool", "switched_off"))
        self.tell("step_reopened", "bake", data={"reason": "x"})
        self.assertEqual(self.said(), ("bake", "switched_off"))

    def test_reconciled(self):
        self.unready()
        self.tell("reconciled", "bake", data={"reason": "x"})
        self.assertEqual(self.said(), ("bake", "switched_off"))
        self.tell("reconciled", "cool", data={"reason": "x"})
        self.assertEqual(self.said(), (None, None))

    def test_what_no_later_step_heats(self):
        self.tell("abandoned")
        self.before_boil("0.4.0", equipment=["stone"])
        self.unready(name="stone")
        self.over("prove")
        self.assertEqual(self.said(), ("boil", "switched_off"))
        self.over("boil")
        self.assertEqual(self.said(), (None, None))

    def test_a_use_before_it_is_to_be_ready_does_not_count(self):
        self.tell("abandoned")
        self.changed(lambda w: (w["preparations"][1].update(before_step="boil"),
                                w["steps"][1].update(equipment=["oven"],
                                                     settings={"temperature_c": 40})), "0.4.0")
        self.begin()
        self.unready()
        self.over("prove")
        self.assertEqual(self.said(), ("bake", "switched_off"))

    def test_a_step_that_uses_it_without_a_temperature(self):
        self.tell("abandoned")
        self.changed(lambda w: (w["preparations"][1].update(before_step="boil"),
                                w["steps"][3].update(settings={})), "0.4.0")
        self.begin()
        self.unready()
        self.over("prove", "boil")
        self.assertEqual(self.said(), ("cool", "switched_off"))


class AnyOrderTest(HeatCase):
    """Records in any order beside a model of the rules, which compares no times.

    It has one clock of its own, that nobody corrects, to check the one thing that matters about
    a ready time: it is not before the last word about the oven and the time that heating takes.
    """

    RATING, PLANNED, HEATING, SEEDS = 230, 220, 30, 8

    def test_any_order(self):
        for seed in range(self.SEEDS):
            with self.subTest(seed=seed):
                self.walk(random.Random(seed))
                self.tell("abandoned")

    def walk(self, chance):
        self.begin("10:00")
        self.minute, self.current, self.log = 0, 0, []
        self.real, self.last_word = 0, None  # minutes; what was said of the oven, or None
        self.after_off = {}  # equipment: the highest late heat since it is off
        self.stands = {"oven": None, "tray": None}  # a temperature or "off"
        self.agreed = {}  # step: temperature; what stands is newer, or gone
        self.status, self.why = "open", None  # of the preparation that heats the oven
        for _ in range(14):
            passed = chance.randint(0, 6)
            self.real += passed
            self.minute = max(0, self.minute + passed - (40 if chance.random() < 0.1 else 0))
            self.at(self.clock_at(self.minute))
            getattr(self, chance.choice(("now", "now", "now", "late", "late", "agree_now", "next",
                                         "next", "back", "prepare", "prepare")))(chance)
            self.check(self.see())

    def clock_at(self, minute):
        return f"{10 + minute // 60}:{minute % 60:02}"

    def past(self, chance):
        return {"late": True, "time_precision": "exact", "occurred_at": self.time(
            self.clock_at(max(0, self.minute - chance.randint(0, 20))))}

    def report_heat(self, chance, **more):
        name = chance.choice(("oven", "oven", "tray"))
        value = chance.choice(("off", 200, 220, 235, 240, 260))
        self.log.append((name, value, more))
        self.tell("deviation_reported", data={"statement": "x", "heat": {
            "equipment": name, **({"off": True} if value == "off" else {"temperature_c": value})}},
            **more)
        if name == "oven" and (self.status == "open" or value != self.PLANNED):
            self.last_word = self.real
        elif name == "oven" and self.last_word is None:
            self.last_word = -self.HEATING  # that it is as planned moves nothing, but was said
        if name == "oven" and self.status != "open" and value != self.PLANNED and not (
                more.get("late") and self.stands[name] == "off"):
            self.why = "switched_off" if value == "off" else "other_temperature"
        return name, value

    def now(self, chance):
        name, value = self.report_heat(chance, **chance.choice(({}, NOW)))
        self.stands[name] = value
        self.after_off.pop(name, None)

    def late(self, chance):
        name, value = self.report_heat(chance, **self.past(chance))
        stands = self.stands[name]
        if stands is None:
            stands = max(self.agreed.get(step, self.PLANNED) for step in STEPS[3:]
                         if STEPS.index(step) >= self.current)
        if value != "off" and stands == "off":
            self.after_off[name] = max(value, self.after_off.get(name, 0))
        elif value != "off" and value > stands:
            self.stands[name] = value

    def agree_now(self, chance):
        if self.current < 3:
            return
        self.log.append("approve 215")
        self.agree((STEPS[self.current], HOT, 215))
        self.stands, self.after_off = {"oven": None, "tray": None}, {}
        self.agreed = {STEPS[self.current]: 215}

    def next(self, chance):
        if self.current < 4:
            self.log.append("next")
            self.done_sometime(STEPS[self.current])
            self.current += 1

    def back(self, chance):
        # An approval that has not begun again would give back the heat that it replaced.
        if self.current in (1, 2, 3) and "approve 215" not in self.log:
            self.log.append("back")
            self.current -= 1
            self.tell("step_reopened", STEPS[self.current], data={"reason": "x"})

    def prepare(self, chance):
        kind = chance.choice(("started", "done"))
        more = chance.choice((NOW, NOW, {}, {"minutes_ago": chance.randint(1, 40)},
                              self.past(chance)))
        self.log.append((kind, more))
        try:
            self.oven(kind, **more)
        except DoughjoError as error:  # a time before the last known one
            self.assertEqual(error.code, "invalid")
            self.log.append("refused")
            return
        if more.get("late"):
            # Whether it undoes what is there is a matter of times: only take over what came out.
            entry = self.state()["preparations"]["heat-oven"]
            came_out = entry["status"], entry["unready"]
            self.assertIn(came_out, ((kind, "told_late"), (self.status, self.why)), self.log)
            self.status, self.why = came_out
            return
        self.status, self.why = kind, None
        if self.stands["oven"] == "off":
            self.why = "switched_off"
        elif kind == "started" and self.stands["oven"] not in (None, self.PLANNED):
            self.why = "other_temperature"
        elif more is not NOW and self.last_word is not None:
            self.why = "not_said_now"

    def check(self, seen):
        self.assertEqual(self.now_set(), {k: v for k, v in self.stands.items() if v is not None},
                         self.log)
        hot = [value for value in self.stands.values() if value not in (None, "off")]
        if max((*hot, *self.after_off.values()), default=0) > self.RATING:
            self.assertIn("tray", self.excess(seen), self.log)
        else:
            self.assertEqual(self.excess(seen), {}, self.log)
        if self.current >= 3:
            step = STEPS[self.current]
            self.assertEqual(seen["current_step"]["settings"]["temperature_c"],
                             max(hot, default=self.agreed.get(step, self.PLANNED)), self.log)
        minutes = next((p["ready_in_minutes"] for p in seen["preparations_outstanding"]
                        if p["id"] == "heat-oven" and p["status"] == "started"), None)
        if minutes is not None and self.last_word is not None:
            self.assertGreaterEqual(self.real + minutes, self.last_word + self.HEATING, self.log)
        why = self.why or ("start_unknown" if self.status == "started" and minutes is None
                           else None)
        self.assertEqual("preparation_not_ready" in self.codes(seen),
                         self.current == 3 and bool(minutes), self.log)
        unknown_now = [w["values"]["reason"] for w in seen["warnings"]
                       if w["code"] == "readiness_unknown"]
        self.assertEqual(unknown_now, [why] if why and self.current == 3 else [],
                         self.log)
        shown = [p.get("ready_reason_code") for p in seen["preparations_outstanding"]
                 if p["id"] == "heat-oven" and p["status"] != "not_started"]
        if self.current <= 3 and self.status != "open":
            self.assertEqual(shown, [] if self.status == "done" and not why else [why],
                             self.log)


class HeatLeftOnTest(HeatCase):
    """A run that ends while something was last reported as on."""

    def left_on(self, answer=None):
        return {w["values"]["equipment"]: w["values"]["temperature_c"]
                for w in (answer or self.see())["warnings"] if w["code"] == "heat_left_on"}

    def end(self, kind):
        if kind == "finished":
            self.over(*STEPS)
            return self.data("run", "finish", self.id)
        return self.data("run", "abandon", self.id)

    def test_both_ends_say_so_until_it_is_off(self):
        for kind in ("finished", "abandoned"):
            with self.subTest(kind):
                self.begin()
                self.heat(220, clock="10:05", **NOW)
                self.heat(200, "tray")
                self.assertEqual(self.left_on(), {})
                answer = self.end(kind)
                self.assertEqual(answer["status"], kind)
                self.assertEqual(self.left_on(answer), {"oven": 220, "tray": 200})
                said = answer["warnings"][0]
                self.assertEqual(said["values"], {
                    "equipment": "oven", "temperature_c": 220, "since": self.time("10:05")})
                self.assertIn(f"doughjo run heat {self.id} --equipment oven --off",
                              said["message"])
                self.assertEqual(self.now_set(), {"oven": 220, "tray": 200})
                for name, left in (("oven", {"tray": 200}), ("tray", {})):
                    answer = self.data("run", "heat", self.id, "--equipment", name, "--off",
                                       "--at", "now")
                    self.assertEqual(self.left_on(answer), left)
                    self.assertNotIn("heat_is_off", self.codes(answer))
                self.assertEqual(self.now_set(), {"oven": "off", "tray": "off"})
                self.assertTrue(run.load(self.ws, self.id).records[-1]["after_run"])
                self.assertEqual(self.see()["status"], kind)

    def test_nothing_is_said_if_it_is_off_or_nobody_said_a_heat(self):
        self.begin()
        self.assertEqual(self.left_on(self.end("abandoned")), {})
        self.begin()
        self.heat(240)
        self.heat({"off": True})
        self.assertEqual(self.left_on(self.end("finished")), {})

    def test_a_temperature_agreed_to_since_does_not_hide_it(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240)
        self.agree(("bake", HOT, 225))
        self.assertEqual(self.left_on(self.end("abandoned")), {"oven": 240})

    def test_what_may_be_told_after_the_end(self):
        self.begin()
        self.heat(220, clock="10:05", **NOW)
        self.tell("abandoned", clock="10:30", **NOW)
        before = self.state()
        self.heat({"off": True}, late=True, clock="10:40", minutes_ago=15)
        self.assertEqual(self.left_on(), {"oven": 220})  # told late, it does not count
        self.heat({"off": True}, minutes_ago=15)  # before the end, as if it was said then
        self.assertEqual(self.left_on(), {})
        self.heat(180)
        self.assertEqual(self.left_on(), {"oven": 180})
        after = self.state()
        for key in ("status", "ended", "current", "steps", "changes", "times", "not_applied"):
            self.assertEqual(after[key], before[key], key)
        self.assertRefused("illegal_transition", "deviation_reported", data={
            "statement": "x", "heat": {"equipment": "oven", "off": True}, "changes": [
                {"step_id": "bake", "field": "duration_minutes", "to": {"min": 1, "max": 2}}]})

    def test_a_comparison_does_not_count_it(self):
        self.begin()
        self.tell("abandoned")
        first = self.id
        self.begin()
        self.tell("abandoned")
        before = history.compare(self.ws, first, self.id)
        for said in (50, 240, {"off": True}):
            self.heat(said)
            self.assertEqual(history.compare(self.ws, first, self.id), before, said)

    def test_heat_comes_first(self):
        self.begin()
        self.over("prepare", "prove", "boil")
        self.heat(240)
        self.at("09:00")  # the clock was set back
        found = self.codes(self.see())
        self.assertEqual(found[0], "temperature_exceeds_rating")
        self.assertIn("clock_behind", found[1:])
        self.assertIn("preparation_not_recorded", found[1:])
        answer = self.data("run", "note", self.id, "--text", "x", "--at", "now")
        self.assertEqual(self.codes(answer)[0], "temperature_exceeds_rating")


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

    def test_a_reconciled_past_the_hot_steps(self):
        self.changed(lambda w: w["steps"][4].update(equipment=[], settings={}), "0.3.0")
        self.begin()
        self.heat(240)
        self.tell("reconciled", "cool", data={"reason": "it is done"})
        self.assertEqual((self.excess(), self.degrees()["bake"]), ({}, 240))
        self.assertEqual(self.now_set(), {"oven": 240})  # nobody said that it was turned off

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
        self.assertEqual(self.now_set(), {"oven": 220})  # nobody said that it is off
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
