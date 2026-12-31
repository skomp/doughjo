"""What is left after a crash: every cut and every stop between two writes is tried."""

import errno
import json
import os
import shutil
import unittest
from unittest import mock

from doughjo import review, run
from tests.unit.test_run import DONE, JPEG, RunCase
from tests.unit.test_workspace import files

# Every call that changes what is on the disk.
WRITES = ("write", "fsync", "ftruncate", "replace", "rename", "mkdir")
LOOK = {"type": "observation", "data": {"kind": "look", "note": "süß 🥖"}}


class RecoveryCase(RunCase):
    def killed_at(self, number, action):
        """Do ``action`` in a process that dies at its write ``number``, half way through it if
        it can be halved. Whether it died.
        """
        child = os.fork()
        if child == 0:
            try:
                left = [number]

                def dying(name, real):
                    def call(*args, **kwargs):
                        left[0] -= 1
                        if left[0] == 0:
                            if name == "write":
                                real(args[0], args[1][:len(args[1]) // 2])
                            os._exit(9)
                        return real(*args, **kwargs)
                    return call
                for name in WRITES:
                    setattr(os, name, dying(name, getattr(os, name)))
                action()
                os._exit(0)
            except BaseException:
                os._exit(1)
        status = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(status, (0, 9))
        return status == 9

    def at_every_write(self, action, check):
        """``check`` what is left after a stop at each write of ``action``."""
        saved = self.tmp / "saved"
        shutil.copytree(self.ws.root, saved, symlinks=True)
        number = 1
        while True:
            died = self.killed_at(number, action)
            with self.subTest(write=number):
                check()
            for path in self.ws.root.rglob("*"):
                if path.is_dir():
                    path.chmod(0o700)
            shutil.rmtree(self.ws.root)
            shutil.copytree(saved, self.ws.root, symlinks=True)
            if not died:
                break
            number += 1
        shutil.rmtree(saved)
        self.assertGreater(number, 3)


class CutTest(RecoveryCase):
    def setUp(self):
        super().setUp()
        self.begin()
        self.done("prepare", "10:10")

    def each_cut(self, events):
        """The journal cut at every byte of what ``events`` wrote, as ``(length, state)``."""
        before = self.journal().read_bytes()
        old = self.state()
        self.at("10:20")
        run.append(self.ws, self.id, events)
        after, new = self.journal().read_bytes(), self.state()
        self.assertTrue(after.startswith(before))
        for length in range(len(before), len(after)):
            self.journal().write_bytes(after[:length])
            for entry in self.journal().parent.glob("events.torn-*"):
                entry.unlink()
            yield before, after, length, old, new

    def check_cuts(self, events):
        for before, after, length, old, new in self.each_cut(events):
            complete = length == len(after) - 1  # only the end of the line is missing
            expected = new if complete else old
            torn = b"" if complete else after[len(before):length]
            self.assertEqual(self.state(), expected, length)
            seen = self.see()
            self.assertEqual("record_cut_off" in self.codes(seen), bool(torn))
            told = run.append(self.ws, self.id, {"type": "paused", "id": "next"})
            self.assertEqual("record_cut_off" in self.codes(told), bool(torn))
            kept = [p.read_bytes() for p in self.journal().parent.glob("events.torn-*")]
            self.assertEqual(kept, [torn] if torn else [])
            found = run.load(self.ws, self.id)
            self.assertEqual((found.journal.tail, found.state["state_version"]),
                             (b"", expected["state_version"] + 1))
            self.assertTrue(self.journal().read_bytes().startswith(after if complete else before))

    def test_one_event_cut_at_every_byte(self):
        self.check_cuts(LOOK)

    def test_a_list_cut_at_every_byte_is_there_completely_or_not_at_all(self):
        self.check_cuts([{"type": "step_completed", "step_id": "prove", "data": DONE},
                         {"type": "step_completed", "step_id": "boil", "data": DONE}])

    def test_the_same_event_after_the_cut_is_recorded_once(self):
        event = {**LOOK, "id": "same"}
        for _ in self.each_cut(event):
            run.append(self.ws, self.id, event)
            found = run.load(self.ws, self.id)
            self.assertEqual([r["id"] for r in found.records].count("same"), 1)

    def test_a_tail_of_zeros_as_after_a_loss_of_power(self):
        old = self.state()
        with self.journal().open("ab") as stream:
            stream.write(b"\0" * 100)
        self.assertEqual(self.state(), old)
        self.done("prove")

    def test_a_second_cut_is_kept_beside_the_first(self):
        for number in (1, 2):
            with self.journal().open("ab") as stream:
                stream.write(b'{"id": %d' % number)
            self.tell("observation", data={"kind": "look"})
        self.assertEqual(sorted(p.name for p in self.journal().parent.glob("events.torn-*")),
                         ["events.torn-1", "events.torn-2"])


class KillTest(RecoveryCase):
    def test_an_event(self):
        self.begin()
        old = self.state()
        event = {**LOOK, "id": "x"}

        def check():
            now = self.state()
            if now != old:
                self.assertEqual(run.load(self.ws, self.id).records[-1]["data"], LOOK["data"])
            run.append(self.ws, self.id, event)
            self.assertEqual(self.state()["state_version"], 2)
        self.at_every_write(lambda: run.append(self.ws, self.id, event), check)

    def test_a_list(self):
        self.begin()
        events = [{"type": "step_completed", "step_id": s, "data": DONE, "id": s}
                  for s in ("prepare", "prove", "boil")]

        def check():
            self.assertIn(self.state()["current"], ("prepare", "bake"))
            run.append(self.ws, self.id, events)
            self.assertEqual(self.state()["current"], "bake")
            self.assertEqual(self.state()["state_version"], 4)
        self.at_every_write(lambda: run.append(self.ws, self.id, events), check)

    def test_an_event_that_follows_a_cut(self):
        self.begin()
        torn = b'{"id": "lost", "data": "s\xc3'
        with self.journal().open("ab") as stream:
            stream.write(torn)
        event = {**LOOK, "id": "x"}

        def check():
            self.assertIn(self.state()["state_version"], (1, 2))
            run.append(self.ws, self.id, event)
            self.assertEqual(self.state()["state_version"], 2)
            kept = [p.read_bytes() for p in self.journal().parent.glob("events.torn-*")]
            self.assertIn(torn, kept)
        self.at_every_write(lambda: run.append(self.ws, self.id, event), check)

    def test_a_start(self):
        made = self.approved()

        def start():
            return run.start(self.ws, made["id"], 1, occurred_at="now", event_id="go")

        def check():
            runs, damaged = run.load_all(self.ws)
            self.assertEqual(damaged, [])
            self.assertLessEqual(len(runs), 1)
            self.assertEqual(start()["run_id"], "2026-12-30-1")
            self.assertEqual([p.name for p in (self.ws.root / "runs").iterdir()],
                             ["2026-12-30-1"])
        self.at_every_write(start, check)

    def test_a_picture(self):
        self.begin()
        photo = self.tmp / "a.jpg"
        photo.write_bytes(JPEG)

        def attach():
            return run.attach(self.ws, self.id, photo, {"id": "pic"})

        def check():
            for record in run.load(self.ws, self.id).records[1:]:
                name = record["data"]["attachment"]["file"]
                self.assertEqual((self.ws.root / "attachments" / name).read_bytes(), JPEG)
            attach()
            self.assertEqual(self.state()["state_version"], 2)
        self.at_every_write(attach, check)

    def test_giving_up_a_damaged_run(self):
        self.begin()
        self.journal().write_bytes(b"{\n" + self.journal().read_bytes())
        body = self.journal().read_bytes()

        def check():
            self.assertEqual(self.journal().read_bytes(), body)
            run.abandon(self.ws, self.id)
            self.assertFalse(run.load_all(self.ws)[1][0]["may_be_active"])
        self.at_every_write(lambda: run.abandon(self.ws, self.id), check)

    def test_a_review_and_a_finding(self):
        self.begin()
        self.tell("abandoned")
        given = {"target": "crisp", "evaluation": {"chew": 3}, "cooling_minutes": 40}
        finding = {"statement": "x", "status": "hypothesis", "confidence": "low",
                   "bundle_id": "boil-and-bake", "conditions": ["here"], "runs": [self.id]}

        def both():
            review.save(self.ws, self.id, given)
            review.finding_add(self.ws, finding)

        def check():
            both()
            self.assertEqual(review.show(self.ws, self.id)["number"], 1)
            self.assertEqual(len(review.finding_list(self.ws, every=True)["findings"]), 1)
        self.at_every_write(both, check)


class FailureTest(RecoveryCase):
    def test_a_disk_that_is_full(self):
        self.begin()
        before = self.journal().read_bytes()
        real = os.write

        def half(descriptor, body):
            if descriptor in full:
                raise OSError(errno.ENOSPC, "No space left on device")
            full.append(descriptor)
            return real(descriptor, body[:20])
        full = []
        with mock.patch("os.write", half):
            error = self.assertCode("internal", self.tell, "observation", data={"kind": "look"})
        self.assertIn("nothing was recorded", error.message)
        self.assertEqual(self.journal().read_bytes(), before)
        self.tell("observation", data={"kind": "look"})

    def test_a_snapshot_that_cannot_be_written_loses_nothing(self):
        self.begin()
        with mock.patch("doughjo.jsonio.write_atomic", side_effect=OSError(28, "full")):
            told = self.done("prepare", "10:10")
        self.assertEqual(self.codes(told), ["snapshot_not_written"])
        snapshot = self.journal().with_name("snapshot.json")
        self.assertEqual(json.loads(snapshot.read_text())["state"]["current"], "prepare")
        self.assertEqual(self.see()["current_step"]["id"], "prove")
        run.rebuild(self.ws, self.id)
        self.assertEqual(json.loads(snapshot.read_text())["state"], self.state())

    def test_a_snapshot_is_never_believed(self):
        self.begin()
        expected = self.see()
        snapshot = self.journal().with_name("snapshot.json")
        for body in ("{", '{"state": {"current": "cool"}}'):
            snapshot.write_text(body)
            self.assertEqual(self.see(), expected)
        snapshot.unlink()
        self.assertEqual(self.see(), expected)


class DamageTest(RecoveryCase):
    def setUp(self):
        super().setUp()
        self.made = self.begin()
        self.done("prepare", "10:10")
        self.tell("observation", data={"kind": "look"})
        self.done("prove", "10:50")

    def damages(self):
        lines = self.journal().read_bytes().splitlines(keepends=True)
        second = json.loads(lines[1])
        return {
            "not JSON": [lines[0], b"{oops\n", *lines[2:]],
            "cut in the middle": [lines[0], lines[1][:30], *lines[2:]],
            "a line lost": [lines[0], *lines[2:]],
            "a line twice": [*lines[:2], *lines[1:]],
            "an empty line": [lines[0], b"\n", *lines[1:]],
            "not an object": [lines[0], b"5\n", *lines[2:]],
            "a bad last line": [*lines[:3], b"{}\n"],
            "an impossible step": [lines[0], json.dumps(
                {**second, "step_id": "bake"}).encode() + b"\n", *lines[2:]],
            "an unknown type": [lines[0], json.dumps(
                {**second, "type": "x"}).encode() + b"\n", *lines[2:]],
            "nothing": [],
        }

    def test_damage_is_corrupt_and_nothing_is_written(self):
        for name, lines in self.damages().items():
            with self.subTest(damage=name):
                self.journal().write_bytes(b"".join(lines))
                before = files(self.ws.root)
                for call in (lambda: self.see(run_id=self.id), self.see,
                             lambda: self.tell("paused"), lambda: run.rebuild(self.ws, self.id)):
                    error = self.assertCode("corrupt", call)
                    self.assertIn("run abandon", error.message)
                self.assertEqual(files(self.ws.root), before)

    def test_what_can_still_be_read_is_told(self):
        lines = self.journal().read_bytes().splitlines(keepends=True)
        self.journal().write_bytes(b"".join([*lines[:3], b"{oops\n", lines[3]]))
        error = self.assertCode("corrupt", self.see, run_id=self.id)
        self.assertEqual((error.details["line"], error.details["readable_before_it"]), (4, {
            "state_version": 3, "status": "active", "current_step": "prove",
            "last_recorded_at": self.time("10:10")}))

    def test_a_plan_that_was_changed_or_is_gone(self):
        stored = self.journal().with_name("plan.json")
        stored.write_text(json.dumps({**self.made, "note": "x"}))
        self.assertIn("not the plan", self.assertCode("corrupt", self.see).message)
        stored.unlink()
        self.assertCode("corrupt", self.see)

    def test_a_journal_that_is_no_file(self):
        body = self.journal().read_bytes()
        self.journal().unlink()
        self.journal().mkdir()
        self.assertCode("corrupt", self.see, run_id=self.id)
        self.assertEqual(run.load_all(self.ws)[1][0]["run_id"], self.id)
        self.journal().rmdir()
        elsewhere = self.tmp / "elsewhere"
        elsewhere.write_bytes(body)
        self.journal().symlink_to(elsewhere)
        self.assertCode("corrupt", self.see, run_id=self.id)
        run.abandon(self.ws, self.id)
        self.assertEqual(run.start(self.ws, self.made["id"], 1)["run_id"], "2026-12-30-2")

    def test_a_link_to_a_run_is_no_run(self):
        self.tell("abandoned")
        (self.ws.root / "runs" / "2026-12-30-2").symlink_to(self.id)
        self.assertEqual(self.see()["run_id"], self.id)
        self.assertEqual(run.start(self.ws, self.made["id"], 1)["run_id"], "2026-12-30-3")

    def test_a_damaged_run_is_given_up_without_touching_it(self):
        self.journal().write_bytes(b"".join(self.damages()["not JSON"]))
        body = self.journal().read_bytes()
        other = self.approved()
        error = self.assertCode("conflict", run.start, self.ws, other["id"], 1)
        self.assertIn(f"doughjo run abandon {self.id}", error.message)
        before = files(self.ws.root)
        for data in ([], "x", None, {"why": "x"}, {"reason": 5}):
            with self.subTest(data=data):
                self.assertCode("invalid", run.abandon, self.ws, self.id, {"data": data})
                self.assertEqual(files(self.ws.root), before)
        told = run.abandon(self.ws, self.id, {"data": {"reason": "file broken"}})
        self.assertEqual((told["status"], told["damaged"]), ("abandoned", True))
        self.assertEqual(self.journal().read_bytes(), body)
        marker = json.loads(self.journal().with_name("abandoned.json").read_text())
        self.assertEqual((marker["reason"], marker["line"], marker["recorded_at"]),
                         ("file broken", 2, self.clock))
        before = files(self.ws.root)
        self.assertTrue(self.data("run", "abandon", self.id)["damaged"])
        self.assertEqual(files(self.ws.root), before)
        damaged, self.id = self.id, run.start(self.ws, other["id"], 1)["run_id"]
        seen = self.see()
        self.assertEqual(seen["run_id"], "2026-12-30-2")
        self.assertEqual([(w["code"], w["values"]["run_id"]) for w in seen["warnings"]],
                         [("run_damaged", damaged)])

    def test_a_run_repaired_after_it_was_given_up_stays_so(self):
        good = self.journal().read_bytes()
        self.journal().write_bytes(b"{\n" + good)
        run.abandon(self.ws, self.id)
        self.journal().write_bytes(good)
        self.assertEqual(self.see()["status"], "abandoned")
        self.assertRefused("illegal_transition", "paused")

    def test_a_damaged_run_that_was_over_stands_in_no_ones_way(self):
        self.tell("abandoned")
        lines = self.journal().read_bytes().splitlines(keepends=True)
        self.journal().write_bytes(b"".join([lines[0], b"{oops\n", *lines[2:]]))
        self.assertCode("not_found", self.see)
        other = self.approved()
        self.assertTrue(run.start(self.ws, other["id"], 1)["created"])


if __name__ == "__main__":
    unittest.main()
