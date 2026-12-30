"""What a run has come to: the records of its journal applied to its plan, in order.

``replay`` is a pure function of the plan and the records, so it gives the same state at any
time and on any computer. A moment is ``{"occurred_at", "time_precision"}``, with ``None`` and
``unknown`` for a time nobody knows; a record's own time is one.
"""

import copy
from datetime import datetime, timedelta

from . import timeutil
from .errors import DoughjoError

ACTIVE, PAUSED, FINISHED, ABANDONED = "active", "paused", "finished", "abandoned"
OVER = (FINISHED, ABANDONED)
UNKNOWN_TIME = {"occurred_at": None, "time_precision": "unknown"}
# Clocks are read and set by people and networks: this much apart is the same time.
TOLERANCE = timedelta(minutes=2)
# What may be told late. The end of a step is told late with "reconciled" instead.
MAY_BE_LATE = ("observation", "preparation_started", "preparation_done", "deviation_reported")


def _illegal(message: str) -> DoughjoError:
    return DoughjoError("illegal_transition", message)


def moment(record: dict) -> dict:
    return {key: record[key] for key in UNKNOWN_TIME}


def when(value: dict | None) -> datetime | None:
    """The time of a moment, ``None`` if it is not known."""
    known = value is not None and value["occurred_at"] is not None
    return timeutil.parse(value["occurred_at"]) if known else None


# --- replay ----------------------------------------------------------------------------

def begin(plan: dict, record: dict) -> dict:
    """The state after ``run_started``."""
    started = moment(record)
    return {
        "status": ACTIVE, "state_version": record["seq"], "started": started,
        "ended": None, "current": plan["steps"][0]["id"],
        "last_recorded_at": record["recorded_at"],
        "latest_known": None if when(started) is None else started,
        "steps": {step["id"]: {"status": "pending", "ended": None} for step in plan["steps"]},
        "preparations": {item["id"]: {"status": "open", "started": None, "done": None}
                         for item in plan["preparations"]},
        "deviations": {}, "changes": [],
        "not_applied": [],  # reported of steps still to come
    }


def replay(plan: dict, records: list) -> dict:
    if not records or records[0]["type"] != "run_started":
        raise DoughjoError("invalid", "the journal does not begin with run_started")
    state = begin(plan, records[0])
    for record in records[1:]:
        state = advance(state, plan, record)
    return state


def advance(state: dict, plan: dict, record: dict) -> dict:
    """The state after one more record; ``illegal_transition`` or ``invalid`` if it cannot
    follow. ``state`` itself is left as it is.
    """
    if state["status"] in OVER:
        raise _illegal(f"the run is {state['status']}; nothing more can be recorded in it")
    state = copy.deepcopy(state)
    _check_order(state, record)
    _EFFECTS[record["type"]](state, plan, record)
    state["state_version"] = record["seq"]
    state["last_recorded_at"] = record["recorded_at"]
    if record["occurred_at"] is not None and not record.get("late"):
        state["latest_known"] = moment(record)
    return state


def _check_order(state: dict, record: dict) -> None:
    if record.get("late") and record["type"] not in MAY_BE_LATE:
        raise DoughjoError("invalid", f"{record['type']} cannot be marked late; record "
                           "'reconciled' for a step that was over earlier")
    given, known = when(record), when(state["latest_known"])
    if given is None or known is None or given >= known or record.get("late") or (
            record["type"] == "reconciled"):
        return
    way = ('mark it with "late": true' if record["type"] in MAY_BE_LATE else
           "leave the time out if it is not certain, or record 'reconciled'")
    raise DoughjoError(
        "invalid", f"the time {record['occurred_at']} is before the last known time, "
        f"{state['latest_known']['occurred_at']}. If it is right, {way}",
        {"given": record["occurred_at"], "last_known": state["latest_known"]["occurred_at"]})


def order(plan: dict) -> list:
    return [step["id"] for step in plan["steps"]]


def is_over(state: dict, step_id: str) -> bool:
    return state["steps"][step_id]["status"] in ("completed", "skipped")


def is_settled(state: dict, plan: dict, ident: str) -> bool:
    """Whether a change to this step or preparation would come too late."""
    if ident in state["steps"]:
        return is_over(state, ident)
    served = next(p["before_step"] for p in plan["preparations"] if p["id"] == ident)
    return state["preparations"][ident]["status"] == "done" or is_over(state, served)


_CORRECTION = ("A run does not go back: a wrong record is corrected with an observation of "
               "kind 'correction'")


def _end_step(state: dict, plan: dict, record: dict, status: str, **more) -> None:
    current, named = state["current"], record["step_id"]
    if named != current:
        if current is None:
            raise _illegal(f"every step is over, {named!r} too; the run can be finished")
        if is_over(state, named):
            raise _illegal(f"{named!r} is over already; the current step is {current!r}. "
                           f"{_CORRECTION}")
        raise _illegal(
            f"the current step is {current!r}, not {named!r}. If the steps before {named!r} are "
            "done, record 'reconciled' with the step that is being done now")
    state["steps"][current] = {"status": status, "ended": moment(record), **more}
    ids = order(plan)
    following = ids.index(current) + 1
    state["current"] = ids[following] if following < len(ids) else None


def _completed(state, plan, record):
    _end_step(state, plan, record, "completed", basis=record["data"]["basis"])


def _skipped(state, plan, record):
    reason = record["data"].get("reason")
    step = next((s for s in plan["steps"] if s["id"] == state["current"]), None)
    if (step and step["id"] == record["step_id"] and not step["optional"] and reason is None):
        raise _illegal(f"{step['id']!r} is not optional, so skipping it needs a reason")
    _end_step(state, plan, record, "skipped", reason=reason)


def _reconciled(state, plan, record):
    ids, current, named = order(plan), state["current"], record["step_id"]
    if current is None or ids.index(named) < ids.index(current):
        raise _illegal(f"{named!r} is over already. {_CORRECTION}")
    if named == current:
        raise _illegal(f"{named!r} is the current step already")
    passed = ids[ids.index(current):ids.index(named)]
    times = record["data"].get("times", {})
    other = sorted(set(times) - set(passed))
    if other:
        raise DoughjoError("invalid", f"times are given for the steps passed over, "
                           f"{', '.join(map(repr, passed))}, and {other[0]!r} is not one")
    ends = {step_id: moment(times.get(step_id, UNKNOWN_TIME)) for step_id in passed}
    if record["occurred_at"] is not None:
        # That a step began is that the one before it ended, so one time says both.
        if ends[passed[-1]]["occurred_at"] is not None:
            raise DoughjoError("invalid", f"the end of {passed[-1]!r} is the time {named!r} "
                               "began: give it once, in times or as the time of the event")
        ends[passed[-1]] = moment(record)
    before = None
    for step_id in passed:
        end = when(ends[step_id])
        if end is not None and before is not None and end < before:
            raise DoughjoError("invalid", f"the end given for {step_id!r} is before that of a "
                               "step before it")
        before = end or before
        state["steps"][step_id] = {"status": "completed", "ended": ends[step_id],
                                   "basis": "reconciled"}
    known = [ends[step_id] for step_id in passed if ends[step_id]["occurred_at"] is not None]
    if known:
        state["latest_known"] = known[-1]
    state["current"] = named


def _preparation(status):
    def effect(state, plan, record):
        # The last word counts: what is heated may be switched off by mistake.
        entry = state["preparations"][record["data"]["preparation_id"]]
        entry["status"] = status
        entry[status] = moment(record)
        if status == "started":
            entry["done"] = None
    return effect


def _nothing(state, plan, record):
    pass


def _proposed(state, plan, record):
    _refuse_settled(state, plan, record["data"]["changes"])
    state["deviations"][record["id"]] = {
        "status": "open", "reason": record["data"]["reason"],
        "changes": record["data"]["changes"]}


def _refuse_settled(state, plan, changes):
    for change in changes:
        if is_settled(state, plan, change["step_id"]):
            raise _illegal(f"{change['step_id']!r} is over, so it cannot be changed any more; "
                           "record what was done with 'deviation_reported'")


def open_proposal(state: dict, proposal_id: str) -> dict:
    proposal = state["deviations"].get(proposal_id)
    if proposal is None or proposal["status"] == "reported":
        raise DoughjoError("not_found", f"there is no proposed deviation {proposal_id!r}")
    if proposal["status"] != "open":
        raise _illegal(f"the deviation {proposal_id!r} is {proposal['status']} already")
    return proposal


def _approved(state, plan, record):
    proposal_id = record["data"]["proposal_id"]
    proposal = open_proposal(state, proposal_id)
    _refuse_settled(state, plan, proposal["changes"])
    proposal["status"] = "approved"
    _forget_reports(state, proposal["changes"])
    state["changes"] += [{**change, "by": "approved", "deviation": proposal_id}
                         for change in proposal["changes"]]


def _rejected(state, plan, record):
    open_proposal(state, record["data"]["proposal_id"])["status"] = "rejected"


def later_changes(state: dict, changes: list) -> list:
    """Those of ``changes`` that are of a step still to come, which only approval changes."""
    return [change for change in changes
            if change["step_id"] in state["steps"] and change["step_id"] != state["current"]
            and not is_over(state, change["step_id"])]


def _forget_reports(state, changes):
    """What is said or agreed now takes the place of what was reported before."""
    named = {(change["step_id"], change["field"]) for change in changes}
    state["not_applied"] = [change for change in state["not_applied"]
                            if (change["step_id"], change["field"]) not in named]


def _reported(state, plan, record):
    changes = record["data"].get("changes", [])
    later = later_changes(state, changes)
    state["deviations"][record["id"]] = {
        "status": "reported", "statement": record["data"]["statement"], "changes": changes}
    _forget_reports(state, changes)
    for change in changes:
        state["not_applied" if change in later else "changes"].append(
            {**change, "by": "reported", "deviation": record["id"]})


def _paused(state, plan, record):
    if state["status"] == PAUSED:
        raise _illegal("the run is paused already")
    state["status"] = PAUSED


def _resumed(state, plan, record):
    if state["status"] != PAUSED:
        raise _illegal("the run is not paused")
    state["status"] = ACTIVE


def _finished(state, plan, record):
    if state["current"] is not None:
        still = [step_id for step_id in order(plan) if not is_over(state, step_id)]
        raise _illegal(f"the run cannot be finished: {len(still)} step(s) are not over, the "
                       f"current one is {state['current']!r}. Complete or skip them, or "
                       "abandon the run")
    state.update(status=FINISHED, ended=moment(record))


def _abandoned(state, plan, record):
    state.update(status=ABANDONED, ended=moment(record))


def _started_again(state, plan, record):
    raise _illegal("the run has started already")


_EFFECTS = {
    "run_started": _started_again, "step_completed": _completed, "step_skipped": _skipped,
    "reconciled": _reconciled, "preparation_started": _preparation("started"),
    "preparation_done": _preparation("done"), "observation": _nothing,
    "deviation_proposed": _proposed, "deviation_approved": _approved,
    "deviation_rejected": _rejected, "deviation_reported": _reported, "paused": _paused,
    "resumed": _resumed, "finished": _finished, "abandoned": _abandoned,
}
TYPES = tuple(_EFFECTS)


# --- elapsed time ----------------------------------------------------------------------

def _least_precise(*moments) -> str:
    return max((m["time_precision"] for m in moments), key=timeutil.PRECISIONS.index)


def between(start: dict, end: dict) -> dict:
    """``timeutil.elapsed`` of two moments."""
    return timeutil.elapsed(when(start), when(end), _least_precise(start, end))


def is_behind(state: dict, now: datetime) -> bool:
    """Whether this computer's clock says a time before what is recorded already."""
    return timeutil.parse(state["last_recorded_at"]) - now > TOLERANCE


def since(start: dict | None, state: dict, now: datetime) -> dict:
    """The time from the moment ``start`` until now."""
    unknown = {"minutes": None, "precision": "unknown"}
    if when(start) is None:
        return {**unknown, "reason": "start time is unknown"}
    if is_behind(state, now):
        return {**unknown, "reason": f"this computer's clock says {now.isoformat()}, which is "
                f"before the last record, {state['last_recorded_at']}"}
    at = when(start)
    if timedelta() < at - now <= TOLERANCE:  # said a moment ahead of this clock
        at = now
    return timeutil.elapsed(at, now, start["time_precision"])


def began(state: dict, plan: dict, step_id: str) -> dict:
    """The moment a step began: when the one before it ended, or the run started."""
    index = order(plan).index(step_id)
    if index == 0:
        return state["started"]
    return state["steps"][order(plan)[index - 1]]["ended"] or UNKNOWN_TIME


def elapsed(state: dict, plan: dict, now: datetime) -> dict:
    """The time in the current step: minutes, or null with a reason and maybe ``at_most``.

    A pause changes nothing about it. ``at_most`` counts from the last known end of an
    earlier step, which the current one cannot have begun before.
    """
    step_id = state["current"]
    nothing = {"minutes": None, "precision": "unknown", "since": None, "at_most": None}
    if step_id is None or state["status"] in OVER:
        return {**nothing, "reason": "no step is current"}
    start = began(state, plan, step_id)
    passed = since(start, state, now)
    if when(start) is not None:
        return {**nothing, **passed, "since": start["occurred_at"]}
    ids = order(plan)
    index = ids.index(step_id)
    reason = ("it is not known when the run started" if index == 0 else
              f"it is not known when the step before, {ids[index - 1]!r}, ended")
    known = [m for m in [state["started"], *(state["steps"][i]["ended"] for i in ids[:index])]
             if when(m) is not None]
    at_most = None
    if known:
        last = max(known, key=when)
        passed = since(last, state, now)
        if passed["minutes"] is not None:
            at_most = {"minutes": passed["minutes"], "precision": passed["precision"],
                       "since": last["occurred_at"]}
    return {**nothing, "reason": reason, "at_most": at_most}
