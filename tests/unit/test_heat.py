"""What the person says a thing is set to now holds for that thing, wherever it is used."""

import json
import random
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


class HiddenHeatTest(HeatCase):
    """A known excess ends with a newer statement or an approval, not with the form or the order
    of what is recorded."""

    def tray(self, degrees):
        self.kitchen(tray={"available": True, "max_temperature_c": degrees})

    def test_a_report_about_a_later_step_hides_nothing(self):
        for heat in (220, None):
            with self.subTest(heat=heat):
                self.tray(230)
                self.begin()
                if heat:
                    self.heat(heat)
                self.tray(200)
                self.assertEqual(self.excess(), {"tray": 220})
                told = self.report(("bake", HOT, 190))
                self.assertEqual((self.excess(told), self.excess()),
                                 ({"tray": 220}, {"tray": 220}))
                self.assertEqual(self.excess(self.report(("bake", HOT, 240))), {"tray": 240})
                self.report(("bake", HOT, 190))  # said anew
                self.assertEqual(self.excess(), {"tray": 220})
                self.tell("abandoned")

    def test_the_newest_heat_counts_though_the_step_had_its_own(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(240, "tray")
        self.report(("bake", HOT, 220))
        self.assertEqual(self.degrees()["bake"], 220)
        self.heat(230)
        self.assertEqual((self.degrees()["bake"], self.excess()), (240, {"tray": 240}))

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

    def test_a_late_report_and_a_heat_without_a_time(self):
        self.begin()
        self.heat(240, clock="11:00")
        self.late(200, "11:05", clock="11:10")
        self.assertEqual((self.now_set(), self.excess()), ({"oven": 240}, {"tray": 240}))
        self.late(235, "11:05", clock="11:10")
        self.assertEqual(self.now_set(), {"oven": 240})
        self.late(250, "11:05", clock="11:10")
        self.assertEqual(self.now_set(), {"oven": 250})

    def test_a_higher_late_one_does_not_wipe_out_what_was_known(self):
        self.begin()
        self.over(*STEPS[:3])
        self.heat(235, clock="11:00")
        self.late(260, "11:05", clock="11:20")
        self.late(200, "11:10")  # after the 260, but was it after the 235?
        self.assertEqual((self.now_set(), self.excess()["tray"]), ({"oven": 235}, 235))
        self.heat(200)
        self.report(("bake", HOT, 235))
        self.report(("bake", HOT, 260), occurred_at=self.time("11:05"), time_precision="exact",
                    late=True)
        self.assertEqual(self.degrees()["bake"], 260)
        self.report(("bake", HOT, 210), occurred_at=self.time("11:10"), time_precision="exact",
                    late=True)
        self.assertEqual((self.degrees()["bake"], self.excess()["tray"]), (235, 235))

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

    def test_times_so_close_that_they_give_no_order(self):
        self.begin()
        self.late(240, "11:00", clock="11:10")
        self.late(200, "11:01")
        self.assertEqual(self.now_set(), {"oven": 240})
        self.late(200, "11:04")
        self.assertEqual(self.now_set(), {"oven": 200})

    def test_a_late_report_and_what_was_said_or_agreed_of_a_step(self):
        self.begin()
        self.over(*STEPS[:3])
        self.report(("bake", HOT, 240), clock="11:00")
        self.late(200, "10:50", clock="11:10")
        self.assertEqual((self.degrees()["bake"], self.excess()), (240, {"tray": 240}))
        self.report(("bake", HOT, 210), minutes_ago=1, late=True)
        self.assertEqual((self.degrees()["bake"], self.excess()), (240, {"tray": 240}))
        self.agree(("bake", HOT, 225))
        self.tray(210)
        self.late(205, "11:09")
        self.assertEqual((self.degrees()["bake"], self.excess()), (225, {"tray": 225}))

    def test_a_late_report_leaves_a_higher_one_of_a_later_step(self):
        self.begin()
        self.report(("bake", HOT, 260), clock="11:00")
        self.late(225, "10:50", clock="11:10")
        self.assertEqual(self.excess()["tray"], 260)
        self.report(("bake", HOT, 225), minutes_ago=20, late=True)
        self.assertEqual(self.excess()["tray"], 260)

    def test_a_step_opened_again_does_not_bring_back_what_was_replaced(self):
        self.begin()
        self.over(*STEPS[:3])
        self.report(("bake", HOT, 260))
        self.heat(220)
        self.tell("step_reopened", "boil", data={"reason": "not yet"})
        self.assertEqual((self.degrees()["bake"], self.excess()), (220, {}))

    def test_a_done_preparation_stays_hot_until_another_step_changes_that(self):
        self.begin()
        self.report(("heat-oven", HOT, 260))
        self.oven("done")
        self.over(*STEPS[:3])
        self.agree(("cool", HOT, 200))  # which is still to come
        self.assertEqual(self.excess(), {"oven": 260})
        self.agree(("bake", HOT, 210))
        self.assertEqual(self.excess(), {})

    def test_a_lower_value_for_the_step_alone(self):
        self.begin()
        self.over(*STEPS[:4])
        self.heat(240)
        told = self.report(("cool", HOT, 220))
        self.assertEqual((self.degrees()["cool"], self.now_set()), (220, {"oven": 240}))
        self.assertEqual((self.excess(told), self.excess()), ({"tray": 240}, {"tray": 240}))
        self.heat(220)
        self.assertEqual(self.excess(), {})

    def test_an_unknown_rating_is_said_for_it_too(self):
        self.kitchen(tray={"available": True, "max_temperature_c": unknown("not_known")})
        self.begin()
        self.over(*STEPS[:4])
        self.heat(240)
        self.report(("cool", HOT, 220))
        self.assertIn("rating_unknown", self.codes(self.see()))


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

    def test_what_was_said_or_agreed_of_the_step(self):
        self.begin()
        self.over(*STEPS[:3])
        self.agree(("bake", HOT, 225))
        self.report(("bake", HOT, 240))
        self.off()
        self.assertEqual((self.degrees()["bake"], self.excess()), (225, {}))
        self.report(("bake", HOT, 240))
        self.assertEqual((self.degrees()["bake"], self.excess()), (240, {"tray": 240}))

    def test_a_preparation_is_not_ready_any_more(self):
        self.begin()
        self.oven("started", "10:05", **NOW)
        self.assertEqual(self.ready(), {"heat-oven": ("started", 30.0)})
        self.off(clock="10:06")
        self.assertEqual(self.ready(), {"heat-oven": ("started", None)})
        self.assertIn("switched off", self.reason())
        self.oven("done")
        self.assertEqual(self.ready(), {"heat-oven": ("done", None)})
        self.heat(220)  # on again, but since when is it hot?
        self.assertEqual((self.ready(), self.needed()), ({"heat-oven": ("done", None)}, []))
        self.oven("done")
        self.assertEqual(self.ready(), {})
        self.off()
        self.assertEqual(self.ready(), {"heat-oven": ("done", None)})
        self.heat(220)
        self.oven("started", "10:10", **NOW)
        self.assertEqual(self.ready(), {"heat-oven": ("started", 30.0)})
        self.oven("done")
        self.over(*STEPS[:3])
        self.off()
        self.assertEqual(self.ready(), {"heat-oven": ("done", None)})
        self.heat(220)  # its step has begun, so only what is set matters now
        self.assertEqual(self.ready(), {})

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

    def test_told_late(self):
        self.begin()
        self.heat(240, clock="11:00")
        self.off(minutes_ago=0, late=True, clock="11:10")
        self.assertEqual((self.now_set(), self.excess()), ({"oven": 240}, {"tray": 240}))
        self.off()
        self.heat(240, minutes_ago=5, late=True)
        self.assertEqual(self.now_set(), {"oven": 240})

    def test_a_done_preparation_said_to_be_hotter(self):
        self.begin()
        self.report(("heat-oven", HOT, 260), clock="11:00")
        self.oven("done")
        self.off(minutes_ago=5, late=True, clock="11:10")
        self.assertEqual(self.excess(), {"oven": 260})
        self.off()
        self.assertEqual(self.excess(), {})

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


class AnyOrderTest(HeatCase):
    """Statements in any order, looked at with rules that know nothing of how it is done."""

    RATING, SEEDS = 230, 6

    def test_any_order(self):
        for seed in range(self.SEEDS):
            with self.subTest(seed=seed):
                self.walk(random.Random(seed))
                self.tell("abandoned")

    def walk(self, chance):
        self.begin("10:00")
        self.minute, self.heats, self.log, self.current = 0, [], [], 0
        self.set_back, seen = False, self.see()
        for _ in range(14):
            before = self.excess(seen)
            self.log.append(None)
            harmless = self.anything(chance)
            seen = self.see()
            if harmless:  # late, or of a step still to come: it cannot say that heat is gone
                self.assertLessEqual(set(before), set(self.excess(seen)), self.log)
            self.check(seen)

    def anything(self, chance):
        self.minute += chance.randint(0, 6)
        clock = f"{10 + self.minute // 60}:{self.minute % 60:02}"
        self.at(clock)
        if chance.random() < 0.05:
            self.minute, self.set_back = max(0, self.minute - 30), True
        kind = chance.choice(("heat", "heat", "heat", "off", "late", "late", "step", "later",
                              "approve", "next", "back"))
        degrees, name = chance.choice((200, 220, 235, 240, 260)), chance.choice(("oven", "tray"))
        self.log[-1] = (clock, kind, name, degrees)
        said = {}
        if chance.random() < 0.5 and not self.set_back:
            said = {"occurred_at": self.time(clock), "time_precision": "exact"}
        if kind in ("heat", "off", "late"):
            heat = {"equipment": name, "temperature_c": degrees}
            if kind == "off":
                heat = {"equipment": name, "off": True}
            time = self.minute if said else None
            if kind == "late":
                time = max(0, self.minute - chance.randint(0, 12))
                said = {"occurred_at": self.time(f"{10 + time // 60}:{time % 60:02}"),
                        "time_precision": "exact", "late": True}
            self.log[-1] += (time,)
            self.tell("deviation_reported", data={"statement": "x", "heat": heat}, **said)
            # Gone is a heat that something newer was said about for certain.
            late = kind == "late"
            known = [h for h in self.heats if h[0] == name]
            self.heats = [h for h in self.heats if h[0] != name or late and (
                h[2] is None or time <= h[2] + 2)]
            if not late or not any(h[2] is not None and h[2] > time + 2 for h in known):
                self.heats.append((name, 0 if kind == "off" else degrees, time))
            return late and bool(known) and max(known, key=lambda h: h[1])[2] is None
        step_id = STEPS[self.current]
        if kind == "step" and self.current >= 3:
            self.report((step_id, HOT, degrees))
        elif kind == "later" and self.current < 4:
            self.report((chance.choice(STEPS[max(3, self.current + 1):]), HOT, degrees))
            return "later" not in [entry[1] for entry in self.log[:-1]]  # or it replaces that
        elif kind == "approve" and self.current >= 3:
            self.agree((step_id, HOT, 215))
            self.heats = []
        elif kind == "next" and self.current < 4:
            self.done_sometime(step_id)
            self.current += 1
        elif kind == "back" and self.current in (1, 2, 3):
            self.current -= 1
            self.tell("step_reopened", STEPS[self.current], data={"reason": "x"})
        return False

    def check(self, seen):
        hot = [h for h in self.heats if h[1] > self.RATING]
        if hot:
            self.assertIn("tray", self.excess(seen), (self.log, self.heats))
        step, live = seen["current_step"], [
            h["temperature_c"] for h in seen["heat_now"] if "temperature_c" in h]
        if self.current < 3 or not live or step["settings"]["temperature_c"] >= max(live):
            return
        # Shown lower than something is set: the last word must have been about the step.
        words = [entry[1] for entry in self.log if entry[1] in ("heat", "step", "approve")]
        self.assertIn(words[-1], ("step", "approve"), self.log)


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
