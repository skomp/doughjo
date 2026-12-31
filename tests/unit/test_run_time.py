"""Runs whose clock is wrong or changed, and records told late, wrongly or after the end."""

import json
import unittest

from doughjo import export, history, review, run, state
from doughjo.errors import DoughjoError
from tests.unit.test_run import DONE, JPEG, STEPS, RunCase

NOW = {"occurred_at": "now"}
LOOK = {"kind": "look"}
NOBODY_KNOWS = {"occurred_at": None, "time_precision": "unknown"}


class TimeCase(RunCase):
    def last(self):
        return run.load(self.ws, self.id).records[-1]

    def exactly(self, clock):
        return {"occurred_at": self.time(clock), "time_precision": "exact"}

    def latest(self):
        known = state.latest_known(self.state())
        return known and known["occurred_at"]


class ClockCorrectedTest(TimeCase):
    """The clock is an hour fast until it is put right at 10:12."""

    def setUp(self):
        super().setUp()
        self.begin("11:00")
        self.done("prepare", "11:10")
        self.tell("observation", clock="10:12", data=LOOK, **NOW)

    def test_a_time_of_the_wrong_clock_is_not_stated_as_exact(self):
        seen = self.see("11:15")
        self.assertEqual({k: v for k, v in seen["elapsed"].items() if k != "reason"},
                         {"minutes": None, "precision": "unknown", "since": None,
                          "at_most": None})
        self.assertIn("clock", seen["elapsed"]["reason"])
        self.assertEqual(seen["started"], {"at": None, "time_precision": "unknown"})
        step = seen["current_step"]
        self.assertEqual((step["earliest_due"], step["usual_due_range"]), (None, None))
        self.assertEqual(seen["previous_step"]["time_precision"], "unknown")

    def test_nothing_is_refused_after_the_correction(self):
        self.tell("paused", clock="10:40", **NOW)
        self.assertEqual(self.last()["occurred_at"], self.time("10:40"))
        self.tell("observation", data=LOOK, minutes_ago=0)
        self.tell("resumed", clock="10:42", minutes_ago=1)
        self.done("prove", "10:43")
        # A time of the clock as it is now counts again.
        self.assertEqual(self.see("11:15")["elapsed"], {
            "minutes": 32.0, "precision": "exact", "since": self.time("10:43"), "reason": None,
            "at_most": None})

    def test_minutes_ago_right_after_the_correction(self):
        self.at("10:40")
        self.done("prove", minutes_ago=1)
        self.assertEqual(self.last()["occurred_at"], self.time("10:39"))

    def test_the_wrong_clock_gives_no_bound(self):
        self.done_sometime("prove", "10:43")
        elapsed = self.see("11:15")["elapsed"]
        self.assertEqual((elapsed["minutes"], elapsed["at_most"]), (None, None))
        self.assertIn("clock", elapsed["reason"])

    def test_what_the_person_says_with_an_offset_counts(self):
        self.done("prove", "10:43", **self.exactly("10:41"))
        self.assertEqual(self.see("11:15")["elapsed"]["minutes"], 34.0)

    def test_preparations_and_comparisons_do_not_use_it_either(self):
        self.assertEqual([s["actual"]["minutes"] for s in review.comparison(
            run.load(self.ws, self.id))["steps"]], [None] * 5)
        entry, = history.history_list(self.ws)["runs"]
        self.assertEqual(entry["started"], NOBODY_KNOWS)

    def test_a_time_lost_inside_reconciled_is_said_with_its_step(self):
        self.done("prove", "10:43", **self.exactly("10:41"))
        self.tell("observation", clock="09:00", data=LOOK)
        told = self.tell("reconciled", "cool", "09:30", {"reason": "x", "times": {
            "boil": {"minutes_ago": 5}, "bake": {}}})
        said, = told["warnings"]
        self.assertEqual((said["code"], said["values"]["steps"]), ("clock_contradicts", ["boil"]))
        self.assertIn("'boil'", said["message"])
        self.assertIsNone(self.last()["data"]["times"]["boil"]["occurred_at"])

    def test_a_second_correction(self):
        self.done("prove", "10:43")
        self.tell("observation", clock="09:00", data=LOOK)
        self.assertIsNone(self.see("11:15")["elapsed"]["minutes"])
        self.done("boil", "09:05")
        self.assertEqual(self.see("09:10")["elapsed"]["minutes"], 5.0)


class ClockTest(TimeCase):
    def test_a_preparation_started_by_the_wrong_clock_is_not_said_to_be_ready(self):
        self.begin("11:00")
        self.tell("preparation_started", data={"preparation_id": "heat-oven"}, clock="11:05",
                  **NOW)
        self.tell("observation", clock="10:12", data=LOOK)
        oven = next(p for p in self.see("11:15")["preparations_outstanding"]
                    if p["id"] == "heat-oven")
        self.assertEqual((oven["elapsed"]["minutes"], oven["ready_at_earliest"]), (None, None))
        self.assertIn("clock", oven["elapsed"]["reason"])

    def test_times_the_person_stated_before_the_correction_still_count(self):
        self.begin("11:00", occurred_at=self.time("10:00"), time_precision="exact")
        self.done("prepare", "11:10")
        self.done_sometime("prove", "10:43")
        self.assertEqual(self.latest(), self.time("10:00"))
        self.assertEqual(self.see("11:15")["elapsed"]["at_most"]["minutes"], 75.0)

    def test_many_small_steps_back_are_a_step_back(self):
        self.begin("10:00")
        self.done("prepare", "10:10")
        for clock in ("10:09", "10:08"):
            self.tell("observation", clock=clock, data=LOOK)
        self.assertEqual(self.latest(), self.time("10:10"))
        self.tell("observation", clock="10:07", data=LOOK)
        self.assertIsNone(self.latest())

    def test_now_is_not_refused_after_a_time_a_moment_ahead(self):
        self.begin("10:00")
        self.at("10:30")
        self.done("prepare", **self.exactly("10:32"))
        self.tell("paused", clock="10:31", **NOW)
        last = self.last()
        self.assertEqual((last["occurred_at"], last["time_precision"], last["time_given"]),
                         (self.time("10:32"), "approximate", "now"))
        self.assertEqual(self.latest(), self.time("10:32"))

    def test_now_far_before_what_the_person_said_is_unknown_and_not_refused(self):
        self.begin("11:00")
        self.done("prepare", "11:10", **self.exactly("11:08"))
        self.tell("observation", clock="10:12", data=LOOK)
        told = self.tell("paused", clock="10:40", **NOW)
        self.assertEqual(self.codes(told), ["clock_contradicts"])
        self.assertEqual((self.last()["occurred_at"], self.last()["time_given"]), (None, "now"))
        self.tell("resumed", clock="10:41", minutes_ago=1)
        self.assertIsNone(self.last()["occurred_at"])


class LateTest(TimeCase):
    def oven(self, kind, clock=None, **more):
        return self.tell(f"preparation_{kind}", clock=clock,
                         data={"preparation_id": "heat-oven"}, **more)

    def entry(self):
        return self.state()["preparations"]["heat-oven"]

    def test_a_late_start_does_not_undo_that_it_is_done(self):
        self.begin()
        self.oven("done", "10:35", **NOW)
        self.at("10:40")
        self.oven("started", minutes_ago=35, late=True)
        entry = self.entry()
        self.assertEqual((entry["status"], state.when(entry["started"]).isoformat(),
                          state.when(entry["done"]).isoformat()),
                         ("done", self.time("10:05"), self.time("10:35")))

    def test_nor_if_it_is_not_known_when_it_was_done(self):
        self.begin()
        self.oven("done", "10:35")
        self.oven("started", "10:40", minutes_ago=35, late=True)
        self.assertEqual(self.entry()["status"], "done")

    def test_a_late_start_whose_time_is_lost_does_not_undo_it_either(self):
        self.begin()
        self.oven("done", "10:35", **self.exactly("10:35"))
        self.oven("started", "09:40", minutes_ago=5, late=True)  # the clock is wrong
        self.assertEqual(self.entry()["status"], "done")

    def test_a_late_start_after_the_end_is_another_start(self):
        self.begin()
        self.oven("done", "10:20", **NOW)
        self.tell("observation", clock="10:40", data=LOOK, **NOW)
        self.oven("started", minutes_ago=10, late=True)
        self.assertEqual((self.entry()["status"], self.entry()["done"]), ("started", None))

    def test_a_late_end_before_the_start_does_not_undo_the_start(self):
        self.begin()
        self.oven("started", "10:30", **NOW)
        self.oven("done", "10:40", minutes_ago=20, late=True)
        self.assertEqual(self.entry()["status"], "started")

    def test_a_late_observation_without_a_step_has_none(self):
        self.begin()
        self.done("prepare", "10:10")
        self.at("10:20")
        told = self.tell("observation", data=LOOK, minutes_ago=15, late=True)
        self.assertIsNone(self.last()["step_id"])
        self.assertEqual(self.codes(told), ["step_not_named"])
        told = self.tell("observation", "prepare", data=LOOK, minutes_ago=15, late=True)
        self.assertEqual((self.last()["step_id"], self.codes(told)), ("prepare", []))
        self.assertIsNone(self.see()["recent_observations"][0]["step_id"])


class ReconciledTest(TimeCase):
    WHY = {"reason": "further on"}

    def setUp(self):
        super().setUp()
        self.begin()
        self.done("prepare", "10:12")

    def test_a_time_before_the_last_known_end_is_refused(self):
        self.assertRefused("invalid", "reconciled", "bake", "10:50", self.WHY,
                           **self.exactly("09:00"), words=(self.time("09:00"), self.time("10:12")))
        self.assertRefused("invalid", "reconciled", "bake", data={
            **self.WHY, "times": {"prove": self.exactly("10:11")}},
            words=(self.time("10:11"), self.time("10:12")))

    def test_a_time_before_the_start_is_refused(self):
        self.tell("abandoned")
        self.begin("11:00")
        self.assertRefused("invalid", "reconciled", "prove", "11:20", self.WHY,
                           **self.exactly("10:30"), words=(self.time("10:30"), self.time("11:00")))

    def test_the_last_known_time_does_not_go_back(self):
        self.tell("observation", clock="10:50", data=LOOK, **NOW)
        self.tell("reconciled", "bake", "11:00", self.WHY, minutes_ago=15)
        self.assertEqual(self.latest(), self.time("10:50"))
        self.tell("reconciled", "cool", "11:20", {**self.WHY, "times": {}},
                  **self.exactly("11:10"))
        self.assertEqual(self.latest(), self.time("11:10"))


class ReopenedTest(TimeCase):
    WHY = {"reason": "that was a mistake"}

    def setUp(self):
        super().setUp()
        self.begin()
        self.done("prepare", "10:12")

    def reopen(self, step_id, clock=None, **more):
        return self.tell("step_reopened", step_id, clock, self.WHY, **more)

    def test_the_step_goes_on_as_if_it_had_not_ended(self):
        before = self.state()
        self.done("prove", "10:30")
        self.reopen("prove", "10:35")
        after = self.state()
        for key in ("current", "steps", "started", "times", "ends"):
            self.assertEqual(after[key], before[key], key)
        seen = self.see("10:40")
        self.assertEqual((seen["current_step"]["id"], seen["elapsed"]["minutes"],
                          seen["elapsed"]["since"]), ("prove", 28.0, self.time("10:12")))
        self.assertEqual([r["type"] for r in run.load(self.ws, self.id).records][-2:],
                         ["step_completed", "step_reopened"])
        # The time of the wrong record is not held against the right one.
        self.done("prove", minutes_ago=12)
        self.assertEqual(self.see()["elapsed"]["minutes"], 12.0)

    def test_what_was_reported_of_a_step_ahead_again_is_not_applied(self):
        self.done("prove", "10:30")
        hot = "settings.temperature_c"
        for to in (92, 90):
            self.tell("deviation_reported", data={"statement": "less", "changes": [
                {"step_id": "boil", "field": hot, "to": to}]})
        self.reopen("prove")
        found = self.state()
        self.assertEqual(found["changes"], [])
        self.assertEqual([(c["step_id"], c["to"]) for c in found["not_applied"]], [("boil", 90)])
        self.done("prove", "10:50")
        step = self.see()["current_step"]
        self.assertEqual((step["settings"], step.get("changed")), ({"temperature_c": 100}, None))
        self.assertEqual(len([r for r in run.load(self.ws, self.id).records
                              if r["type"] == "deviation_reported"]), 2)

    def test_what_was_agreed_stays_and_so_does_the_warning(self):
        self.done("prove", "10:30")

        def report(to):
            self.tell("deviation_reported", data={"statement": "x", "changes": [
                {"step_id": "boil", "field": "settings.temperature_c", "to": to}]})
        report(300)
        self.reopen("prove")
        self.assertIn("temperature_exceeds_rating", self.codes(self.see()))
        self.done("prove", "10:40")
        report(300)
        told = self.tell("deviation_proposed", data={"reason": "x", "changes": [
            {"step_id": "boil", "field": "settings.temperature_c", "to": 95}]})
        self.tell("deviation_approved", data={
            "proposal_id": told["recorded"][0]["id"], "statement": "yes"})
        self.reopen("prove")
        found = self.state()
        self.assertEqual(([(c["to"], c["by"]) for c in found["changes"]], found["not_applied"]),
                         ([(95, "approved")], []))
        self.assertNotIn("temperature_exceeds_rating", self.codes(self.see()))

    def test_a_reconciled_is_taken_back_whole(self):
        self.tell("reconciled", "bake", "10:30", {"reason": "x"}, **NOW)
        for step_id in ("boil", "bake", "prepare"):
            self.assertRefused("illegal_transition", "step_reopened", step_id, data=self.WHY,
                               words=("'prove'",))
        self.reopen("prove")
        self.assertEqual([self.state()["steps"][s]["status"] for s in STEPS],
                         ["completed"] + ["pending"] * 4)
        self.assertEqual(self.see("10:40")["elapsed"]["minutes"], 28.0)

    def test_only_the_last_one_is_reopened(self):
        self.done("prove", "10:50")
        self.done("boil", "10:52")
        self.assertRefused("illegal_transition", "step_reopened", "prove", data=self.WHY,
                           words=("'boil'",))
        self.reopen("boil")
        self.reopen("prove")
        self.assertEqual(self.state()["current"], "prove")

    def test_what_is_refused(self):
        self.assertRefused("invalid", "step_reopened", "prepare")
        self.assertRefused("invalid", "step_reopened", data=self.WHY)
        self.assertRefused("illegal_transition", "step_reopened", "prove", data=self.WHY)
        self.reopen("prepare")
        self.assertRefused("illegal_transition", "step_reopened", "prepare", data=self.WHY,
                           words=("no step",))

    def test_after_the_last_step_and_with_a_skipped_one(self):
        self.tell("preparation_done", data={"preparation_id": "heat-oven"}, clock="10:40", **NOW)
        for step_id in STEPS[1:4]:
            self.done(step_id, "10:50")
        self.tell("step_skipped", "cool")
        self.reopen("cool")
        self.assertEqual(self.see()["current_step"]["id"], "cool")
        self.assertEqual(self.state()["preparations"]["heat-oven"]["status"], "done")
        self.tell("step_skipped", "cool")
        self.tell("finished")
        self.assertRefused("illegal_transition", "step_reopened", "cool", data=self.WHY)

    def test_the_errors_and_the_export_name_it(self):
        self.assertRefused("illegal_transition", "step_completed", "prepare", data=DONE,
                           words=("step_reopened",))
        self.reopen("prepare", "10:20")
        self.done("prepare", "10:25")
        export.export(self.ws, "run", [self.id], self.tmp / "out")
        record = json.loads((self.tmp / "out" / f"run-{self.id}.json").read_text())
        self.assertEqual([(e["type"], e["data"]) for e in record["events"]][1:], [
            ("step_completed", DONE), ("step_reopened", {}), ("step_completed", DONE)])


class AfterRunTest(TimeCase):
    def setUp(self):
        super().setUp()
        self.begin()
        self.tell("abandoned", clock="10:30", **NOW)

    def test_an_observation_changes_no_state(self):
        before = self.state()
        self.tell("observation", clock="12:00", data={"kind": "mass", "value": 640}, **NOW)
        last = self.last()
        self.assertEqual((last["after_run"], last["step_id"]), (True, None))
        after = self.state()
        self.assertEqual(after["state_version"], before["state_version"] + 1)
        told = ("state_version", "last_recorded_at", "highest_recorded_at")
        self.assertEqual({k: v for k, v in after.items() if k not in told},
                         {k: v for k, v in before.items() if k not in told})
        seen = self.see()
        self.assertEqual((seen["status"], seen["recent_observations"][-1]["after_run"]),
                         ("abandoned", True))

    def test_a_clock_put_right_after_the_run_changes_nothing_about_it(self):
        before = self.state()
        self.tell("observation", clock="09:00", data=LOOK)
        after = self.state()
        self.assertEqual((after["started"], after["ended"]), (before["started"], before["ended"]))
        self.tell("observation", clock="09:10", data=LOOK, **NOW)

    def test_a_picture_too_and_nothing_else(self):
        photo = self.tmp / "a.jpg"
        photo.write_bytes(JPEG)
        run.attach(self.ws, self.id, photo)
        self.assertTrue(self.last()["after_run"])
        for kind, data in (("paused", {}), ("abandoned", {}), ("finished", {}),
                           ("deviation_reported", {"statement": "x"}),
                           ("preparation_done", {"preparation_id": "heat-oven"})):
            self.assertRefused("illegal_transition", kind, data=data, words=("abandoned",))

    def test_a_journal_that_marks_something_else_so_is_damaged(self):
        found = run.load(self.ws, self.id)
        record = {**found.records[-1], "seq": 3, "after_run": True}
        with self.assertRaises(DoughjoError):
            state.advance(found.state, found.plan, record)

    def test_a_repeat_and_a_damaged_journal(self):
        event = {"id": "one", "type": "observation", "data": LOOK}
        for _ in range(2):
            run.append(self.ws, self.id, event)
        self.assertEqual(self.state()["state_version"], 3)
        self.journal().write_bytes(b"{\n" + self.journal().read_bytes())
        _, (damaged,) = run.load_all(self.ws)
        self.assertFalse(damaged["may_be_active"])

    def test_a_review_counts_what_was_measured_after_the_run(self):
        first = self.id
        self.tell("observation", data={"kind": "mass", "value": 640})
        self.begin("13:00")
        self.tell("abandoned")
        self.assertEqual(history.compare(self.ws, first, self.id)["results"]["measurements"],
                         [{"item": "mass", "a": 640, "b": None}])


class PrecisionTest(TimeCase):
    def test_each_figure_says_how_it_is_known(self):
        self.begin(overrides={"step_overrides": {"heat-water": {
            "start_at": {"step": "prove", "offset_minutes": 10}}}})
        self.tell("preparation_started", data={"preparation_id": "heat-oven"}, clock="10:05",
                  **NOW)
        self.at("10:12")
        self.done("prepare", minutes_ago=2)
        water, oven = self.see("10:16")["preparations_outstanding"]
        self.assertEqual((water["due_in_minutes"], water["due_precision"]), (4.0, "approximate"))
        self.assertEqual((oven["ready_in_minutes"], oven["ready_precision"]), (19.0, "exact"))
        self.assertEqual(self.see("10:16")["elapsed"]["precision"], "approximate")


if __name__ == "__main__":
    unittest.main()
