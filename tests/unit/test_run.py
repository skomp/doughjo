import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from doughjo import plan, run, state, status, workspace
from tests.unit.test_plan import PlanCase
from tests.unit.test_workspace import BOIL, NO_BAKE, files, unknown

DONE = {"basis": "user_confirmed"}
STEPS = ("prepare", "prove", "boil", "bake", "cool")
JPEG = b"\xff\xd8\xff\xe0" + b"picture" * 10


class RunCase(PlanCase):
    """A workspace in Berlin whose clock stands still until ``at`` moves it."""

    DAY = "2026-12-30"

    def setUp(self):
        self.clock = f"{self.DAY}T10:00:00+01:00"
        patch = mock.patch.object(workspace.Workspace, "now", lambda ws: self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        super().setUp()
        self.kitchen()

    def make_workspace(self, name, **kwargs):
        return super().make_workspace(name, **{"timezone": "Europe/Berlin", **kwargs})

    def time(self, clock):
        return f"{self.DAY}T{clock}:00+01:00"

    def at(self, clock):
        self.clock = self.time(clock)

    def approved(self, overrides=None, recipe="baseline"):
        made = plan.create(self.ws, recipe, overrides=overrides)
        self.approve(made)
        return made

    def begin(self, clock="10:00", overrides=None, **given):
        made = self.approved(overrides)
        self.at(clock)
        self.id = run.start(self.ws, made["id"], 1, **(given or {"occurred_at": "now"}))["run_id"]
        return made

    def tell(self, kind, step_id=None, clock=None, data=None, **more):
        if clock is not None:
            self.at(clock)
        event = {"type": kind, "data": data or {}, **more}
        if step_id is not None:
            event["step_id"] = step_id
        return run.append(self.ws, self.id, event)

    def done(self, step_id, clock=None, **more):
        """``step_id`` is done now, unless ``more`` says when."""
        return self.tell("step_completed", step_id, clock, DONE,
                         **(more or {"occurred_at": "now"}))

    def done_sometime(self, step_id, clock=None):
        return self.tell("step_completed", step_id, clock, DONE)

    def see(self, clock=None, **kwargs):
        if clock is not None:
            self.at(clock)
        return status.status(self.ws, **kwargs)

    def state(self):
        return run.load(self.ws, self.id).state

    def codes(self, answer):
        return [w["code"] for w in answer["warnings"]]

    def journal(self):
        return self.ws.root / "runs" / self.id / "events.jsonl"

    def assertRefused(self, code, *args, words=(), **kwargs):
        """``tell`` is refused, and nothing on the disk has changed."""
        before = files(self.ws.root)
        error = self.assertCode(code, self.tell, *args, **kwargs)
        for word in words:
            self.assertIn(word, error.message)
        self.assertEqual(files(self.ws.root), before)
        return error


class StartTest(RunCase):
    def test_a_run_holds_its_plan_and_first_event(self):
        made = self.begin()
        self.assertEqual(self.id, "2026-12-30-1")
        directory = self.ws.root / "runs" / self.id
        self.assertEqual(json.loads((directory / "plan.json").read_text()), made)
        first, = [json.loads(line) for line in self.journal().read_text().splitlines()]
        self.assertEqual(
            {k: first[k] for k in ("seq", "type", "step_id", "recorded_at", "occurred_at",
                                   "time_precision", "time_given")},
            {"seq": 1, "type": "run_started", "step_id": "prepare",
             "recorded_at": self.time("10:00"), "occurred_at": self.time("10:00"),
             "time_precision": "exact", "time_given": "now"})
        self.assertEqual(first["data"]["approval"]["statement"], "yes, bake it")
        self.assertEqual([p.name for p in (self.ws.root / "runs").iterdir()], [self.id])

    def test_without_a_time_the_start_is_unknown(self):
        made = self.approved()
        run.start(self.ws, made["id"], 1)
        seen = self.see("10:20")
        self.assertEqual(seen["started"], {"at": None, "time_precision": "unknown"})
        self.assertEqual(seen["elapsed"], {
            "minutes": None, "precision": "unknown", "since": None, "at_most": None,
            "reason": "it is not known when the run started"})

    def test_starting_twice_keeps_the_first_start(self):
        made = self.begin()
        before = files(self.ws.root)
        self.at("10:35")
        again = run.start(self.ws, made["id"], 1, occurred_at="now")
        self.assertEqual((again["run_id"], again["created"]), (self.id, False))
        self.assertEqual(files(self.ws.root), before)
        self.assertEqual(self.see()["elapsed"]["minutes"], 35.0)

    def test_one_unfinished_run_at_a_time(self):
        self.begin()
        other = self.approved()
        error = self.assertCode("conflict", run.start, self.ws, other["id"], 1)
        self.assertIn(self.id, error.message)
        self.tell("abandoned")
        self.assertEqual(run.start(self.ws, other["id"], 1)["run_id"], "2026-12-30-2")

    def test_a_repeated_event_id_after_the_end_starts_nothing(self):
        made = self.begin(event_id="first", occurred_at="now")
        self.tell("abandoned")
        self.assertFalse(run.start(self.ws, made["id"], 1, event_id="first")["created"])
        self.assertTrue(run.start(self.ws, made["id"], 1, event_id="second")["created"])
        self.assertEqual(self.see()["run_id"], "2026-12-30-2")
        other = self.approved()
        self.assertCode("conflict", run.start, self.ws, other["id"], 1, event_id="first")

    def test_only_an_approved_plan(self):
        made = self.create()
        self.assertCode("not_approved", run.start, self.ws, made["id"], 1)
        self.assertFalse((self.ws.root / "runs").exists())

    def test_equipment_that_changed_since_approval_stops_the_start(self):
        made = self.approved()
        self.kitchen(tray={"available": True, "max_temperature_c": 200})
        error = self.assertCode("illegal_transition", run.start, self.ws, made["id"], 1)
        self.assertEqual(error.details[0]["values"],
                         {"item": "tray", "rating": 200, "temperature": 220})
        self.assertFalse((self.ws.root / "runs").exists())

    def test_ids_count_up_beyond_nine(self):
        made = self.approved()
        for number in range(1, 12):
            self.id = run.start(self.ws, made["id"], 1)["run_id"]
            self.assertEqual(self.id, f"2026-12-30-{number}")
            self.tell("abandoned")
        self.assertEqual(self.see()["run_id"], "2026-12-30-11")

    def test_what_a_cut_off_start_left_is_removed(self):
        made = self.approved()
        self.ws.directory("runs/.new-abc")
        run.start(self.ws, made["id"], 1)
        self.assertEqual([p.name for p in (self.ws.root / "runs").iterdir()], ["2026-12-30-1"])


class TimeTest(RunCase):
    def setUp(self):
        super().setUp()
        self.begin()

    def last(self):
        return run.load(self.ws, self.id).records[-1]

    def test_the_forms_of_a_time(self):
        self.at("10:30")
        for given, at, precision in (
            ({"occurred_at": self.time("10:05"), "time_precision": "exact"}, "10:05", "exact"),
            ({"occurred_at": "2026-12-30T09:06:00+00:00", "time_precision": "approximate"},
             None, "approximate"),
            ({"minutes_ago": 20}, "10:10", "approximate"),
            ({}, None, "unknown"),
            ({"occurred_at": None}, None, "unknown"),
            ({"occurred_at": "now"}, "10:30", "exact"),
        ):
            with self.subTest(given=given):
                self.tell("observation", data={"kind": "look"}, **given)
                last = self.last()
                expected = self.time(at) if at else (
                    "2026-12-30T09:06:00+00:00" if precision == "approximate" else None)
                self.assertEqual((last["occurred_at"], last["time_precision"]),
                                 (expected, precision))
                self.assertEqual(last["recorded_at"], self.time("10:30"))

    def test_forms_that_are_refused(self):
        self.at("10:30")
        for given in ({"occurred_at": "2026-12-30T10:05:00", "time_precision": "exact"},
                      {"occurred_at": self.time("10:05")},
                      {"occurred_at": self.time("10:05"), "time_precision": "unknown"},
                      {"occurred_at": "now", "minutes_ago": 1}, {"time_precision": "exact"},
                      {"occurred_at": "now", "time_precision": "approximate"},
                      {"minutes_ago": -1}, {"minutes_ago": "5"}, {"minutes_ago": True},
                      {"minutes_ago": 10**12}, {"minutes_ago": 5, "time_precision": "exact"},
                      {"occurred_at": 5, "time_precision": "exact"}, {"late": True},
                      {"late": 1, "occurred_at": "now"}, {"recorded_at": self.time("10:05")},
                      {"seq": 4}):
            with self.subTest(given=given):
                self.assertRefused("invalid", "observation", data={"kind": "look"}, **given)

    def test_a_time_in_the_future(self):
        self.at("10:30")
        ahead = {"time_precision": "exact"}
        self.assertRefused("invalid", "step_completed", "prepare", data=DONE,
                           occurred_at=self.time("10:33"), words=("future", "10:30"), **ahead)
        self.done("prepare", occurred_at=self.time("10:32"), **ahead)
        self.assertEqual(self.see()["elapsed"]["minutes"], 0)
        self.assertEqual(self.see("10:40")["elapsed"]["minutes"], 8.0)

    def test_a_time_before_the_last_known_one_names_both(self):
        self.done("prepare", "10:15")
        early = {"occurred_at": self.time("10:10"), "time_precision": "exact"}
        self.at("10:20")
        self.assertRefused("invalid", "step_completed", "prove", data=DONE, **early,
                           words=(self.time("10:10"), self.time("10:15")))
        self.assertRefused("invalid", "observation", data={"kind": "look"}, **early,
                           words=(self.time("10:10"), self.time("10:15"), '"late": true'))

    def test_a_late_record_changes_no_time(self):
        self.done("prepare", "10:15")
        self.at("10:20")
        before = self.see()["elapsed"]
        for given in ({"kind": "look"}, {"kind": "mass", "value": 800}):
            self.tell("observation", data=given, minutes_ago=15, late=True)
        self.tell("preparation_started", data={"preparation_id": "heat-oven"}, late=True,
                  occurred_at=self.time("10:02"), time_precision="exact")
        self.assertEqual(self.see()["elapsed"], before)
        self.assertTrue(self.last()["late"])
        oven = next(p for p in self.see()["preparations_outstanding"] if p["id"] == "heat-oven")
        self.assertEqual((oven["elapsed"]["minutes"], oven["ready_at_earliest"]),
                         (18.0, None))
        # What follows is still held against the last known time, not the late one.
        self.assertRefused("invalid", "observation", data={"kind": "look"}, minutes_ago=10)
        self.assertRefused("invalid", "step_completed", "prove", data=DONE, minutes_ago=10,
                           late=True, words=("reconciled",))

    def test_a_clock_that_was_set_back_refuses_nothing(self):
        self.done("prepare", "10:30")
        self.at("07:00")
        told = self.tell("preparation_started", occurred_at="now",
                         data={"preparation_id": "heat-water"})
        self.assertEqual(self.codes(told), ["clock_behind"])
        self.assertEqual((self.last()["occurred_at"], self.last()["time_given"]), (None, "now"))
        self.assertEqual(self.last()["recorded_at"], self.time("07:00"))

    def test_with_a_clock_set_back_no_time_is_worked_out(self):
        self.done("prepare", "10:30")
        seen = self.see("10:20")
        self.assertIsNone(seen["elapsed"]["minutes"])
        self.assertIn("clock", seen["elapsed"]["reason"])
        self.assertEqual(self.codes(seen), ["clock_behind"])
        # What the person reads off a clock of their own is believed.
        told = self.done("prove", occurred_at=self.time("11:10"), time_precision="exact")
        self.assertEqual(self.codes(told), ["clock_behind"])
        self.assertEqual(self.last()["occurred_at"], self.time("11:10"))

    def test_a_clock_moments_behind_is_the_same_time(self):
        self.done("prepare", "10:30")
        self.clock = f"{self.DAY}T10:29:30+01:00"
        told = self.done("prove")
        self.assertEqual(self.codes(told), ["clock_behind"])
        self.assertEqual((self.last()["occurred_at"], self.last()["time_precision"]),
                         (self.time("10:30"), "approximate"))
        self.assertEqual(self.see("10:31")["elapsed"]["minutes"], 1.0)


class ElapsedTest(RunCase):
    def test_from_the_end_of_the_step_before(self):
        self.begin()
        self.assertEqual(self.see("10:12")["elapsed"], {
            "minutes": 12.0, "precision": "exact", "since": self.time("10:00"),
            "reason": None, "at_most": None})
        self.at("10:20")
        self.done("prepare", minutes_ago=5)
        self.assertEqual(self.see("10:50")["elapsed"], {
            "minutes": 35.0, "precision": "approximate", "since": self.time("10:15"),
            "reason": None, "at_most": None})

    def test_an_unknown_end_gives_a_bound_that_is_not_the_value(self):
        self.begin()
        self.done("prepare", "10:15")
        # Seen at 10:40, but the end of the step may have been before that.
        self.tell("observation", clock="10:40", data={"kind": "look"}, occurred_at="now")
        self.done_sometime("prove", "10:45")
        seen = self.see("10:50")
        self.assertEqual(seen["elapsed"], {
            "minutes": None, "precision": "unknown", "since": None,
            "reason": "it is not known when the step before, 'prove', ended",
            "at_most": {"minutes": 35.0, "precision": "exact", "since": self.time("10:15")}})
        self.assertEqual(seen["previous_step"]["time_precision"], "unknown")

    def test_a_pause_does_not_stop_the_time(self):
        self.begin()
        self.done("prepare", "10:10")
        self.tell("paused", clock="10:15")
        self.assertEqual(self.see()["status"], "paused")
        self.assertRefused("illegal_transition", "paused")
        self.assertEqual(self.see("10:50")["elapsed"]["minutes"], 40.0)
        self.tell("resumed", clock="10:50")
        self.assertRefused("illegal_transition", "resumed")
        seen = self.see()
        self.assertEqual((seen["status"], seen["elapsed"]["minutes"]), ("active", 40.0))

    def test_an_observation_leaves_step_and_time_alone(self):
        self.begin()
        self.done("prepare", "10:10")
        before = self.see("10:30")
        self.tell("observation", data={"kind": "look", "note": "grown"}, occurred_at="now")
        after = self.see()
        for key in ("current_step", "step_number", "elapsed", "next_step", "status"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(after["state_version"], before["state_version"] + 1)


class TransitionTest(RunCase):
    def setUp(self):
        super().setUp()
        self.begin()

    def test_only_the_current_step_can_be_completed(self):
        self.assertRefused("illegal_transition", "step_completed", "boil", data=DONE,
                           words=("'prepare'", "'boil'", "reconciled"))
        self.done("prepare")
        self.assertRefused("illegal_transition", "step_completed", "prepare", data=DONE,
                           words=("'prove'", "correction"))
        self.assertRefused("invalid", "step_completed", data=DONE)
        self.assertRefused("invalid", "step_completed", "nope", data=DONE)

    def test_the_basis_is_said(self):
        for data in ({}, {"basis": "timer"}, {"basis": None}):
            self.assertRefused("invalid", "step_completed", "prepare", data=data)

    def test_skipping(self):
        self.assertRefused("illegal_transition", "step_skipped", "prepare", words=("reason",))
        self.assertRefused("illegal_transition", "step_skipped", "cool")
        self.tell("step_skipped", "prepare", data={"reason": "done yesterday"})
        self.assertEqual(self.state()["steps"]["prepare"],
                         {"status": "skipped", "reason": "done yesterday",
                          "ended": {"occurred_at": None, "time_precision": "unknown"}})
        for step_id in ("prove", "boil", "bake"):
            self.done(step_id)
        self.tell("step_skipped", "cool")  # optional
        self.assertIsNone(self.see()["current_step"])

    def test_reconciled_across_three_steps_leaves_their_times_unknown(self):
        self.tell("reconciled", "bake", "11:20", {"reason": "it is in the oven already"})
        nobody_knows = {"occurred_at": None, "time_precision": "unknown"}
        steps = self.state()["steps"]
        for step_id in STEPS[:3]:
            self.assertEqual(steps[step_id], {"status": "completed", "basis": "reconciled",
                                              "ended": nobody_knows})
        seen = self.see("11:25")
        self.assertEqual((seen["current_step"]["id"], seen["step_number"]), ("bake", 4))
        self.assertIsNone(seen["elapsed"]["minutes"])
        self.assertEqual(seen["elapsed"]["at_most"]["minutes"], 85.0)
        # The oven is hot, whoever switched it on: that is asked, not told to do.
        self.assertEqual((seen["preparations_due_now"], seen["preparations_outstanding"]),
                         ([], []))
        self.assertEqual([w["values"]["preparation_id"] for w in seen["warnings"]],
                         ["heat-water", "heat-oven"])

    def test_reconciled_with_the_times_that_are_known(self):
        self.tell("observation", clock="10:50", data={"kind": "look"}, occurred_at="now")
        self.at("11:00")
        self.tell("reconciled", "bake", data={
            "reason": "in the oven", "times": {"prepare": {
                "occurred_at": self.time("10:12"), "time_precision": "exact"}}},
            minutes_ago=15)  # before the observation, which is allowed here
        steps = self.state()["steps"]
        self.assertEqual([steps[s]["ended"]["occurred_at"] for s in STEPS[:3]],
                         [self.time("10:12"), None, self.time("10:45")])
        self.assertEqual(self.see("11:05")["elapsed"], {
            "minutes": 20.0, "precision": "approximate", "since": self.time("10:45"),
            "reason": None, "at_most": None})

    def test_reconciled_is_checked(self):
        self.done("prepare", "10:10")
        self.at("10:30")
        why = {"reason": "further on"}
        first = {"boil": {"minutes_ago": 5}}
        self.assertRefused("illegal_transition", "reconciled", "prepare", data=why,
                           words=("correction",))
        self.assertRefused("illegal_transition", "reconciled", "prove", data=why)
        self.assertRefused("invalid", "reconciled", "bake")
        self.assertRefused("invalid", "reconciled", data=why)
        for times in ({"prepare": {"minutes_ago": 5}}, {"bake": {"minutes_ago": 5}}, [],
                      {"boil": {"minutes_ago": 5, "why": 1}}, {"boil": 5},
                      {"prove": {"minutes_ago": 5}, "boil": {"minutes_ago": 9}},
                      {"boil": {"occurred_at": self.time("10:40"), "time_precision": "exact"}}):
            with self.subTest(times=times):
                self.assertRefused("invalid", "reconciled", "bake", data={**why, "times": times})
        self.assertRefused("invalid", "reconciled", "bake", data={**why, "times": first},
                           minutes_ago=5)

    def test_finishing_needs_every_step_to_be_over(self):
        self.assertRefused("illegal_transition", "finished", words=("5 step(s)", "'prepare'"))
        for step_id in STEPS:
            self.assertFalse(self.see()["can_finish"])
            self.done(step_id)
        seen = self.see()
        self.assertEqual((seen["can_finish"], seen["step_number"], seen["elapsed"]["reason"]),
                         (True, 5, "no step is current"))
        self.assertRefused("illegal_transition", "step_completed", "cool", data=DONE)
        self.tell("finished", occurred_at="now")
        self.assertEqual(self.see()["status"], "finished")
        for kind in ("paused", "finished", "abandoned"):
            self.assertRefused("illegal_transition", kind, words=("finished",))

    def test_abandoning_is_possible_at_any_time(self):
        self.tell("paused")
        self.tell("abandoned", data={"reason": "no time left"}, clock="10:30")
        seen = self.see("10:40")
        self.assertEqual((seen["status"], seen["current_step"], seen["elapsed"]["minutes"]),
                         ("abandoned", None, None))

    def test_faulty_events(self):
        for event in (5, {}, {"type": "nope"}, {"type": ["paused"]},
                      {"type": "paused", "data": []}, {"type": "paused", "data": {"why": "x"}},
                      {"type": "paused", "extra": 1}, {"type": "paused", "id": "A b"},
                      {"type": "preparation_done", "data": {"preparation_id": "nope"}},
                      {"type": "preparation_done", "data": {"preparation_id": ["x"]}},
                      {"type": "preparation_done"}, {"type": "observation"},
                      {"type": "observation", "data": {"kind": " "}},
                      {"type": "observation", "data": {"kind": "x", "value": [1]}},
                      {"type": "observation", "data": {"kind": "x", "attachment": {}}},
                      {"type": "observation", "data": {"kind": "correction"}},
                      {"type": "observation", "data": {"kind": "x", "note": "y" * 70_000}},
                      []):
            with self.subTest(event=str(event)[:80]):
                before = files(self.ws.root)
                self.assertCode("invalid", run.append, self.ws, self.id, event)
                self.assertEqual(files(self.ws.root), before)
        self.assertRefused("illegal_transition", "run_started", words=("run start",))
        self.assertRefused("not_found", "observation",
                           data={"kind": "correction", "note": "x", "corrects": "nope"})


class RepeatTest(RunCase):
    def setUp(self):
        super().setUp()
        self.begin()

    def test_a_repeated_id_with_the_same_content_has_no_effect(self):
        event = {"id": "one", "type": "step_completed", "step_id": "prepare", "data": DONE,
                 "occurred_at": "now"}
        self.at("10:10")
        first = run.append(self.ws, self.id, event, 1)
        before = files(self.ws.root)
        self.at("10:12")
        # Neither the clock nor the version of the first time stands in the way.
        again = run.append(self.ws, self.id, event, 1)
        self.assertEqual(again["recorded"], first["recorded"])
        self.assertEqual(again["state_version"], 2)
        self.assertEqual(files(self.ws.root), before)
        for change in ({"occurred_at": None}, {"minutes_ago": 2, "occurred_at": None},
                       {"data": {"basis": "user_reported"}}, {"step_id": "prove"},
                       {"type": "step_skipped", "data": {}}):
            with self.subTest(change=change):
                self.assertCode("conflict", run.append, self.ws, self.id, {**event, **change})
        self.assertEqual(files(self.ws.root), before)

    def test_repeats_of_every_form_of_time(self):
        self.at("10:10")
        told = {"id": "back", "type": "reconciled", "step_id": "boil", "minutes_ago": 3, "data": {
            "reason": "x", "times": {"prepare": {"minutes_ago": 9}}}}
        run.append(self.ws, self.id, told)
        seen = {"id": "m", "type": "observation", "minutes_ago": 2.0, "data": {
            "kind": "water_temperature", "value": 95}}
        run.append(self.ws, self.id, seen)
        self.at("10:11")
        self.assertEqual(run.append(self.ws, self.id, [told, {**seen, "minutes_ago": 2}])[
            "state_version"], 3)
        self.assertCode("conflict", run.append, self.ws, self.id, {**seen, "minutes_ago": 3})

    def test_changes_take_the_lock_of_the_workspace(self):
        with mock.patch("doughjo.workspace.LOCK_TIMEOUT", 0.1), self.ws.lock():
            self.assertRefused("conflict", "paused")
            self.assertCode("conflict", run.start, self.ws, "plan-x", 1)
            self.assertCode("conflict", run.rebuild, self.ws, self.id)

    def test_another_version_is_a_conflict(self):
        self.tell("paused")
        self.assertCode("conflict", run.append, self.ws, self.id, {"type": "resumed"}, 1)
        self.assertEqual(run.append(self.ws, self.id, {"type": "resumed"}, 2)["state_version"], 3)

    def test_a_list_is_recorded_completely_or_not_at_all(self):
        before = files(self.ws.root)
        good = {"type": "step_completed", "step_id": "prepare", "data": DONE}
        error = self.assertCode("illegal_transition", run.append, self.ws, self.id, [good, good])
        self.assertIn("event 2 of 2", error.message)
        self.assertEqual(files(self.ws.root), before)
        told = run.append(self.ws, self.id, [good, {**good, "step_id": "prove"}])
        self.assertEqual(([r["seq"] for r in told["recorded"]], told["state_version"]),
                         ([2, 3], 3))
        self.assertEqual(self.see()["current_step"]["id"], "boil")
        same = {"id": "twice", "type": "paused"}
        self.assertEqual(run.append(self.ws, self.id, [same, same])["state_version"], 4)


class ObservationTest(RunCase):
    def setUp(self):
        super().setUp()
        self.begin()

    def test_a_measurement_has_its_unit_and_range(self):
        self.tell("observation", data={"kind": "water_temperature", "value": 98.5})
        told = self.tell("observation", data={"kind": "water_temperature", "value": 130,
                                              "unit": "C"})
        self.assertEqual(told["warnings"][0]["values"], {
            "kind": "water_temperature", "value": 130, "minimum": 0, "maximum": 110})
        self.tell("observation", data={"kind": "mass", "value": unknown("not_measured")})
        seen = self.see()["recent_observations"]
        self.assertEqual([(o["value"], o["unit"], o.get("out_of_range")) for o in seen],
                         [(98.5, "C", None), (130, "C", True),
                          (unknown("not_measured"), "g", None)])
        for data in ({"kind": "mass", "value": "much"}, {"kind": "mass"},
                     {"kind": "mass", "value": None}, {"kind": "mass", "value": True},
                     {"kind": "water_temperature", "value": 200, "unit": "F"}):
            with self.subTest(data=data):
                self.assertRefused("invalid", "observation", data=data)

    def test_a_value_of_a_kind_that_the_plan_does_not_have(self):
        kinds = [{"kind": "mass", "unit": "g"}, {"kind": "water_temperature", "unit": "C"}]

        def check():
            for data in ({"kind": "weight", "value": 640}, {"kind": "Mass", "value": "a lot"}):
                told = self.tell("observation", data=data)
                said, = told["warnings"]
                self.assertEqual((said["code"], said["values"]), (
                    "kind_not_in_plan", {"kind": data["kind"], "kinds": kinds}))
                self.assertIn(f"{data['kind']!r}", said["message"])
                self.assertIn("mass, water_temperature", said["message"])
                kept = run.load(self.ws, self.id).records[-1]["data"]
                self.assertEqual(kept, data)
            for data in ({"kind": "weight", "note": "640 g"}, {"kind": "mass", "value": 640},
                         {"kind": "weight", "value": unknown("not_measured")},
                         {"kind": "correction", "note": "it was 640", "value": 640}):
                self.assertEqual(self.tell("observation", data=data)["warnings"], [], data)
        check()
        for step_id in STEPS:
            self.done(step_id)
        self.tell("finished")
        check()

    def test_free_text_stays_as_it_was_written(self):
        note = 'zäh wie "Gummi"\n# nein \u2028 🥖'
        self.tell("observation", data={"kind": "Kruste & Krume", "note": note, "value": False})
        seen, = self.see()["recent_observations"]
        self.assertEqual((seen["kind"], seen["note"], seen["value"], seen["step_id"]),
                         ("Kruste & Krume", note, False, "prepare"))

    def test_the_last_five_are_shown_and_long_ones_cut(self):
        for number in range(7):
            self.tell("observation", data={"kind": "look", "note": f"{number}" * 400})
        seen = self.see()["recent_observations"]
        self.assertEqual([o["note"][0] for o in seen], list("23456"))
        self.assertEqual({len(o["note"]) for o in seen}, {status.MAX_NOTE})
        self.assertEqual(len(self.see(full=True)["events"][-1]["data"]["note"]), 400)

    def test_a_correction_names_the_record_it_corrects(self):
        first = self.tell("observation", data={"kind": "mass", "value": 80})["recorded"][0]["id"]
        self.tell("observation", data={"kind": "correction", "corrects": first,
                                       "note": "it was 800"})
        self.assertEqual(self.see()["recent_observations"][-1]["corrects"], first)


class PreparationTest(RunCase):
    # The water is heated from "prove" on, here ten minutes into it, and the oven at once.
    LATER = {"step_overrides": {"heat-water": {
        "start_at": {"step": "prove", "offset_minutes": 10}}}}

    def ids(self, entries):
        return [entry["id"] for entry in entries]

    def test_due_once_the_step_and_the_minute_are_reached(self):
        self.begin(overrides=self.LATER)
        seen = self.see("10:05")
        self.assertEqual(self.ids(seen["preparations_due_now"]), ["heat-oven"])
        self.assertEqual(seen["preparations_due_now"][0], {
            "id": "heat-oven", "title": "Heat the oven", "duration_minutes": 30,
            "settings": {"temperature_c": 220}, "settings_in_words": {
                "temperature_c": {"title": "Temperature", "value": 220, "unit": "C"}},
            "equipment": ["oven"], "before_step": {"id": "bake", "title": "Bake"}})
        self.assertEqual(seen["preparations_outstanding"], [{
            "id": "heat-water", "title": "Heat the water", "status": "not_started",
            "ready_in_minutes": None,
            "before_step": {"id": "boil", "title": "Boil"}, "duration_minutes": 15,
            "starts_with": {"id": "prove", "title": "Prove"}, "offset_minutes": 10}])
        self.done("prepare", "10:12")
        waiting, = self.see("10:16")["preparations_outstanding"]
        self.assertEqual((waiting["id"], waiting["due_in_minutes"]), ("heat-water", 6.0))
        self.assertEqual(self.ids(self.see("10:21")["preparations_due_now"]), ["heat-oven"])
        self.assertEqual(self.ids(self.see("10:22")["preparations_due_now"]),
                         ["heat-water", "heat-oven"])

    def test_with_an_unknown_time_it_is_outstanding_with_the_reason(self):
        self.begin(overrides=self.LATER)
        self.done_sometime("prepare")
        seen = self.see("10:40")
        self.assertEqual(self.ids(seen["preparations_due_now"]), ["heat-oven"])
        waiting, = seen["preparations_outstanding"]
        self.assertIsNone(waiting["due_in_minutes"])
        self.assertIn("not known when the step before", waiting["reason"])
        # Once the step is over, it is due whatever the time was.
        self.done_sometime("prove")
        seen = self.see()
        self.assertEqual(self.ids(seen["preparations_due_now"]), ["heat-water", "heat-oven"])
        self.assertEqual([(w["code"], w["values"]["preparation_id"]) for w in seen["warnings"]],
                         [("preparation_not_recorded", "heat-water")])

    def test_one_under_way_shows_when_it_is_ready(self):
        self.begin()
        self.tell("preparation_started", data={"preparation_id": "heat-oven"}, clock="10:05",
                  occurred_at="now")
        oven = self.see("10:20")["preparations_outstanding"][1]
        self.assertEqual(oven["id"], "heat-oven")
        self.assertEqual((oven["status"], oven["elapsed"]["minutes"], oven["ready_at_earliest"],
                          oven["ready_in_minutes"]), ("started", 15.0, self.time("10:35"), 15.0))
        self.assertEqual(self.see("10:50")["preparations_outstanding"][1]["ready_in_minutes"], 0)
        self.tell("preparation_done", data={"preparation_id": "heat-oven"})
        self.assertEqual(self.ids(self.see()["preparations_outstanding"]), ["heat-water"])
        # Switched off by mistake: the last word counts.
        self.tell("preparation_started", data={"preparation_id": "heat-oven"})
        oven = self.see()["preparations_outstanding"][1]
        self.assertEqual((oven["ready_at_earliest"], oven["elapsed"]["reason"]),
                         (None, "start time is unknown"))

    def test_one_that_was_never_recorded_is_a_warning_and_no_obstacle(self):
        self.begin()
        for step_id in STEPS[:3]:
            self.done(step_id)
        seen = self.see()
        self.assertEqual([w["values"] for w in seen["warnings"]], [
            {"preparation_id": "heat-water", "step": "boil", "status": "open"},
            {"preparation_id": "heat-oven", "step": "bake", "status": "open"}])
        self.assertEqual(self.ids(seen["preparations_due_now"]), ["heat-oven"])
        self.done("bake")
        self.assertEqual(self.see()["preparations_due_now"], [])


class DeviationTest(RunCase):
    def propose(self, *changes, **more):
        data = {"reason": "to try", "changes": [
            {"step_id": s, "field": f, "to": to} for s, f, to in changes]}
        return self.tell("deviation_proposed", data=data, **more)

    def agree(self, proposed):
        return self.tell("deviation_approved", data={
            "proposal_id": proposed["recorded"][0]["id"], "statement": "yes"})

    def test_only_approval_changes_a_step(self):
        made = self.begin()
        proposed = self.propose(("bake", "settings.temperature_c", 230),
                                ("prepare", "instruction", "Slowly."),
                                ("prove", "duration_minutes", {"min": 40, "max": 50}))
        seen = self.see()
        self.assertEqual(seen["open_deviations"], [{
            "id": proposed["recorded"][0]["id"], "reason": "to try", "changes": [
                {"step_id": "bake", "field": "settings.temperature_c", "from": 220, "to": 230,
                 "in_words": {"title": "Temperature", "from": 220, "to": 230, "unit": "C"}},
                {"step_id": "prepare", "field": "instruction", "from": "Put the parts together.",
                 "to": "Slowly."},
                {"step_id": "prove", "field": "duration_minutes",
                 "from": {"min": 30, "max": 60, "earliest": 25},
                 "to": {"min": 40, "max": 50}}]}])
        self.assertEqual(seen["current_step"]["instruction"], "Put the parts together.")
        self.agree(proposed)
        seen = self.see()
        self.assertEqual((seen["open_deviations"], seen["current_step"]["instruction"]),
                         ([], "Slowly."))
        self.assertEqual(seen["current_step"]["changed"], [{
            "field": "instruction", "from": "Put the parts together.", "to": "Slowly.",
            "by": "approved"}])
        self.assertEqual(seen["next_step"]["duration_minutes"],
                         {"earliest": 40, "min": 40, "max": 50})
        for step_id in STEPS[:3]:
            self.done(step_id)
        self.assertEqual(self.see()["current_step"]["settings"],
                         {"temperature_c": 230, "mode": "top-bottom"})
        stored = json.loads((self.ws.root / "runs" / self.id / "plan.json").read_text())
        self.assertEqual(stored, made)

    def test_an_answer_needs_an_open_proposal_and_words(self):
        self.begin()
        first = self.propose(("bake", "settings.temperature_c", 230))["recorded"][0]["id"]
        for statement in ({}, {"statement": " "}):
            self.assertRefused("invalid", "deviation_approved",
                               data={"proposal_id": first, **statement})
        self.assertRefused("not_found", "deviation_approved",
                           data={"proposal_id": "nope", "statement": "yes"})
        self.tell("deviation_rejected", data={"proposal_id": first, "statement": "no"})
        self.assertEqual(self.see()["open_deviations"], [])
        self.assertRefused("illegal_transition", "deviation_approved",
                           data={"proposal_id": first, "statement": "yes"}, words=("rejected",))

    def test_a_step_that_is_over_is_not_changed(self):
        self.begin()
        proposed = self.propose(("prepare", "instruction", "x"))
        self.done("prepare")
        change = {"step_id": "prepare", "field": "instruction", "to": "x"}
        self.assertRefused("illegal_transition", "deviation_proposed",
                           data={"reason": "x", "changes": [change]}, words=("deviation_reported",))
        self.assertRefused("illegal_transition", "deviation_approved", data={
            "proposal_id": proposed["recorded"][0]["id"], "statement": "yes"})
        self.assertEqual(len(self.see()["open_deviations"]), 1)
        self.tell("preparation_done", data={"preparation_id": "heat-water"})
        self.assertRefused("illegal_transition", "deviation_proposed", data={
            "reason": "x", "changes": [{**change, "step_id": "heat-water"}]})

    def test_changes_are_checked_for_form(self):
        self.begin()
        good = {"step_id": "bake", "field": "settings.temperature_c", "to": 200}
        for changes in ([], {}, [5], [{**good, "from": 1}], [{**good, "step_id": "nope"}],
                        [{**good, "field": "equipment"}], [{**good, "to": "hot"}],
                        [{**good, "field": "settings.Temp"}], [good, good],
                        [{**good, "field": "duration_minutes"}],
                        [{**good, "field": "duration_minutes", "to": {"min": 5, "max": 4}}],
                        [{**good, "field": "start_at", "to": {}}], [{**good, "field": 1}],
                        [{"step_id": "heat-oven", "field": "duration_minutes", "to": 0}]):
            with self.subTest(changes=changes):
                self.assertRefused("invalid", "deviation_proposed",
                                   data={"reason": "x", "changes": changes})

    def test_a_change_over_a_rating_is_not_approved(self):
        self.begin()
        proposed = self.propose(("bake", "settings.temperature_c", 260))
        self.assertEqual(set(self.codes(proposed)),
                         {"proposal_exceeds_rating", "preparation_temperature_differs"})
        error = self.assertRefused("illegal_transition", "deviation_approved", data={
            "proposal_id": proposed["recorded"][0]["id"], "statement": "yes"},
            words=("250", "260"))
        self.assertEqual({f["values"]["item"] for f in error.details}, {"oven", "tray"})
        self.assertEqual(len(self.see()["open_deviations"]), 1)
        # The rating that counts is the one the profile names now.
        self.kitchen(oven={"available": True, "max_temperature_c": 270},
                     tray={"available": True, "max_temperature_c": 270})
        self.agree(proposed)
        self.assertEqual(self.see()["open_deviations"], [])

    def test_the_time_that_has_passed_counts_for_preparations(self):
        self.begin()
        self.tell("preparation_started", clock="10:08", occurred_at="now",
                  data={"preparation_id": "heat-oven"})
        self.done("prepare", "10:10")
        shorter = ("prove", "duration_minutes", {"min": 12, "max": 20, "earliest": 12})
        # The oven went on at 10:08, so it needs until 10:38; "bake" could begin at 10:23.
        self.tell("preparation_done", data={"preparation_id": "heat-water"}, clock="10:18")
        proposed = self.propose(shorter)
        error = self.assertRefused("illegal_transition", "deviation_approved", data={
            "proposal_id": proposed["recorded"][0]["id"], "statement": "yes"})
        self.assertEqual(error.details[0]["values"], {
            "item": "heat-oven", "step": "bake", "minutes": 20, "available_minutes": 5})
        self.assertNotIn("overrides", error.message)
        # At 10:20 it still needs 18 minutes, and with 26 the step gives 16 and "boil" 1.
        self.at("10:20")
        self.assertRefused("illegal_transition", "deviation_approved", data={
            "proposal_id": proposed["recorded"][0]["id"], "statement": "yes"})
        enough = self.propose(("prove", "duration_minutes",
                               {"min": 27, "max": 40, "earliest": 27}))
        self.assertEqual(enough["warnings"], [])
        self.agree(enough)

    def test_a_change_that_helps_is_approved_though_it_does_not_help_enough(self):
        self.begin()
        self.done("prepare", "10:10")
        self.at("10:30")  # the oven is still cold and "bake" could begin at 10:36
        self.agree(self.propose(("prove", "duration_minutes", {"min": 35, "max": 60})))
        self.assertEqual(self.see()["current_step"]["earliest_due"], self.time("10:45"))

    def test_with_an_unknown_time_it_is_said_that_it_cannot_be_told(self):
        self.begin()
        self.done_sometime("prepare")
        self.agree(self.propose(("prove", "duration_minutes", {"min": 5, "max": 6})))
        proposed = self.propose(("boil", "duration_minutes", {"min": 3, "max": 6}))
        self.assertEqual(proposed["warnings"], [])

    def test_what_was_done_is_recorded_even_above_a_rating(self):
        self.begin()
        self.tell("reconciled", "bake", data={"reason": "x"})
        self.tell("preparation_done", data={"preparation_id": "heat-oven"})
        self.tell("preparation_done", data={"preparation_id": "heat-water"})
        told = self.tell("deviation_reported", data={
            "statement": "I turned it up", "heat": {"equipment": "oven", "temperature_c": 280}})
        self.assertEqual(self.codes(told), ["temperature_exceeds_rating"] * 2)
        seen = self.see()
        self.assertEqual([w["values"].get("temperature") for w in seen["warnings"]],
                         [280, 280, None])
        self.assertEqual(seen["current_step"]["settings"]["temperature_c"], 280)
        self.assertEqual(seen["current_step"]["changed"][0]["by"], "reported")
        self.assertEqual(seen["open_deviations"], [])
        self.done("bake")
        self.assertEqual(self.see()["warnings"], [])

    def test_a_report_does_not_change_a_step_still_to_come(self):
        self.begin()
        change = {"step_id": "bake", "field": "duration_minutes", "to": {"min": 5, "max": 9}}
        told = self.tell("deviation_reported", data={"statement": "it will be shorter",
                                                     "changes": [change]})
        self.assertEqual(self.codes(told), ["later_step_not_changed"])
        self.assertEqual(self.state()["changes"], [])
        self.tell("deviation_reported", data={"statement": "more water"})
        self.assertEqual([d["status"] for d in self.state()["deviations"].values()],
                         ["reported", "reported"])


class StatusTest(RunCase):
    def test_the_values_in_the_middle_of_a_run(self):
        self.begin()
        self.done("prepare", "10:12")
        seen = self.see("10:20")
        self.assertEqual({key: seen[key] for key in (
            "run_id", "status", "state_version", "language", "now", "started",
            "last_recorded_at", "phase", "step_number", "step_total", "previous_step",
            "next_step", "can_finish")}, {
                "run_id": self.id, "status": "active", "state_version": 2, "language": "en",
                "now": self.time("10:20"),
                "started": {"at": self.time("10:00"), "time_precision": "exact"},
                "last_recorded_at": self.time("10:12"),
                "phase": {"id": "proving", "title": "Proving"}, "step_number": 2,
                "step_total": 5,
                "previous_step": {"id": "prepare", "title": "Prepare", "status": "completed",
                                  "ended": self.time("10:12"), "time_precision": "exact"},
                "next_step": {"id": "boil", "title": "Boil", "phase": "Boiling",
                              "duration_minutes": {"min": 1, "max": 2, "earliest": 1},
                              "equipment": ["pot"]},
                "can_finish": False})
        self.assertEqual(seen["current_step"], {
            "id": "prove", "title": "Prove", "instruction": "Let it rest.",
            "duration_minutes": {"min": 30, "max": 60, "earliest": 25}, "passive": True,
            "optional": False, "readiness": ["It has grown."], "check_in": "How does it look?",
            "measurements": [], "earliest_due": self.time("10:37"),
            "usual_due_range": {"from": self.time("10:42"), "to": self.time("11:12")},
            "due_precision": "exact"})

    def test_the_quantities_of_the_plan(self):
        made = self.begin()
        self.assertEqual(self.see(language="de")["plan"], {
            "id": made["id"], "revision": 1, "title": "Synthetic baseline", "ingredients": [
                {"name": "Mehl", "mass_g": 500}, {"name": "Wasser", "mass_g": 290},
                {"name": "Salz", "mass_g": 10, "optional": True}],
            "pieces": {"count": 8, "target_mass_g": 95}, "assumptions": [
                {"key": "boil_seconds", "title": "Kochzeit je Stück", "value": 40, "unit": "s"}]})

    def test_an_unknown_start_has_no_due_time(self):
        self.begin()
        self.done_sometime("prepare")
        step = self.see()["current_step"]
        self.assertEqual((step["earliest_due"], step["usual_due_range"]), (None, None))

    def test_one_language(self):
        self.begin()
        self.assertEqual(self.see(language="de")["current_step"]["instruction"],
                         "Alles zusammenfügen.")
        self.assertCode("invalid", self.see, language="Deutsch!")

    def test_times_are_shown_in_the_zone_of_the_workspace(self):
        self.begin(occurred_at="2026-12-30T08:50:00+00:00", time_precision="exact")
        self.assertEqual(self.see()["started"]["at"], self.time("09:50"))

    def test_without_bundle_catalogues_and_profile(self):
        self.begin()
        self.done("prepare", "10:12")
        before = self.see("10:20", language="en")
        for path in (self.ws.root / "bundles").rglob("*"):
            path.chmod(0o700)
        for name in ("bundles", "recipes", "plans"):
            shutil.rmtree(self.ws.root / name)
        shutil.rmtree(self.tmp / "f")
        shutil.rmtree(os.environ["XDG_CONFIG_HOME"], ignore_errors=True)
        self.assertEqual(self.see(language="en"), before)
        (self.ws.root / "profile.json").write_text("{")
        seen = self.see()
        self.assertEqual(self.codes(seen), ["profile_unreadable"])
        self.assertEqual({**seen, "warnings": []}, before)
        self.done("prove")

    def test_an_update_of_the_bundle_does_not_reach_a_run(self):
        self.begin()
        before = self.see()

        def change(workflow):
            workflow["steps"][0]["instruction"]["en"] = "Something else."
        self.edit(BOIL, "workflows/main.json", change)
        self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, "0.2.0")
        self.assertEqual(self.see(), before)

    def test_which_run_is_meant(self):
        error = self.assertCode("not_found", self.see)
        self.assertIn("run start", error.message)
        self.begin()
        self.tell("abandoned")
        self.assertEqual(self.see()["status"], "abandoned")
        self.assertCode("not_found", self.see, run_id="2026-12-30-9")
        self.assertCode("invalid", self.see, run_id="../x")


class AttachmentTest(RunCase):
    def setUp(self):
        super().setUp()
        self.begin()
        self.photo = self.tmp / "IMG 1.jpeg"
        self.photo.write_bytes(JPEG)

    def test_a_picture_is_kept_under_its_digest_and_no_time_is_claimed(self):
        run.attach(self.ws, self.id, self.photo, {"note": "side view"})
        last = run.load(self.ws, self.id).records[-1]
        name = last["data"]["attachment"]["file"]
        self.assertEqual((last["type"], last["occurred_at"], last["time_precision"]),
                         ("observation", None, "unknown"))
        self.assertEqual(last["data"], {"kind": "photo", "note": "side view", "attachment": {
            "file": name, "bytes": len(JPEG)}})
        self.assertRegex(name, r"^[0-9a-f]{64}\.jpg$")
        stored = self.ws.root / "attachments" / name
        self.assertEqual((stored.read_bytes(), stored.stat().st_mode & 0o777), (JPEG, 0o600))
        self.assertCode("invalid", run.attach, self.ws, self.id, self.photo,
                        {"occurred_at": "now"})

    def test_a_repeat_with_an_id_is_one_record(self):
        for _ in range(2):
            run.attach(self.ws, self.id, self.photo, {"id": "pic"})
        self.assertEqual(self.state()["state_version"], 2)
        self.photo.write_bytes(JPEG + b"other")
        self.assertCode("conflict", run.attach, self.ws, self.id, self.photo, {"id": "pic"})

    def test_the_types(self):
        for body, suffix in ((b"\x89PNG\r\n\x1a\nxx", "png"), (b"RIFF1234WEBPVP8 ", "webp"),
                             (b"\0\0\0\x18ftypheic0000", "heic")):
            self.photo.write_bytes(body)
            run.attach(self.ws, self.id, self.photo)
            self.assertTrue(run.load(self.ws, self.id).records[-1]["data"]["attachment"][
                "file"].endswith("." + suffix))

    def test_what_is_refused_changes_nothing(self):
        text, link, pipe = self.tmp / "a.jpg", self.tmp / "b.jpg", self.tmp / "c.jpg"
        text.write_text("hello")
        link.symlink_to(self.photo)
        os.mkfifo(pipe)
        large = self.tmp / "large.jpg"
        with large.open("wb") as stream:
            stream.write(JPEG)
            stream.truncate(run.MAX_ATTACHMENT + 1)
        before = files(self.ws.root)
        for path in (text, link, pipe, large, self.tmp):
            with self.subTest(path=path.name):
                self.assertCode("invalid", run.attach, self.ws, self.id, path)
        self.assertCode("not_found", run.attach, self.ws, self.id, self.tmp / "none.jpg")
        self.assertEqual(files(self.ws.root), before)
        self.assertFalse((self.ws.root / "attachments").exists())


class WholeRunTest(RunCase):
    """Long simulated runs; after every event the snapshot is what the journal replays to."""

    def follow(self):
        found = run.load(self.ws, self.id)
        snapshot = json.loads((found.path / "snapshot.json").read_text())
        self.assertEqual(snapshot["state"], found.state)
        self.assertEqual(state.replay(found.plan, found.records), found.state)

    def tell(self, *args, **kwargs):
        told = super().tell(*args, **kwargs)
        self.follow()
        return told

    def test_boil_and_bake(self):
        self.begin()
        self.follow()
        self.tell("preparation_started", data={"preparation_id": "heat-oven"}, clock="10:02",
                  occurred_at="now")
        self.tell("observation", data={"kind": "mass", "value": 798})
        self.done("prepare", "10:14")
        self.tell("preparation_started", data={"preparation_id": "heat-water"}, clock="10:15",
                  occurred_at="now")
        self.tell("paused", clock="10:16")
        seen = self.see("10:51")
        self.assertEqual((seen["elapsed"]["minutes"], seen["current_step"]["earliest_due"]),
                         (37.0, self.time("10:39")))
        self.tell("resumed")
        for name in ("heat-water", "heat-oven"):
            self.tell("preparation_done", data={"preparation_id": name}, occurred_at="now")
        proposed = self.tell("deviation_proposed", data={"reason": "darker", "changes": [
            {"step_id": "bake", "field": "duration_minutes", "to": {"min": 20, "max": 25}}]})
        self.tell("deviation_approved", data={
            "proposal_id": proposed["recorded"][0]["id"], "statement": "gern"})
        self.done("prove", "10:55")
        self.done("boil", "10:57")
        seen = self.see("11:10")
        self.assertEqual((seen["elapsed"]["minutes"], seen["step_number"], seen["warnings"]),
                         (13.0, 4, []))
        self.assertEqual(seen["current_step"]["duration_minutes"],
                         {"earliest": 20, "min": 20, "max": 25})
        self.at("11:25")
        self.done("bake", minutes_ago=5)
        self.tell("step_skipped", "cool")
        self.tell("finished", clock="11:30", occurred_at="now")
        ends = {k: v["ended"]["occurred_at"] for k, v in self.state()["steps"].items()}
        self.assertEqual(ends, {
            "prepare": self.time("10:14"), "prove": self.time("10:55"),
            "boil": self.time("10:57"), "bake": self.time("11:20"), "cool": None})

    def test_no_bake_across_the_change_of_the_clocks(self):
        # At 03:00 summer time of 2026-10-25 it is 02:00 again.
        self.selected(NO_BAKE)
        self.kitchen(fridge={"available": True})
        self.clock = "2026-10-25T01:20:00+02:00"
        made = self.approved()
        self.id = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        self.assertEqual(self.id, "2026-10-25-1")
        self.follow()
        self.clock = "2026-10-25T01:30:00+02:00"
        self.done("mix")
        step = self.see()["current_step"]
        self.assertEqual((step["earliest_due"], step["usual_due_range"]), (
            "2026-10-25T02:00:00+01:00",
            {"from": "2026-10-25T02:30:00+01:00", "to": "2026-10-25T04:30:00+01:00"}))
        for clock, minutes in (("02:30:00+02:00", 60.0), ("02:30:00+01:00", 120.0),
                               ("03:30:00+01:00", 180.0)):
            self.clock = f"2026-10-25T{clock}"
            self.assertEqual(self.see()["elapsed"]["minutes"], minutes)
        self.done("set", minutes_ago=60)
        self.assertEqual(run.load(self.ws, self.id).records[-1]["occurred_at"],
                         "2026-10-25T02:30:00+01:00")
        self.done("serve")
        self.tell("finished")
        self.assertEqual(self.see()["status"], "finished")


class RunCliTest(RunCase):
    def test_the_commands(self):
        made = self.approved()
        begun = self.data("run", "start", "--plan", made["id"], "--revision", "1", "--input", "-",
                          stdin={"event_id": "go", "occurred_at": "now"})
        self.id = begun["run_id"]
        self.assertEqual((begun["created"], begun["current_step"]["id"]), (True, "prepare"))
        self.at("10:20")
        moved = self.data("run", "advance", self.id, "--step", "prepare", "--basis",
                          "user_reported", "--minutes-ago", "5", "--event-id", "a1",
                          "--expect-version", "1")
        self.assertEqual((moved["current_step"]["id"], moved["elapsed"]["minutes"],
                          moved["recorded"][0]["id"]), ("prove", 5.0, "a1"))
        seen = self.data("run", "event", self.id, "--input", "-", stdin=[
            {"type": "observation", "data": {"kind": "look", "note": "süß"}},
            {"type": "observation", "data": {"kind": "water_temperature", "value": 400}}])
        self.assertEqual(([r["seq"] for r in seen["recorded"]], self.codes(seen)),
                         ([3, 4], ["out_of_range"]))
        self.assertEqual(self.data("run", "pause", self.id)["status"], "paused")
        self.assertEqual(self.data("run", "resume", self.id, "--at", "now")["status"], "active")
        self.assertEqual(self.data("run", "status")["run_id"], self.id)
        self.assertEqual(self.data("run", "status", self.id, "--language", "de")["language"],
                         "de")
        full = self.data("run", "status", "--full")
        self.assertEqual((full["plan_in_full"], len(full["events"])), (made, 6))
        photo = self.tmp / "a.jpg"
        photo.write_bytes(JPEG)
        self.assertEqual(self.data("run", "attach", self.id, str(photo))["state_version"], 7)
        self.assertEqual(self.data("run", "rebuild", self.id)["state_version"], 7)
        code, answer = self.run_cli("run", "finish", self.id)
        self.assertEqual((code, answer["error"]["code"]), (5, "illegal_transition"))
        gone = self.data("run", "abandon", self.id, "--input", "-",
                         stdin={"data": {"reason": "zu müde"}})
        self.assertEqual(gone["status"], "abandoned")

    def test_options_and_input_do_not_contradict(self):
        self.begin()
        for argv, stdin, code in (
            (("pause", self.id, "--at", "now", "--input", "-"), {"occurred_at": "now"}, "usage"),
            (("pause", self.id, "--input", "-"), {"type": "resumed"}, "usage"),
            (("advance", self.id), None, "usage"),
            (("advance", self.id, "--step", "prepare"), None, "usage"),
            (("advance", self.id, "--step", "prepare", "--basis", "user_confirmed", "--input",
              "-"), {"data": 5}, "invalid"),
            (("pause", self.id, "--language", "x!"), None, "invalid"),
        ):
            with self.subTest(argv=argv):
                before = files(self.ws.root)
                _, answer = self.run_cli("run", *argv, stdin=stdin)
                self.assertEqual(answer["error"]["code"], code)
                self.assertEqual(files(self.ws.root), before)


class LookingUpTest(RunCase):
    """Which plans there are, where a bundle lies, and which command ends a run."""

    def test_an_event_does_not_end_a_run(self):
        self.begin()
        note = {"type": "observation", "data": {"kind": "look", "note": "fine"}}
        for kind, name in (("finished", "finish"), ("abandoned", "abandon")):
            for given in ({"type": kind}, [note, {"type": kind}]):
                with self.subTest(given=given):
                    status, answer = self.run_cli("run", "event", self.id, "--input", "-",
                                                  stdin=given)
                    self.assertEqual((status, answer["error"]["code"]), (2, "invalid"))
                    self.assertIn(f"doughjo run {name} {self.id}", answer["error"]["message"])
        self.assertEqual((self.state()["status"], self.state()["state_version"]), ("active", 1))
        self.assertEqual(self.data("run", "abandon", self.id)["status"], "abandoned")

    def test_the_plans_newest_first(self):
        self.assertEqual(self.data("plan", "list"), {"plans": [], "damaged": []})
        self.begin()
        first = run.load(self.ws, self.id).plan
        clock = "2027-01-03T{}:00:00+01:00"
        with mock.patch.object(workspace.Workspace, "now", lambda ws: clock.format("08")):
            again = self.create(plan_id=first["id"])
        with mock.patch.object(workspace.Workspace, "now", lambda ws: clock.format("09")):
            other = self.create()
        listed = self.data("plan", "list")
        self.assertEqual(listed["damaged"], [])
        self.assertEqual([(p["id"], p["revision"], p["approved"], p["runs"])
                          for p in listed["plans"]],
                         [(other["id"], 1, False, []), (first["id"], 2, False, []),
                          (first["id"], 1, True, [self.id])])
        self.assertEqual(set(listed["plans"][0]), {
            "id", "revision", "approved", "title", "target", "created_at", "runs"})
        self.assertEqual({k: listed["plans"][0][k] for k in ("title", "target", "created_at")}, {
            "title": "Synthetic baseline", "created_at": clock.format("09"),
            "target": "Synthetic test data for Doughjo. It is not a recipe to make."})
        self.path(other).write_text("{")
        body = json.loads(self.path(again).read_text())
        self.path(again).write_text(json.dumps({**body, "created_at": "soon"}))
        listed = self.data("plan", "list")
        self.assertEqual([p["revision"] for p in listed["plans"]], [1])
        self.assertEqual({(d["id"], d["revision"]) for d in listed["damaged"]},
                         {(other["id"], 1), (first["id"], 2)})
        self.assertTrue(all(d["problem"] for d in listed["damaged"]))
        # Whether a run used one is not known if the run cannot be read.
        (self.ws.root / "runs" / self.id / "plan.json").write_text("{")
        listed = self.data("plan", "list")
        self.assertEqual(listed["plans"][0]["runs"], [])
        self.assertEqual([d.get("run_id") for d in listed["damaged"]].count(self.id), 1)

    def test_the_folder_of_a_bundle(self):
        self.begin()
        old, plan_id = self.ref, run.load(self.ws, self.id).plan["id"]
        self.new_version(BOIL, "0.2.0")
        self.assertEqual(self.data("bundle", "show", BOIL)["version"], "0.1.0")  # the selected
        new = workspace.select_bundle(self.ws, BOIL, "0.2.0")
        for argv, version in (((BOIL,), "0.2.0"), (("--run", self.id), "0.1.0"),
                              (("--plan", plan_id), "0.1.0"),
                              (("--plan", plan_id, "--revision", "1"), "0.1.0")):
            with self.subTest(argv=argv):
                shown = self.data("bundle", "show", *argv)
                self.assertEqual(shown["version"], version)
                folder = Path(shown["path"])
                self.assertTrue(folder.is_absolute())
                self.assertEqual(json.loads((folder / "bundle.json").read_text())["version"],
                                 version)
                self.assertEqual(shown["selected"], version == "0.2.0")
                self.assertEqual(set(shown), {"id", "version", "digest", "path", "selected",
                                              "workflows", "references"})
        self.assertEqual(shown["digest"], old["digest"])
        self.assertIsNotNone(new)
        for argv, code in ((("--plan", plan_id, "--revision", "7"), "not_found"),
                           (("other",), "not_found"), ((), "usage"),
                           ((BOIL, "--revision", "1"), "usage"),
                           ((BOIL, "--run", self.id), "usage")):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli("bundle", "show", *argv)[1]["error"]["code"], code)
        (folder / "bundle.json").chmod(0o600)
        (folder / "bundle.json").write_text("{}")
        self.assertEqual(self.run_cli("bundle", "show", "--run", self.id)[1]["error"]["code"],
                         "corrupt")


if __name__ == "__main__":
    unittest.main()
