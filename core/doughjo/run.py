"""Runs: starting one, recording what happens in it, and reading it back.

``runs/<id>/`` holds ``plan.json``, the approved plan, and ``events.jsonl``, the record.
``snapshot.json`` repeats what they amount to, for people who look; nothing here reads it.
``abandoned.json`` is there only for a run whose journal was damaged when it was given up.

A record is ``id``, ``seq``, ``type``, ``recorded_at``, ``occurred_at``, ``time_precision``,
``step_id`` and ``data``, and where it applies ``late``, ``after_run`` (an observation added
when the run was over), ``time_given`` (what a time was worked out from: ``"now"`` or
``{"minutes_ago": 10}``) and ``batch`` (see ``journal``).
``events`` says what an event may hold, ``state`` what a record does, ``deviation`` what the
planner thinks of a change, and ``status`` what is shown of it all.
"""

import contextlib
import hashlib
import os
import shutil
import stat
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import journal, jsonio, paths, plan as plans, state as states, timeutil
from . import workspace as workspaces
from .deviation import said_about
from .errors import DoughjoError
from .events import (Clock, contradicts, invalid, is_repeat, request_of, resolved, stated_time,
                     text, warning)
from .workspace import Workspace, unknown

MAX_RECORD = 64 * 1024
MAX_ATTACHMENT = 25 * 1024 * 1024
_STAGING = ".new-"
_EVENTS, _MARKER = "events.jsonl", "abandoned.json"
_UNREADABLE = (KeyError, TypeError, ValueError, IndexError, AttributeError, StopIteration)


# --- reading ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Run:
    id: str
    path: Path
    plan: dict
    journal: journal.Journal
    state: dict

    @property
    def records(self) -> list:
        return self.journal.records

    @property
    def unfinished(self) -> bool:
        return self.state["status"] not in states.OVER


def _path(ws: Workspace, run_id: str) -> Path:
    path = paths.contained(ws.root, f"runs/{paths.check_id(run_id, 'a run id')}")
    if not path.is_dir():
        raise DoughjoError("not_found", f"there is no run {run_id!r}")
    return path


def _plan_of(ws: Workspace, run_id: str, records: list) -> dict:
    plan = ws.read(f"runs/{run_id}/plan.json")
    if plan is None or not records:
        raise invalid("plan.json is missing" if plan is None else "it has no first record")
    if jsonio.digest(plan) != records[0]["data"]["approval"]["plan_digest"]:
        raise invalid("plan.json is not the plan that was approved")
    return plan


def _replayed(plan: dict, records: list) -> tuple:
    """``(state, damage)``: as far as the records can be followed."""
    state, seen = None, set()
    for number, record in enumerate(records, 1):
        try:
            if record["seq"] != number or record["id"] in seen:
                raise invalid("the record is out of order or there twice")
            timeutil.parse(record["recorded_at"])
            seen.add(record["id"])
            state = (states.replay(plan, [record]) if state is None else
                     states.advance(state, plan, record))
        except (DoughjoError, *_UNREADABLE) as error:
            said = error.message if isinstance(error, DoughjoError) else "a part is missing"
            return state, {"line": number, "problem": said}
    return state, None


def load(ws: Workspace, run_id: str) -> Run:
    """The run as its journal tells it; ``corrupt``, with what can be read, if it is damaged."""
    path = _path(ws, run_id)
    state = None
    try:
        read = journal.read(paths.contained(path, _EVENTS))
        plan = _plan_of(ws, run_id, read.records)
        state, damage = _replayed(plan, read.records)
        damage = damage or read.damage
    except (DoughjoError, *_UNREADABLE) as error:
        problem = error.message if isinstance(error, DoughjoError) else "a part is missing"
        damage = {"line": None, "problem": problem}
    marker = _marker(ws, run_id)
    if damage:
        raise _damaged(run_id, damage, state, marker)
    if marker:  # the journal was damaged once, and someone has repaired it since
        state = {**state, "status": states.ABANDONED, "ended": dict(states.UNKNOWN_TIME)}
    return Run(run_id, path, plan, read, state)


def _marker(ws: Workspace, run_id: str) -> dict | None:
    with contextlib.suppress(DoughjoError):
        return ws.read(f"runs/{run_id}/{_MARKER}")
    return {"damaged": True}  # its being there is what counts


def _damaged(run_id: str, damage: dict, state: dict | None, marker) -> DoughjoError:
    at = "" if damage["line"] is None else f" at line {damage['line']} of {_EVENTS}"
    readable = None if state is None else {
        "state_version": state["state_version"], "status": state["status"],
        "current_step": state["current"], "last_recorded_at": state["last_recorded_at"]}
    said = ("It was abandoned." if marker else
            "Nothing was changed. Repair the file from a copy, or give the run up with "
            f"'doughjo run abandon {run_id}', which leaves the file as it is")
    return DoughjoError(
        "corrupt", f"the run {run_id!r} is damaged{at}: {damage['problem']}. {said}",
        {"run_id": run_id, **damage, "readable_before_it": readable,
         "abandoned": marker is not None})


def _may_be_active(ws: Workspace, run_id: str) -> bool:
    """Whether a damaged run may not have been over: its last line, if it can be read, says."""
    if _marker(ws, run_id):
        return False
    with contextlib.suppress(DoughjoError, OSError, *_UNREADABLE):
        body = paths.contained(ws.root, f"runs/{run_id}/{_EVENTS}").read_bytes()
        last = jsonio.decode(body.rstrip(b"\n").rpartition(b"\n")[2])
        return last["type"] not in states.OVER and not last.get("after_run")
    return True


def load_all(ws: Workspace) -> tuple:
    """``(runs, damaged)``, oldest first. A damaged run is named and never stops the others:
    ``{"run_id", "problem", "may_be_active"}``.
    """
    runs, damaged = [], []
    for run_id in _ids(ws):
        try:
            runs.append(load(ws, run_id))
        except DoughjoError as error:
            damaged.append({"run_id": run_id, "problem": error.message,
                            "may_be_active": _may_be_active(ws, run_id)})
    return runs, damaged


def plan_list(ws: Workspace, language: str) -> dict:
    """Every revision of every plan, the newest first, with the runs that used it.

    A plan that is damaged is named among the ``damaged``, as is a run that nobody can tell the
    plan of.
    """
    used, listed, damaged = {}, [], []
    for run_id in _ids(ws):
        try:
            plan = ws.read(f"runs/{run_id}/plan.json")
            used.setdefault((plan["id"], plan["revision"]), []).append(run_id)
        except (DoughjoError, *_UNREADABLE):
            damaged.append({"run_id": run_id, "problem": "it cannot be read which plan it used"})
    for plan_id, revision in plans.stored(ws):
        try:
            record = plans.get(ws, plan_id, revision)
            plan, recipe = record["plan"], record["plan"]["recipe"]
            listed.append((timeutil.parse(plan["created_at"]), {
                "id": plan_id, "revision": revision, "approved": record["approval"] is not None,
                "title": plans._text(recipe["title"], language),
                "target": plans._text(recipe["goal"], language),
                "created_at": plan["created_at"], "runs": used.get((plan_id, revision), [])}))
        except (DoughjoError, *_UNREADABLE) as error:
            damaged.append({"id": plan_id, "revision": revision, "problem": (
                error.message if isinstance(error, DoughjoError) else "a part is missing")})
    listed.sort(key=lambda entry: (entry[0], entry[1]["revision"]), reverse=True)
    return {"plans": [shown for _, shown in listed], "damaged": damaged}


def _ids(ws: Workspace) -> list:
    def by_number(run_id):
        date, _, number = run_id.rpartition("-")
        return (date, int(number)) if number.isdecimal() else (run_id, 0)
    found = workspaces._children(paths.contained(ws.root, "runs"))
    return sorted((entry.name for entry in found
                   if paths._ID.fullmatch(entry.name) and entry.is_dir()
                   and not entry.is_symlink()), key=by_number)


def find(ws: Workspace, run_id: str | None = None) -> tuple:
    """``(run, damaged)``: the run named, else the unfinished one, else the newest."""
    if run_id is not None:
        return load(ws, run_id), []
    runs, damaged = load_all(ws)
    unfinished = [run for run in runs if run.unfinished]
    if len(unfinished) > 1:
        raise DoughjoError("conflict", "several runs are not finished: "
                           f"{', '.join(run.id for run in unfinished)}; name one")
    if unfinished:
        return unfinished[0], damaged
    doubtful = [entry for entry in damaged if entry["may_be_active"]]
    if doubtful:
        raise DoughjoError("corrupt", doubtful[0]["problem"], damaged)
    if not runs:
        raise DoughjoError("not_found", "there is no run yet; 'doughjo run start' begins one",
                           damaged)
    return runs[-1], damaged


# --- recording -------------------------------------------------------------------------

def _record(request: dict, state: dict, clock: Clock) -> dict:
    data = request["data"]
    if "times" in data:
        data = {**data, "times": {step_id: resolved(stated, clock, state)
                                  for step_id, stated in data["times"].items()}}
    after_run = state["status"] in states.OVER and request["type"] == "observation"
    # What was at an earlier time, or after the run, need not be of the step that is current.
    step_id = request["step_id"] or (
        None if request["late"] or after_run else state["current"])
    record = {"id": request["id"] or f"e-{uuid.uuid4().hex[:12]}",
              "seq": state["state_version"] + 1, "type": request["type"],
              "recorded_at": clock.text, "step_id": step_id,
              "data": data, **resolved(request["stated"], clock, state)}
    if request["late"]:
        record["late"] = True
    if after_run:
        record["after_run"] = True
    if len(jsonio.dumps(record).encode("utf-8")) > MAX_RECORD:
        raise invalid(f"an event has at most {MAX_RECORD} bytes")
    return record


def clock_warnings(record: dict, clock: Clock, state: dict) -> list:
    """What became of a time or a step that could not be recorded as it was meant."""
    said = []
    steps = [step_id for step_id, value in record["data"].get("times", {}).items()
             if "time_given" in value]
    if ("time_given" in record or steps) and not clock.wrong and contradicts(clock, state):
        last = states.latest_known(state)["occurred_at"]
        lost = ["of this record"] if "time_given" in record else []
        lost += [f"given for {step_id!r}" for step_id in steps]
        said.append(warning(
            "clock_contradicts", f"this computer's clock says {clock.text}, and something is "
            f"known to have been at {last}. The time {' and the time '.join(lost)} is kept as "
            "unknown: ask what time it is", now=clock.text, last_known=last, steps=steps))
    if record.get("late") and record["step_id"] is None and (
            "preparation_id" not in record["data"]):
        said.append(warning(
            "step_not_named", "it is recorded without a step, since it was late and named none"))
    return said


def _torn_message(moved: str | None, tail: bytes) -> dict:
    said = tail[:300].decode("utf-8", "replace")
    where = f"It is kept in {moved}" if moved else "The next record will move it aside"
    return warning("record_cut_off", "the last record was cut off before it was complete, so it "
                   f"does not count. {where}. Ask what happened last", file=moved,
                   text=jsonio.visible(said))


def torn_warnings(run: Run) -> list:
    return [_torn_message(None, run.journal.tail)] if run.journal.tail else []


def append(ws: Workspace, run_id: str, events, expect_version: int | None = None) -> dict:
    """Record one event, or a list of them completely or not at all.

    An event whose id is there already with the same content has no effect.
    """
    return _append(ws, run_id, events, expect_version)


CORRECTED = "to correct when the step after it began"  # the reason if no other is given


def correct_start(ws: Workspace, run_id: str, step_id: str, given: dict,
                  reason: str | None = None, expect_version: int | None = None) -> dict:
    """Give the beginning of the current step another time, or none, completely or not at all.

    What ended the step before it is taken back and recorded again with the time in ``given``,
    which may also have an ``id``. A step that was skipped stays skipped.
    """
    run = load(ws, run_id)
    state, current = run.state, run.state["current"]
    if step_id not in states.order(run.plan):
        raise invalid(f"there is no step {step_id!r:.80}; the steps are "
                       f"{', '.join(states.order(run.plan))}")
    known = next((r for r in run.records if r["id"] == given.get("id")), None)
    if known is not None:  # it has no effect if it asks for the same
        if known.get("batch") != [2, 2] or run.records[known["seq"] - 2][
                "type"] != "step_reopened":
            raise DoughjoError("conflict", f"the event id {known['id']!r} is used already, for "
                               "something else")
        again = {"type": known["type"], "data": _asked_for(known["data"]), "step_id": (
            step_id if known["type"] == "reconciled" else known["step_id"])}
        return append(ws, run_id, {**given, **again})
    version = state["state_version"]
    if expect_version not in (None, version):
        raise DoughjoError("conflict", f"the run is at version {version}, not {expect_version}; "
                           "read its status again")
    if not run.unfinished or current is None:
        raise DoughjoError("illegal_transition", "no step is under way")
    if step_id != current:
        raise DoughjoError("illegal_transition", f"the current step is {current!r}, and only "
                           "when it began can be corrected")
    if not state["ends"]:
        raise DoughjoError("illegal_transition", f"{current!r} is the first step and began with "
                           "the run; record an observation of kind 'correction' instead")
    last = state["ends"][-1]
    ended = run.records[last["seq"] - 1]
    if ended["type"] == "step_skipped":
        again = {"type": "step_skipped", "step_id": ended["step_id"], "data": ended["data"]}
    else:
        data = {"reason": unknown("not_asked")}
        if ended["type"] == "reconciled":
            data = _asked_for(ended["data"])
            data.get("times", {}).pop(last["steps"][-1], None)  # it is what is corrected
        again = {"type": "reconciled", "step_id": current, "data": data}
    result = append(ws, run_id, [
        {"type": "step_reopened", "step_id": last["steps"][0],
         "data": {"reason": reason or CORRECTED}}, {**given, **again}], version)
    lost = [change for change in load(ws, run_id).state["not_applied"]
            if change["step_id"] == current and change not in state["not_applied"]]
    if lost:
        result["warnings"].append(warning(
            "report_not_applied", f"what was reported of {current!r} before does not count for "
            "it any more: " + ", ".join(change["field"] for change in lost)
            + ". If it still holds, record it again",
            changes=[{key: change[key] for key in ("step_id", "field")} for change in lost]))
    return result


def _asked_for(data: dict) -> dict:
    """The data of a record in the form in which it can be asked for again."""
    if "times" not in data:
        return dict(data)
    return {**data, "times": {
        step_id: {key: value[key] for key in ("occurred_at", "time_precision")}
        for step_id, value in data["times"].items() if value["occurred_at"] is not None}}


def _append(ws: Workspace, run_id: str, events, expect_version=None, attachment=None) -> dict:
    events = events if isinstance(events, list) else [events]
    if not events:
        raise invalid("there is no event to record")
    with ws.lock():
        run = load(ws, run_id)
        clock = Clock(ws.now(), run.state)
        state, new, warnings, answered = run.state, [], [], []
        known = {record["id"]: record for record in run.records}
        for index, event in enumerate(events):
            try:
                request = request_of(run.plan, event)
                record = known.get(request["id"])
                if attachment:
                    request["data"]["attachment"] = attachment.facts
                if record is None:
                    if not new and expect_version not in (None, run.state["state_version"]):
                        raise DoughjoError(
                            "conflict", f"the run is at version {run.state['state_version']}, "
                            f"not {expect_version}; read its status again")
                    corrects = request["data"].get("corrects")
                    if corrects is not None and corrects not in known:
                        raise DoughjoError("not_found", f"there is no event {corrects!r:.80}")
                    record = _record(request, state, clock)
                    after = states.advance(state, run.plan, record)
                    warnings += (clock_warnings(record, clock, state)
                                 + said_about(ws, run.plan, record, state, after, clock))
                    state = after
                    known[record["id"]] = record
                    new.append(record)
                elif not is_repeat(record, request):
                    raise DoughjoError("conflict", f"the event id {record['id']!r} is used "
                                       "already, for something else")
            except DoughjoError as error:
                if len(events) == 1:
                    raise
                raise DoughjoError(error.code, f"event {index + 1} of {len(events)}: "
                                   f"{error.message}. None was recorded", error.details) from None
            answered.append(record)
        if new:
            if attachment:
                attachment.store(ws)
            warnings = clock.warnings() + warnings + _write(run, new, state)
    return {"run_id": run_id, "state_version": state["state_version"], "warnings": warnings,
            "recorded": [{key: record[key] for key in (
                "id", "seq", "type", "occurred_at", "time_precision")} for record in answered]}


def _write(run: Run, new: list, state: dict) -> list:
    if len(new) > 1:
        for number, record in enumerate(new, 1):
            record["batch"] = [number, len(new)]
    moved = journal.append(run.path / _EVENTS, run.journal, new)
    warnings = [_torn_message(moved.name, run.journal.tail)] if moved else []
    return warnings + _write_snapshot(run.path, state)


def _write_snapshot(path: Path, state: dict) -> list:
    """The record is safe already, so a snapshot that cannot be written is only said."""
    try:
        jsonio.write_atomic(path / "snapshot.json", {
            "note": "derived from events.jsonl; doughjo does not read it", "state": state})
    except (OSError, DoughjoError) as error:
        return [warning("snapshot_not_written", f"the snapshot could not be written: {error}. "
                        "The record is complete; 'doughjo run rebuild' writes it again")]
    return []


def rebuild(ws: Workspace, run_id: str) -> dict:
    """Write the snapshot of a run again from its journal."""
    with ws.lock():
        run = load(ws, run_id)
        warnings = torn_warnings(run) + _write_snapshot(run.path, run.state)
    return {"run_id": run_id, "state_version": run.state["state_version"], "warnings": warnings}


# --- starting and giving up ------------------------------------------------------------

def start(ws: Workspace, plan_id: str, revision: int, event_id: str | None = None,
          **time) -> dict:
    """Begin a run of an approved plan. For the plan being run already, nothing happens."""
    if event_id is not None:
        paths.check_id(event_id, "an event id")
    stated = stated_time(time)
    with ws.lock():
        runs, damaged = load_all(ws)
        for run in runs:
            same = (run.plan["id"], run.plan["revision"]) == (plan_id, revision)
            if event_id is not None and run.records[0]["id"] == event_id and not same:
                raise DoughjoError("conflict", f"the event id {event_id!r} started the run "
                                   f"{run.id!r} of another plan")
            if same and (run.unfinished or run.records[0]["id"] == event_id):
                return {"run_id": run.id, "created": False, "warnings": []}
        for run in runs:
            if run.unfinished:
                raise DoughjoError(
                    "conflict", f"the run {run.id!r} is not finished: finish or abandon it "
                    "before another is started", {"run_id": run.id})
        doubtful = [entry for entry in damaged if entry["may_be_active"]]
        if doubtful:
            raise DoughjoError(
                "conflict", f"the run {doubtful[0]['run_id']!r} may still be going on, but it "
                f"cannot be read. {doubtful[0]['problem']}", doubtful)
        plan = plans.load_approved(ws, plan_id, revision)
        errors = [f for f in plans.check_now(ws, plan) if f["level"] == "error"]
        if errors:
            raise DoughjoError(
                "illegal_transition", f"the plan does not fit what the profile says now: "
                f"{errors[0]['message']}. Change what is wrong, or approve a new revision",
                errors)
        clock = Clock(ws.now(), None)
        record = {"id": event_id or f"e-{uuid.uuid4().hex[:12]}", "seq": 1,
                  "type": "run_started", "recorded_at": clock.text,
                  "step_id": plan["steps"][0]["id"],
                  "data": {"approval": plans.get(ws, plan_id, revision)["approval"]},
                  **resolved(stated, clock, None)}
        run_id, path = _create(ws, clock.now, plan, record)
        warnings = _write_snapshot(path, states.replay(plan, [record]))
    return {"run_id": run_id, "created": True, "warnings": warnings}


def _create(ws: Workspace, now: datetime, plan: dict, record: dict) -> tuple:
    """Make the directory of a run under another name, then rename it into place."""
    runs = ws.directory("runs")
    taken = [entry.name for entry in runs.iterdir()]
    for entry in runs.iterdir():
        if entry.name.startswith(_STAGING):  # left by a start that was cut short
            shutil.rmtree(entry, ignore_errors=True)
    date = now.date().isoformat()
    numbers = [int(name.removeprefix(f"{date}-")) for name in taken
               if name.startswith(f"{date}-") and name.removeprefix(f"{date}-").isdecimal()]
    run_id = f"{date}-{max(numbers, default=0) + 1}"
    staging = Path(tempfile.mkdtemp(prefix=_STAGING, dir=runs))
    try:
        jsonio.write_atomic(staging / "plan.json", plan)
        journal.write_bytes(staging / _EVENTS, jsonio.dumps(record).encode("utf-8") + b"\n")
        os.rename(staging, runs / run_id)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    jsonio._sync_directory(runs)
    return run_id, runs / run_id


def abandon(ws: Workspace, run_id: str, event: dict | None = None,
            expect_version: int | None = None) -> dict:
    """Give a run up. A damaged one is marked so in a file beside its journal."""
    event = {**(event or {}), "type": "abandoned"}
    try:
        load(ws, run_id)
    except DoughjoError as error:
        if error.code != "corrupt":
            raise
        return _abandon_damaged(ws, run_id, event)
    return append(ws, run_id, event, expect_version)


def _abandon_damaged(ws: Workspace, run_id: str, event: dict) -> dict:
    data = event.get("data", {})
    if not isinstance(data, dict) or set(data) - {"reason"}:
        raise invalid("data of abandoned is an object that may have reason")
    reason = data.get("reason")
    if "reason" in data:
        text(reason, "reason")
    stated = stated_time(event)
    with ws.lock():
        path = _path(ws, run_id)
        if _marker(ws, run_id) is None:
            digest = None
            with contextlib.suppress(OSError):
                digest = hashlib.sha256((path / _EVENTS).read_bytes()).hexdigest()
            try:
                load(ws, run_id)
                raise DoughjoError("conflict", f"the run {run_id!r} can be read again; try again")
            except DoughjoError as error:
                if error.code != "corrupt":
                    raise
                jsonio.write_once(path / _MARKER, {
                    "run_id": run_id, "recorded_at": ws.now(), "reason": reason,
                    "problem": error.details["problem"], "line": error.details["line"],
                    "journal_digest": digest,
                    **resolved(stated, Clock(ws.now(), None), None)})
    return {"run_id": run_id, "status": states.ABANDONED, "damaged": True, "warnings": []}


# --- attachments -----------------------------------------------------------------------

def _image_type(body: bytes) -> str | None:
    if body.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "webp"
    if body[4:8] == b"ftyp" and body[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis",
                                               b"mif1", b"msf1"):
        return "heic"
    return None


class _Attachment:
    def __init__(self, path):
        try:  # not a pipe, which would wait for ever, and not a link to something else
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            raise DoughjoError("not_found", f"no such file: {path}") from None
        except OSError as error:
            raise invalid(f"cannot read {path}: {error.strerror}") from None
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            raise invalid(f"not a regular file: {path}")
        with os.fdopen(descriptor, "rb") as stream:
            self.body = stream.read(MAX_ATTACHMENT + 1)
        if len(self.body) > MAX_ATTACHMENT:
            raise invalid(f"an attachment has at most {MAX_ATTACHMENT // 1024 ** 2} MiB")
        kind = _image_type(self.body)
        if kind is None:
            raise invalid(f"{path} is not a picture of type jpg, png, heic or webp")
        digest = hashlib.sha256(self.body).hexdigest()
        self.facts = {"file": f"{digest}.{kind}", "bytes": len(self.body)}

    def store(self, ws: Workspace) -> None:
        target = ws.directory("attachments") / self.facts["file"]
        if not target.exists():
            journal.write_bytes(target, self.body)


def attach(ws: Workspace, run_id: str, path, given: dict | None = None,
           expect_version: int | None = None) -> dict:
    """Copy a picture into ``attachments/`` and record that it was handed over.

    When it was taken is not known: neither the file nor this moment says so.
    """
    given = given or {}
    other = sorted(set(given) - {"id", "step_id", "note"})
    if other:
        raise invalid(f"an attachment takes id, step_id and note, not {other[0]!r:.80}")
    data = {"kind": "photo", **({"note": given["note"]} if "note" in given else {})}
    event = {"type": "observation", "data": data,
             **{key: given[key] for key in ("id", "step_id") if key in given}}
    return _append(ws, run_id, event, expect_version, _Attachment(path))
