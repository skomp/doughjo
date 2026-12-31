"""Random runs in which only the beginning of the current step is corrected.

A correction to the time that is recorded already changes nothing in the status. One to another
time gives the status of a run in which that time was told right from the start, also after the
records that follow.
"""

import os
import random
from datetime import datetime, timedelta

from doughjo import run
from doughjo.errors import DoughjoError
from tests.unit.test_run import STEPS
from tests.unit.test_heat import HOT, HeatCase

SEEDS = int(os.environ.get("DOUGHJO_TEST_SEEDS", "12"))
# What one more record may change, whatever it says.
NEW = ("state_version", "events", "run_id", "seq", "last_recorded_at", "highest_recorded_at")


def plain(value):
    """``value`` without what tells one run, or one record, from another."""
    if isinstance(value, dict):
        return {key: plain(entry) for key, entry in value.items() if key not in NEW}
    return [plain(entry) for entry in value] if isinstance(value, list) else value


class AnyRunTest(HeatCase):
    def setUp(self):
        super().setUp()
        self.made = self.approved()

    def start(self):
        self.at("10:00")
        self.id = run.start(self.ws, self.made["id"], 1, occurred_at="now")["run_id"]

    def exactly(self, minute):
        return {"occurred_at": self.time(self.clock_at(minute)), "time_precision": "exact"}

    def clock_at(self, minute):
        return f"{10 + minute // 60}:{minute % 60:02}"

    def send(self, minute, event):
        self.at(self.clock_at(minute))
        run.append(self.ws, self.id, event)

    def full(self):
        return plain(self.see(full=True))

    def some_time(self, chance):
        return chance.choice(({"occurred_at": "now"}, {"minutes_ago": chance.randint(0, 5)}, {},
                              self.exactly(max(0, self.minute - chance.randint(0, 4)))))

    def ending(self, chance, time):
        """An event that ends the current step, and maybe some after it."""
        at = STEPS.index(self.state()["current"])
        kind = chance.choice(("step_completed", "step_completed", "step_skipped", "reconciled"))
        if kind != "reconciled":
            data = {"reason": "x"} if kind == "step_skipped" else {
                "basis": chance.choice(("user_confirmed", "user_reported"))}
            return {"type": kind, "step_id": STEPS[at], "data": data, **time}
        named = chance.randint(at + 1, 4)
        times = {STEPS[at]: self.exactly(max(0, self.minute - 6))} if (
            named > at + 1 and chance.random() < 0.5) else {}
        return {"type": kind, "step_id": STEPS[named], "data": {"reason": "x", "times": times},
                **time}

    def other(self, chance):
        """An event that ends no step."""
        found = self.state()
        still = STEPS[STEPS.index(found["current"]):]
        change = {"step_id": chance.choice((still[0], still[0], still[-1])),
                  "field": "duration_minutes", "to": {"min": 90, "max": chance.randint(100, 120)}}
        opened = [i for i, d in found["deviations"].items() if d["status"] == "open"]
        kinds = [
            ("observation", {"kind": "room", "value": 21}),
            ("preparation_started", {"preparation_id": chance.choice(("heat-oven", "heat-water"))}),
            ("preparation_done", {"preparation_id": chance.choice(("heat-oven", "heat-water"))}),
            ("deviation_reported", {"statement": "x", "changes": [change]}),
            ("deviation_reported", {"statement": "x", "heat": {
                "equipment": chance.choice(("oven", "tray", "pot")),
                **chance.choice(({"off": True}, {"temperature_c": 200}, {"temperature_c": 240}))}}),
            ("deviation_proposed", {"reason": "x", "changes": [chance.choice((change, {
                "step_id": "bake", "field": HOT, "to": 215}))]}),
            ("resumed" if found["status"] == "paused" else "paused", {})]
        if opened:
            kinds += [("deviation_approved", {"proposal_id": opened[0], "statement": "yes"})] * 3
        kind, data = chance.choice(kinds)
        more = self.some_time(chance)
        if chance.random() < 0.2 and kind.startswith("prep"):
            more = {**self.exactly(max(0, self.minute - 15)), "late": True}
        return {"type": kind, "data": data, **more}

    def walk(self, chance, told, length, endings=0.4):
        """Tell up to ``length`` events that are accepted, and note them in ``told``."""
        for _ in range(length):
            self.minute += chance.randint(0, 7)
            found = self.state()
            if chance.random() < 0.1 and endings and found["ends"]:
                event = {"type": "step_reopened", "data": {"reason": "x"},
                         "step_id": found["ends"][-1]["steps"][0]}
            elif chance.random() < endings and found["current"] != STEPS[-1]:
                event = self.ending(chance, self.some_time(chance))
            else:
                event = self.other(chance)
            self.told(told, event)

    def told(self, told, event):
        event["id"] = f"e{len(told)}"
        try:
            self.send(self.minute, event)
        except DoughjoError:
            return False
        told.append((self.minute, event))
        return True

    def correct(self, time):
        self.send(self.minute, {"type": "beginning_corrected", "id": "correction",
                                "step_id": self.state()["current"],
                                "data": {"reason": "mistaken"}, **time})

    def check_only_the_beginning_changed(self, wrong, corrected, right):
        """What was reported, agreed, heated or prepared stays, so no step is due too early."""
        old, new = wrong["state"], corrected["state"]
        previous = STEPS[STEPS.index(new["current"]) - 1]
        old["steps"][previous]["ended"] = new["steps"][previous]["ended"]
        old["times"] = new["times"]
        self.assertEqual(new, old)
        for key in ("heat_now", "open_deviations", "recent_observations"):
            self.assertEqual(corrected[key], wrong[key], key)
        if new["current"] == "prove":  # the passive step that has a duration
            said = [c["to"]["min"] for c in new["changes"] if c["step_id"] == "prove"]
            earliest = said[-1] if said else 25
            at = right.get("occurred_at")
            due = at and (datetime.fromisoformat(at) + timedelta(minutes=earliest)).isoformat()
            self.assertEqual(corrected["current_step"]["earliest_due"], due)
            self.due += due is not None and bool(said)

    def test_to_the_same_time(self):
        compared = 0
        for seed in range(SEEDS):
            chance, told = random.Random(seed), []
            with self.subTest(seed=seed):
                self.minute = 0
                self.start()
                self.walk(chance, told, 12)
                found = self.state()
                if found["ends"]:
                    ended = found["steps"][STEPS[STEPS.index(found["current"]) - 1]]["ended"]
                    if not ended.get("by_clock"):  # else it is the person's word now
                        self.at(self.clock_at(self.minute))
                        before = self.full()
                        self.correct({k: ended[k] for k in ("occurred_at", "time_precision")})
                        self.assertEqual(self.full(), before, told)
                        compared += 1
                self.tell("abandoned")
        self.assertGreater(compared, SEEDS / 3)

    def test_to_another_time(self):
        compared = self.due = 0
        for seed in range(SEEDS):
            chance, told = random.Random(seed), []
            with self.subTest(seed=seed):
                self.minute = 0
                self.start()
                self.walk(chance, told, chance.choice((0, 5)))
                if self.state()["current"] == STEPS[-1]:
                    self.tell("abandoned")
                    continue
                self.minute += 10
                # Not before the end that ``ending`` may give an earlier step.
                right = chance.choice(({}, self.exactly(self.minute - chance.randint(0, 5))))
                ending, number = self.ending(chance, self.some_time(chance)), len(told)
                if not self.told(told, ending):
                    self.tell("abandoned")
                    continue
                if self.state()["current"] == "prove" and chance.random() < 0.7:
                    self.told(told, {"type": "deviation_reported", "data": {
                        "statement": "x", "changes": [{
                            "step_id": "prove", "field": "duration_minutes",
                            "to": {"min": chance.randint(70, 90), "max": 100}}]}})
                self.walk(chance, told, 5, endings=0)
                until = len(told)
                self.at(self.clock_at(self.minute))
                wrong = self.full()
                self.correct(right)
                corrected = self.full()
                self.check_only_the_beginning_changed(wrong, corrected, right)
                self.walk(chance, told, 6)
                later = self.full()
                self.tell("abandoned")

                times = ("occurred_at", "minutes_ago", "time_precision")
                told[number] = (told[number][0], {
                    **{k: v for k, v in ending.items() if k not in times}, **right})
                self.start()
                try:
                    for minute, event in told[:until]:
                        self.send(minute, event)
                except DoughjoError:  # something was told before this time already
                    self.tell("abandoned")
                    continue
                self.at(corrected["now"][11:16])
                self.assertEqual(self.full(), corrected, told)
                for minute, event in told[until:]:
                    self.send(minute, event)
                self.at(later["now"][11:16])
                self.assertEqual(self.full(), later, told)
                compared += 1
                self.tell("abandoned")
        self.assertGreater(compared, SEEDS / 3)
        self.assertTrue(self.due)  # with a duration that was reported or agreed to
