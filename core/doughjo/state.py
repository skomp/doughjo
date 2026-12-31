"""What a run has come to: the records of its journal applied to its plan, in order.

``replay`` is a pure function of the plan and the records, so it gives the same state at any
time and on any computer. A moment is ``{"occurred_at", "time_precision"}``, with ``None`` and
``unknown`` for a time nobody knows; a record's own time is one.

In a state, a moment worked out from this computer's clock says ``by_clock``. A record that is
earlier than one before it shows that the clock was set back. Which of its times were right
nobody can say then, so those from before become unknown and say ``clock_changed``. What the
person stated stays. A clock that jumps forward leaves no such trace.
"""

import copy
from datetime import datetime, timedelta

from . import plan as plans, timeutil
from .errors import DoughjoError

ACTIVE, PAUSED, FINISHED, ABANDONED = "active", "paused", "finished", "abandoned"
OVER = (FINISHED, ABANDONED)
UNKNOWN_TIME = {"occurred_at": None, "time_precision": "unknown"}
# Clocks are read and set by people and networks: this much apart is the same time.
TOLERANCE = timedelta(minutes=2)
TEMPERATURE = "settings.temperature_c"  # the field of a change
# Why nobody knows when a preparation is ready.
SWITCHED_OFF, OTHER_TEMPERATURE, TOLD_LATE = "switched_off", "other_temperature", "told_late"
NOT_SAID_NOW = "not_said_now"
# What may be told late. The end of a step is told late with "reconciled" instead.
MAY_BE_LATE = ("observation", "preparation_started", "preparation_done", "deviation_reported")


def _illegal(message: str) -> DoughjoError:
    return DoughjoError("illegal_transition", message)


def moment(record: dict) -> dict:
    return {key: record[key] for key in UNKNOWN_TIME}


def _held(record: dict) -> dict:
    """The moment of a record as a state keeps it."""
    by_clock = record["occurred_at"] is not None and "time_given" in record
    return {**moment(record), **({"by_clock": True} if by_clock else {})}


def when(value: dict | None) -> datetime | None:
    """The time of a moment, ``None`` if it is not known."""
    known = value is not None and value["occurred_at"] is not None
    return timeutil.parse(value["occurred_at"]) if known else None


# --- replay ----------------------------------------------------------------------------

def begin(plan: dict, record: dict) -> dict:
    """The state after ``run_started``."""
    state = {
        "status": ACTIVE, "state_version": record["seq"], "started": _held(record),
        "ended": None, "current": plan["steps"][0]["id"],
        "last_recorded_at": record["recorded_at"],
        "highest_recorded_at": record["recorded_at"],  # since the clock was last set back
        "times": [],  # what latest_known goes by
        "ends": [],  # {"seq", "steps"} of each record that ended steps, for step_reopened
        "steps": {step["id"]: {"status": "pending", "ended": None} for step in plan["steps"]},
        "preparations": {item["id"]: {"status": "open", "started": None, "done": None,
                                      "unready": None}  # why it is not known when it is ready
                         for item in plan["preparations"]},
        "deviations": {}, "changes": [],
        "not_applied": [],  # reported of steps still to come
        "heat": {},  # equipment: what it was reported to be set to
    }
    _know(state, record)
    return state


def replay(plan: dict, records: list) -> dict:
    if not records or records[0]["type"] != "run_started":
        raise DoughjoError("invalid", "the journal does not begin with run_started")
    state = begin(plan, records[0])
    for record in records[1:]:
        state = advance(state, plan, record)
    return state


def allowed_after(kind: str, data: dict) -> bool:
    """Whether this can be recorded once the run is over: what is seen, and what a thing is set
    to now or that it is off.
    """
    return kind == "observation" or (
        kind == "deviation_reported" and "heat" in data and "changes" not in data)


def advance(state: dict, plan: dict, record: dict) -> dict:
    """The state after one more record; ``illegal_transition`` or ``invalid`` if it cannot
    follow. ``state`` itself is left as it is.
    """
    after_run = record.get("after_run", False)
    if after_run and not allowed_after(record["type"], record["data"]):
        raise DoughjoError("invalid", f"{record['type']} cannot be recorded after the run")
    if state["status"] in OVER and not after_run:
        raise _illegal(f"the run is {state['status']}; only observations can be added to it, and "
                       "what something is set to now or that it is off")
    state = copy.deepcopy(state)
    set_back = _read_clock(state, record)
    if not after_run:
        if set_back:
            _doubt_the_clock(state)
        _check_order(state, plan, record)
        _EFFECTS[record["type"]](state, plan, record)
        _follow_heat(state, plan)
        if not record.get("late") and record["type"] != "beginning_corrected":
            _know(state, record)
    elif record["type"] == "deviation_reported":
        _reported(state, plan, record)
    state["state_version"] = record["seq"]
    return state


# --- the clock and the last known time -------------------------------------------------

def _read_clock(state: dict, record: dict) -> bool:
    """Note when ``record`` was made. Whether the clock was set back before it."""
    recorded = timeutil.parse(record["recorded_at"])
    highest = timeutil.parse(state["highest_recorded_at"])
    set_back = highest - recorded > TOLERANCE
    if set_back or recorded > highest:
        state["highest_recorded_at"] = record["recorded_at"]
    state["last_recorded_at"] = record["recorded_at"]
    return set_back


def _doubt_the_clock(state: dict) -> None:
    """Nothing the clock said until now is known any more."""
    def doubted(value):
        if value is None or not value.get("by_clock"):
            return value
        return {**UNKNOWN_TIME, "clock_changed": True}
    state["started"] = doubted(state["started"])
    for entry in (*state["steps"].values(), *state["preparations"].values()):
        for key in ("ended", "started", "done"):
            if key in entry:
                entry[key] = doubted(entry[key])
    for entry in state["heat"].values():
        entry["said"] = doubted(entry["said"])
    state["times"] = [known for known in state["times"] if not known.get("by_clock")]


def _know(state: dict, record: dict) -> None:
    """Count the time of ``record`` among those that what follows cannot be before.

    Kept are those a ``step_reopened`` could take back, and of the others the latest of each
    kind, so that one is left if the clock turns out to have been wrong.
    """
    if record["occurred_at"] is None:
        return
    ends = {entry["seq"] for entry in state["ends"]}
    kept, latest = [], {}
    for known in (*state["times"], {**_held(record), "seq": record["seq"]}):
        kind = known.get("by_clock", False)
        if known["seq"] in ends:
            kept.append(known)
        elif kind not in latest or when(known) >= when(latest[kind]):
            latest[kind] = known
    state["times"] = sorted((*kept, *latest.values()), key=lambda known: known["seq"])


def latest_known(state: dict) -> dict | None:
    """The latest time that is known of anything recorded so far, late records left out."""
    return max(state["times"], key=when, default=None)


def _check_order(state: dict, plan: dict, record: dict) -> None:
    if record.get("late") and record["type"] not in MAY_BE_LATE:
        raise DoughjoError("invalid", f"{record['type']} cannot be marked late; record "
                           "'reconciled' for a step that was over earlier")
    last = latest_known(state)
    given, known = when(record), when(last)
    if given is None or known is None or given >= known or record.get("late") or (
            record["type"] in ("reconciled", "beginning_corrected")):
        return
    ident = record["data"].get("preparation_id")
    if "heat" in record["data"] or any(item["id"] == ident and "temperature_c" in item["settings"]
                                       for item in plan["preparations"]):
        way = ('leave the time out if it still holds, and mark it with "late": true only if it '
               "is over")
    elif record["type"] in MAY_BE_LATE:
        way = 'mark it with "late": true'
    else:
        way = "leave the time out if it is not certain, or record 'reconciled'"
    raise DoughjoError(
        "invalid", f"the time {record['occurred_at']} is before the last known time, "
        f"{last['occurred_at']}. If it is right, {way}",
        {"given": record["occurred_at"], "last_known": last["occurred_at"]})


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


_CORRECTION = ("If that was recorded by mistake, record 'step_reopened'. Any other wrong record "
               "is corrected with an observation of kind 'correction'")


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
    state["steps"][current] = {"status": status, "ended": _held(record), **more}
    state["ends"].append({"seq": record["seq"], "steps": [current]})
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
        raise _illegal(f"{named!r} is the current step already. If it began at another time, "
                       "record 'beginning_corrected'")
    passed = ids[ids.index(current):ids.index(named)]
    times = record["data"].get("times", {})
    other = sorted(set(times) - set(passed))
    if other:
        raise DoughjoError("invalid", f"times are given for the steps passed over, "
                           f"{', '.join(map(repr, passed))}, and {other[0]!r} is not one")
    ends = {step_id: _held(times.get(step_id, UNKNOWN_TIME)) for step_id in passed}
    if record["occurred_at"] is not None:
        # That a step began is that the one before it ended, so one time says both.
        if ends[passed[-1]]["occurred_at"] is not None:
            raise DoughjoError("invalid", f"the end of {passed[-1]!r} is the time {named!r} "
                               "began: give it once, in times or as the time of the event")
        ends[passed[-1]] = _held(record)
    before = max(_known_ends(state), key=when, default=None)
    for step_id in passed:
        end = ends[step_id]
        if when(end) is None:
            continue
        if before is not None and when(end) < when(before):
            raise DoughjoError(
                "invalid", f"the end given for {step_id!r}, {end['occurred_at']}, is before "
                f"{before['occurred_at']}, when the run started or a step before it ended")
        before = end
    for step_id in passed:
        state["steps"][step_id] = {"status": "completed", "ended": ends[step_id],
                                   "basis": "reconciled"}
    state["ends"].append({"seq": record["seq"], "steps": passed})
    for step_id in passed:
        _know(state, {**times.get(step_id, UNKNOWN_TIME), "seq": record["seq"]})
    state["current"] = named


def _reopened(state, plan, record):
    named = record["step_id"]
    if not state["ends"]:
        raise _illegal("no step is over yet, so none can be opened again")
    last = state["ends"][-1]
    if named != last["steps"][0]:
        over = ("with 'reconciled', together with " + ", ".join(map(repr, last["steps"][1:]))
                if len(last["steps"]) > 1 else "last")
        raise _illegal(f"only what was recorded as over last is opened again: name "
                       f"{last['steps'][0]!r}, which was recorded {over}, not {named!r}")
    state["ends"].pop()
    for step_id in last["steps"]:
        state["steps"][step_id] = {"status": "pending", "ended": None}
    state["times"] = [known for known in state["times"] if known["seq"] != last["seq"]]
    state["current"] = named
    _take_back_reports(state)


def _beginning_corrected(state, plan, record):
    """The current step began at another time: only the end of the step before it changes."""
    current, named, ids = state["current"], record["step_id"], order(plan)
    if current is None:
        raise _illegal("every step is over, so no beginning is corrected any more")
    if named != current:
        raise _illegal(f"the current step is {current!r}, and only when it began can be "
                       "corrected")
    if not state["ends"]:
        raise _illegal(f"{current!r} is the first step and began with the run; record an "
                       "observation of kind 'correction' instead")
    entry = state["steps"][ids[ids.index(current) - 1]]
    entry["ended"] = None
    given, before = when(record), max(_known_ends(state), key=when, default=None)
    if given is not None and before is not None and given < when(before):
        raise DoughjoError(
            "invalid", f"the time {record['occurred_at']}, when {named!r} began, is before "
            f"{before['occurred_at']}, when the run started or a step before it ended")
    entry["ended"] = _held(record)
    # The record that ended the steps before now says this time in place of the wrong one.
    last = state["ends"][-1]
    ends = [state["steps"][step_id]["ended"] for step_id in last["steps"]]
    state["times"] = sorted(
        [known for known in state["times"] if known["seq"] != last["seq"]]
        + [{**end, "seq": last["seq"]} for end in ends if when(end) is not None],
        key=lambda known: known["seq"])


def _take_back_reports(state: dict) -> None:
    """What was reported of a step that lies ahead again is as if reported now: not applied.

    One that a later change had replaced already is dropped.
    """
    last = {(change["step_id"], change["field"]): change for change in state["changes"]}
    ahead = [change for change in later_changes(state, state["changes"])
             if change["by"] == "reported" and "heat" not in change]
    state["changes"] = [change for change in state["changes"] if change not in ahead]
    state["not_applied"] += [change for change in ahead
                             if change is last[change["step_id"], change["field"]]]


def _known_ends(state: dict) -> list:
    """The moments known of when the run started and when its steps ended."""
    ends = [entry["ended"] for entry in state["steps"].values()]
    return [value for value in (state["started"], *ends) if when(value) is not None]


def _preparation(status):
    def effect(state, plan, record):
        # The last word counts, since what is heated may be switched off by mistake. What is
        # told late does not undo what came after it.
        ident = record["data"]["preparation_id"]
        entry = state["preparations"][ident]
        told, other = _held(record), "done" if status == "started" else "started"
        if record.get("late") and entry["status"] == other:
            at, known = when(told), when(entry[other])
            both = at is not None and known is not None
            if at <= known if both else status == "started":
                if status == "started" and at is not None:
                    entry["started"] = told
                return
        entry["status"] = status
        entry[status] = told
        if status == "started":
            entry["done"] = None
        item = next(item for item in plan["preparations"] if item["id"] == ident)
        entry["unready"] = _why_unready(state, plan, record, item)
    return effect


def _why_unready(state: dict, plan: dict, record: dict, item: dict) -> str | None:
    """Why it is not known when ``item`` is ready, though ``record`` says it started or is done.

    What is not said to be now may have been before what was said about the same thing.
    """
    if "temperature_c" not in item["settings"]:
        return None
    if record.get("late"):
        return TOLD_LATE
    heated, live = heated_by(item, plan), heat_now(state, plan)
    set_to = [live[name].get("temperature_c") for name in heated & set(live)]
    if None in set_to:
        return SWITCHED_OFF
    if record["type"] == "preparation_started" and set(set_to) - {agreed(item, state)}:
        return OTHER_TEMPERATURE
    spoken_of = _approved_last(item, state) is not None or any(
        said.get("heat", {}).get("equipment") in heated for said in state["deviations"].values())
    return NOT_SAID_NOW if spoken_of and record.get("time_given") != "now" else None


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


def _change(state: dict, record: dict, changes: list, **more) -> None:
    """Make ``changes`` in the state; what is under way may take another time then."""
    for ident, entry in state["preparations"].items():
        if entry["status"] == "started" and not duration_known(changes, ident):
            entry["unready"] = OTHER_TEMPERATURE
    state["changes"] += _noted(record, changes, **more)


def duration_known(changes: list, ident: str) -> bool:
    """Whether it is known how long the preparation ``ident`` takes after ``changes``. For
    another temperature the plan's duration says nothing, unless a new one comes with it.
    """
    fields = {change["field"] for change in changes if change["step_id"] == ident}
    return TEMPERATURE not in fields or "duration_minutes" in fields


def _noted(record: dict, changes: list, **more) -> list:
    return [{**change, **more, "seq": record["seq"], "recorded_at": record["recorded_at"]}
            for change in changes]


def _approved(state, plan, record):
    proposal_id = record["data"]["proposal_id"]
    proposal = open_proposal(state, proposal_id)
    _refuse_settled(state, plan, proposal["changes"])
    proposal["status"] = "approved"
    _forget_reports(state, proposal["changes"])
    _change(state, record, proposal["changes"], by="approved", deviation=proposal_id)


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
    changes, heat = record["data"].get("changes", []), record["data"].get("heat")
    entry = state["deviations"][record["id"]] = {
        "status": "reported", "statement": record["data"]["statement"], "changes": changes}
    if heat:
        entry["heat"] = heat
        # To switch off what nothing needs any more is what everyone does in the end.
        entry["as_usual"] = record.get("after_run", False) or "off" in heat and all(
            is_settled(state, plan, item["id"]) for item in heat_users(plan)[heat["equipment"]])
        _heat(state, plan, record)
    later = later_changes(state, changes)
    _forget_reports(state, changes)
    said = {"by": "reported", "deviation": record["id"]}
    _change(state, record, [change for change in changes if change not in later], **said)
    state["not_applied"] += _noted(record, later, **said)


# --- what is set now -------------------------------------------------------------------

def heated_by(item: dict, plan: dict) -> set:
    """The things that a step or preparation makes hot, optional ones too."""
    return {name for name in (*item["equipment"], *item["optional_equipment"])
            if plans._heated(name, plan["equipment"])}


def heat_users(plan: dict) -> dict:
    """``{equipment: items}``: the steps and preparations that use it at a temperature."""
    users = {}
    for item in (*plan["steps"], *plan["preparations"]):
        if "temperature_c" in item["settings"]:
            for name in sorted(heated_by(item, plan)):
                users.setdefault(name, []).append(item)
    return users


def _approved_last(item: dict, state: dict) -> dict | None:
    return next((change for change in reversed(state["changes"]) if change["by"] == "approved"
                 and (change["step_id"], change["field"]) == (item["id"], TEMPERATURE)), None)


def agreed(item: dict, state: dict):
    """The temperature approved last for ``item``, else the planned one."""
    change = _approved_last(item, state)
    return change["to"] if change else item["settings"].get("temperature_c")


def _took_over(item: dict, state: dict, entry: dict) -> bool:
    """Whether a temperature was approved for ``item`` after the heat ``entry`` was reported."""
    change = _approved_last(item, state)
    return change is not None and change["seq"] > entry["seq"]


def heat_now(state: dict, plan: dict) -> dict:
    """``{equipment: entry}``: what was reported to be set or off and still is, as far as anyone
    said.

    A temperature approved later takes its place: that of a preparation at once, that of a step
    when the step begins. Nothing is deleted for it, so that a step opened again finds the heat
    there that it had.
    """
    users = heat_users(plan)
    return {name: entry for name, entry in state["heat"].items() if not any(
        _took_over(item, state, entry) for item in users[name]
        if item["id"] not in state["steps"] or item["id"] == state["current"]
        or is_over(state, item["id"]))}


def heats_of(item: dict, plan: dict, live: dict) -> tuple:
    """``(hottest, off)``: the highest temperature of what ``item`` uses in ``live``, ``None``
    without one, and the names of what is off.
    """
    used = {name: live[name] for name in sorted(heated_by(item, plan) & set(live))}
    return (max((entry["temperature_c"] for entry in used.values() if "off" not in entry),
                default=None), [name for name, entry in used.items() if "off" in entry])


def without_heat(item: dict, state: dict, plan: dict, live: dict) -> list:
    """What ``item`` needs at a temperature though it is off, unless one was agreed to since."""
    if "temperature_c" not in item["settings"]:
        return []
    return [name for name in heats_of(item, plan, live)[1]
            if name in item["equipment"] and not _took_over(item, state, live[name])]


def _using_the_same(item: dict, plan: dict) -> list:
    """The steps that heat the same things as the preparation ``item``."""
    heated = heated_by(item, plan)
    return [step["id"] for step in plan["steps"] if heated_by(step, plan) & heated]


def in_use(item: dict, state: dict, plan: dict) -> bool:
    """Whether a step still needs what the preparation ``item`` heats."""
    return not all(is_over(state, ident)
                   for ident in (item["before_step"], *_using_the_same(item, plan)))


def still_hot(item: dict, state: dict, plan: dict, live: dict) -> bool:
    """Whether what the preparation ``item``, done and in use, heated is still as hot as agreed.

    A report about one of the things takes the place of that, and so does a temperature agreed
    to later for a step that uses them, once the step has begun.
    """
    if heated_by(item, plan) & set(live):
        return False
    begun = [ident for ident in _using_the_same(item, plan)
             if ident == state["current"] or is_over(state, ident)]
    set_last = [change["step_id"] for change in state["changes"] if "heat" not in change
                and change["field"] == TEMPERATURE and change["step_id"] in (item["id"], *begun)]
    return not set_last or set_last[-1] == item["id"]


def what_counts(state: dict, plan: dict, name: str):
    """What the thing ``name`` is at now: its reported temperature, ``"off"``, or without a
    report the highest temperature agreed to for what still uses it, or left it that hot.
    """
    live = heat_now(state, plan)
    if name in live:
        return live[name].get("temperature_c", "off")
    users = heat_users(plan)[name]
    left = [item for item in users if not is_settled(state, plan, item["id"])
            or item["id"] in state["preparations"] and in_use(item, state, plan)
            and still_hot(item, state, plan, live)]
    return max(agreed(item, state) for item in left or users)


def _heat(state: dict, plan: dict, record: dict) -> None:
    """Note what a thing is set to, or that it is off.

    What is said now is the newest word, whatever any clock says. Of what is told late nobody
    can be sure that it is, so it counts only if it is higher: no heat is hidden by it. After
    "off" it does not count, but it may be that hot still.
    """
    heat = record["data"]["heat"]
    name, counts = heat["equipment"], what_counts(state, plan, heat["equipment"])
    if record.get("late") and counts == "off":
        if "off" not in heat:
            entry = state["heat"][name]
            entry["late_c"] = max(heat["temperature_c"], entry.get("late_c", 0))
        return
    for item in heat_users(plan)[name]:
        entry = state["preparations"].get(item["id"])
        if entry and entry["status"] != "open" and (
                "off" in heat or heat["temperature_c"] != agreed(item, state)):
            entry["unready"] = SWITCHED_OFF if "off" in heat else OTHER_TEMPERATURE
    if record.get("late") and ("off" in heat or heat["temperature_c"] <= counts):
        return
    state["heat"][name] = {
        **{key: heat[key] for key in heat if key != "equipment"}, "said": _held(record),
        "deviation": record["id"], "seq": record["seq"], "recorded_at": record["recorded_at"]}


def _follow_heat(state: dict, plan: dict) -> None:
    """Make what is set now the temperature of all that is not over and uses it. What is over
    keeps the temperature it had.
    """
    if not state["heat"]:
        return
    state["changes"] = [change for change in state["changes"] if "heat" not in change
                        or is_settled(state, plan, change["step_id"])]
    live = heat_now(state, plan)
    for item in (*plan["steps"], *plan["preparations"]):
        if "temperature_c" not in item["settings"] or is_settled(state, plan, item["id"]):
            continue
        since = {name: entry for name, entry in live.items()
                 if not _took_over(item, state, entry)}
        hottest, _ = heats_of(item, plan, since)
        if hottest not in (None, agreed(item, state)):
            name = next(name for name in sorted(heated_by(item, plan) & set(since))
                        if since[name].get("temperature_c") == hottest)
            state["changes"].append({
                "step_id": item["id"], "field": TEMPERATURE, "to": hottest, "by": "reported",
                "heat": name,
                **{key: since[name][key] for key in ("deviation", "seq", "recorded_at")}})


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
    state.update(status=FINISHED, ended=_held(record))


def _abandoned(state, plan, record):
    state.update(status=ABANDONED, ended=_held(record))


def _started_again(state, plan, record):
    raise _illegal("the run has started already")


_EFFECTS = {
    "run_started": _started_again, "step_completed": _completed, "step_skipped": _skipped,
    "reconciled": _reconciled, "step_reopened": _reopened,
    "beginning_corrected": _beginning_corrected,
    "preparation_started": _preparation("started"),
    "preparation_done": _preparation("done"), "observation": _nothing,
    "deviation_proposed": _proposed, "deviation_approved": _approved,
    "deviation_rejected": _rejected, "deviation_reported": _reported, "paused": _paused,
    "resumed": _resumed, "finished": _finished, "abandoned": _abandoned,
}


# --- elapsed time ----------------------------------------------------------------------

def _least_precise(*moments) -> str:
    return max((m["time_precision"] for m in moments), key=timeutil.PRECISIONS.index)


def _reason(*moments) -> str | None:
    if any(m is not None and m.get("clock_changed") for m in moments):
        return ("this computer's clock was set back after the time was recorded, so what it said "
                "before is not certain")
    return None


def between(start: dict, end: dict) -> dict:
    """``timeutil.elapsed`` of two moments."""
    passed = timeutil.elapsed(when(start), when(end), _least_precise(start, end))
    return {**passed, "reason": _reason(start, end) or passed["reason"]}


def is_behind(state: dict, now: datetime) -> bool:
    """Whether this computer's clock says a time before what is recorded already."""
    return timeutil.parse(state["highest_recorded_at"]) - now > TOLERANCE


def since(start: dict | None, state: dict, now: datetime) -> dict:
    """The time from the moment ``start`` until now."""
    unknown = {"minutes": None, "precision": "unknown"}
    if when(start) is None:
        return {**unknown, "reason": _reason(start) or "start time is unknown"}
    if is_behind(state, now):
        return {**unknown, "reason": f"this computer's clock says {now.isoformat()}, which is "
                f"before a record made at {state['highest_recorded_at']}"}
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
    reason = _reason(start) or (
        "it is not known when the run started" if index == 0 else
        f"it is not known when the step before, {ids[index - 1]!r}, ended")
    at_most = None
    last = max(_known_ends(state), key=when, default=None)
    if last is not None:
        passed = since(last, state, now)
        if passed["minutes"] is not None:
            at_most = {"minutes": passed["minutes"], "precision": passed["precision"],
                       "since": last["occurred_at"]}
    elif doubted := _reason(state["started"], *(state["steps"][i]["ended"] for i in ids[:index])):
        reason = f"{reason}; {doubted}" if doubted != reason else reason
    return {**nothing, "reason": reason, "at_most": at_most}
