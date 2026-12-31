"""What is said about a change of a run, and what is refused."""

import unittest

from doughjo import workspace
from tests.unit.test_run import STEPS, RunCase
from tests.unit.test_workspace import BOIL

NOW = {"occurred_at": "now"}
HOT = "settings.temperature_c"


class DeviationCase(RunCase):
    def changes(self, changes):
        return [{"step_id": s, "field": f, "to": to} for s, f, to in changes]

    def propose(self, *changes, **more):
        return self.tell("deviation_proposed", data={
            "reason": "to try", "changes": self.changes(changes)}, **more)

    def answer(self, proposed):
        return {"proposal_id": proposed["recorded"][0]["id"], "statement": "yes"}

    def agree(self, *changes):
        return self.tell("deviation_approved", data=self.answer(self.propose(*changes)))

    def refused(self, *changes, words=()):
        return self.assertRefused("illegal_transition", "deviation_approved",
                                  data=self.answer(self.propose(*changes)), words=words)

    def report(self, *changes, **more):
        return self.tell("deviation_reported", data={
            "statement": "so I did", "changes": self.changes(changes)}, **more)

    def oven(self, kind, clock=None, **more):
        return self.tell(f"preparation_{kind}", clock=clock,
                         data={"preparation_id": "heat-oven"}, **more)

    def rated(self, degrees):
        facts = {"available": True, "max_temperature_c": degrees}
        self.kitchen(oven=facts, tray=facts)

    def temperatures(self, answer):
        return {w["values"]["temperature"] for w in answer["warnings"]
                if w["code"] == "temperature_exceeds_rating"}


class RatingTest(DeviationCase):
    def test_a_report_above_the_rating_does_not_make_a_lower_one_possible(self):
        self.begin()
        self.report(("heat-oven", HOT, 300))
        self.refused(("heat-oven", HOT, 290), words=("250", "290"))
        self.agree(("heat-oven", HOT, 250))
        self.assertEqual(self.see()["warnings"], [])
        for step_id in STEPS[:3]:
            self.done(step_id)
        self.report(("bake", HOT, 300))
        self.refused(("bake", HOT, 290), words=("250", "290"))

    def test_a_rating_lowered_during_the_run(self):
        self.begin()
        self.rated(200)
        self.assertEqual(self.temperatures(self.see()), {220})
        self.refused(("bake", HOT, 215), words=("200", "215"))
        self.assertEqual(self.temperatures(self.see()), {220})

    def test_a_change_of_something_else_is_approved_and_says_it(self):
        self.begin()
        self.rated(200)
        told = self.agree(("prove", "duration_minutes", {"min": 40, "max": 70}))
        self.assertEqual(self.temperatures(told), {220})
        told = self.agree(("bake", HOT, 190))  # what heats the oven is still too hot
        self.assertEqual({tuple(w["values"].items()) for w in told["warnings"]
                          if w["code"] == "temperature_exceeds_rating"},
                         {(("item", "oven"), ("rating", 200), ("temperature", 220))})
        self.agree(("heat-oven", HOT, 190))
        self.assertEqual(self.see()["warnings"], [])

    def test_a_preparation_is_refused_too(self):
        self.begin()
        self.refused(("heat-oven", HOT, 260), words=("250", "260"))

    def test_every_problem_is_said_once(self):
        self.begin()
        told = self.propose(("bake", HOT, 260), ("heat-oven", HOT, 260))
        self.assertEqual(self.codes(told), ["temperature_exceeds_rating"] * 2)


class HotEquipmentTest(DeviationCase):
    """The oven is used once more after the step it was heated for."""

    def setUp(self):
        super().setUp()

        def change(workflow):
            workflow["steps"][4]["equipment"] = ["oven"]
        self.edit(BOIL, "workflows/main.json", change)
        self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, "0.2.0")
        self.begin()
        self.report(("heat-oven", HOT, 300))
        self.oven("done")
        for step_id in STEPS[:3]:
            self.done(step_id)

    def test_it_is_said_until_the_last_step_that_uses_it_is_over(self):
        self.assertEqual(self.temperatures(self.see()), {300})
        self.done("bake")
        self.assertEqual(self.temperatures(self.see()), {300})
        self.done("cool")
        self.assertEqual(self.temperatures(self.see()), set())

    def test_nor_does_it_end_if_nobody_said_that_it_was_ready(self):
        self.oven("started")
        self.done("bake")
        self.assertEqual(self.temperatures(self.see()), {300})

    def test_a_later_report_about_the_oven_takes_its_place(self):
        self.report(("heat-oven", HOT, 220))
        self.assertEqual(self.temperatures(self.see()), set())
        self.report(("heat-oven", HOT, 300))
        self.assertEqual(self.temperatures(self.see()), {300})
        self.report(("bake", HOT, 230))
        self.assertEqual(self.temperatures(self.see()), set())

    def test_an_earlier_report_about_a_step_does_not(self):
        self.tell("step_reopened", "boil", data={"reason": "x"})
        self.report(("bake", HOT, 230))  # still to come
        self.report(("heat-oven", HOT, 290))
        self.assertEqual(self.temperatures(self.see()), {290})

    def test_an_approval_takes_its_place(self):
        self.agree(("bake", HOT, 240))
        self.assertEqual(self.temperatures(self.see()), set())


class OverrideWarningTest(DeviationCase):
    def test_the_warnings_of_the_planner_are_given_twice(self):
        self.begin()
        for change, code, values in (
            (("bake", "settings.temprature_c", 230), "setting_added",
             {"item": "bake", "settings": ["temprature_c"]}),
            (("cool", HOT, 500), "setting_added",
             {"item": "cool", "settings": ["temperature_c"]}),
            (("heat-oven", "duration_minutes", 1), "preparation_shortened",
             {"item": "heat-oven", "minutes": 1, "workflow_minutes": 30}),
        ):
            with self.subTest(change=change):
                proposed = self.propose(change)
                self.assertEqual([(w["code"], w["values"]) for w in proposed["warnings"]],
                                 [(code, values)])
                self.assertNotIn("override", proposed["warnings"][0]["message"])
                agreed = self.tell("deviation_approved", data=self.answer(proposed))
                self.assertEqual(agreed["warnings"], proposed["warnings"])

    def test_other_names_for_a_temperature_are_refused(self):
        self.begin()
        for name in ("temperature", "temperature_f", "temperature_k"):
            self.assertRefused("invalid", "deviation_proposed", data={
                "reason": "x", "changes": self.changes([("bake", f"settings.{name}", 200)])},
                words=("temperature_c",))


class PreheatTest(DeviationCase):
    def test_a_finished_one_has_another_temperature_than_the_step(self):
        self.begin()
        self.oven("done", "10:35", **NOW)
        told = self.agree(("bake", HOT, 230))
        said, = told["warnings"]
        self.assertEqual((said["code"], said["values"]), ("preparation_temperature_differs", {
            "item": "heat-oven", "temperature": 220, "step": "bake", "step_temperature": 230}))
        # Another difference is said again.
        self.assertEqual(self.codes(self.propose(("bake", HOT, 240))),
                         ["preparation_temperature_differs"])

    def test_with_a_new_temperature_it_is_not_known_when_it_is_ready(self):
        self.begin()
        self.done("prepare", "10:10")
        self.oven("started", "10:12", **NOW)
        self.at("10:40")
        self.assertEqual(self.outstanding()["ready_in_minutes"], 2.0)
        told = self.agree(("heat-oven", HOT, 250), ("bake", HOT, 250))
        self.assertEqual(self.codes(told), ["preparation_timing_unknown"])
        oven = self.outstanding()
        self.assertEqual((oven["ready_in_minutes"], oven["ready_at_earliest"],
                          oven["ready_precision"], oven["elapsed"]["minutes"]),
                         (None, None, "unknown", 28.0))
        self.assertIn("temperature", oven["ready_reason"])
        self.oven("started", "10:41", **NOW)
        self.assertEqual(self.outstanding()["ready_in_minutes"], 30.0)

    def test_a_report_does_the_same_and_a_new_duration_settles_it(self):
        self.begin()
        self.oven("started", "10:00", **NOW)
        self.at("10:10")
        self.report(("heat-oven", HOT, 240))
        self.assertIsNone(self.outstanding()["ready_in_minutes"])
        self.agree(("heat-oven", HOT, 250), ("heat-oven", "duration_minutes", 35))
        self.assertEqual(self.outstanding()["ready_in_minutes"], 25.0)

    def test_a_change_before_it_was_started_is_no_reason(self):
        self.begin()
        self.agree(("heat-oven", HOT, 230), ("bake", HOT, 230))
        self.oven("started", "10:05", **NOW)
        self.assertEqual(self.outstanding("10:10")["ready_in_minutes"], 25.0)

    def test_a_start_told_late_may_have_been_before_the_change(self):
        self.begin()
        self.agree(("heat-oven", HOT, 230), ("bake", HOT, 230))
        self.at("10:20")
        self.agree(("heat-oven", HOT, 250), ("bake", HOT, 250))
        self.oven("started", "10:30", minutes_ago=20, late=True)
        self.assertIsNone(self.outstanding()["ready_in_minutes"])
        self.oven("started", "10:40", minutes_ago=15, late=True)
        self.assertEqual(self.outstanding()["ready_in_minutes"], 15.0)

    def outstanding(self, clock=None):
        return next(p for p in self.see(clock)["preparations_outstanding"]
                    if p["id"] == "heat-oven")


if __name__ == "__main__":
    unittest.main()
