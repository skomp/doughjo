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
                                      "ready_known": True}  # how long it takes, once started
                         for item in plan["preparations"]},
        "deviations": {}, "changes": [],
        "not_applied": [],  # reported of steps still to come
        "heat": {},  # equipment: every report of what it is set to that may still be so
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


def advance(state: dict, plan: dict, record: dict) -> dict:
    """The state after one more record; ``illegal_transition`` or ``invalid`` if it cannot
    follow. ``state`` itself is left as it is.
    """
    after_run = record.get("after_run", False)
    if after_run and record["type"] != "observation":
        raise DoughjoError("invalid", f"{record['type']} cannot be recorded after the run")
    if state["status"] in OVER and not after_run:
        raise _illegal(f"the run is {state['status']}; only observations can be added to it")
    before, state = state, copy.deepcopy(state)
    set_back = _read_clock(state, record)
    if not after_run:
        if set_back:
            _doubt_the_clock(state)
        _check_order(state, record)
        _EFFECTS[record["type"]](state, plan, record)
        _follow_heat(before, state, plan, record)
        if not record.get("late"):
            _know(state, record)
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
    for entry in _statements(state):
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


def _check_order(state: dict, record: dict) -> None:
    if record.get("late") and record["type"] not in MAY_BE_LATE:
        raise DoughjoError("invalid", f"{record['type']} cannot be marked late; record "
                           "'reconciled' for a step that was over earlier")
    last = latest_known(state)
    given, known = when(record), when(last)
    if given is None or known is None or given >= known or record.get("late") or (
            record["type"] == "reconciled"):
        return
    way = ('mark it with "late": true' if record["type"] in MAY_BE_LATE else
           "leave the time out if it is not certain, or record 'reconciled'")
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
        raise _illegal(f"{named!r} is the current step already")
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
    _take_back_reports(state, plan)


def _take_back_reports(state: dict, plan: dict) -> None:
    """What was reported of a step that lies ahead again is as if reported now: not applied.

    One that a later change or heat had replaced already is dropped.
    """
    last = {(change["step_id"], change["field"]): change for change in state["changes"]}
    users = heat_users(plan)

    def replaced(change):
        if change["field"] != TEMPERATURE:
            return change is not last[change["step_id"], change["field"]]
        others = [other for other in state["changes"] if "heat" not in other
                  and (other["step_id"], other["field"]) == (change["step_id"], TEMPERATURE)]
        for name, entries in state["heat"].items():
            others += entries if change["step_id"] in users.get(name, ()) else []
        return any(replaces(other, change) for other in others)
    ahead = [change for change in later_changes(state, state["changes"])
             if change["by"] == "reported" and "heat" not in change]
    not_applied = [change for change in ahead if not replaced(change)]
    state["changes"] = [change for change in state["changes"] if change not in ahead]
    state["not_applied"] += not_applied


def _known_ends(state: dict) -> list:
    """The moments known of when the run started and when its steps ended."""
    ends = [entry["ended"] for entry in state["steps"].values()]
    return [value for value in (state["started"], *ends) if when(value) is not None]


def _preparation(status):
    def effect(state, plan, record):
        # The last word counts, since what is heated may be switched off by mistake. What is
        # told late does not undo what came after it.
        entry = state["preparations"][record["data"]["preparation_id"]]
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
        if status == "done" and not record.get("late"):
            entry["ready_known"] = True
        if status == "started":
            entry["done"] = None
            entry["ready_known"] = not any(
                change["step_id"] == record["data"]["preparation_id"] and "heat" in change
                for change in state["changes"])
            if record.get("late"):  # what was changed since then may have been before or after
                at = when(told)
                since = [change for change in state["changes"]
                         if at is None or timeutil.parse(change["recorded_at"]) > at]
                entry["ready_known"] = ready_known(
                    since, record["data"]["preparation_id"], entry["ready_known"])
    return effect


def ready_known(changes: list, ident: str, before: bool) -> bool:
    """Whether it is known how long the preparation ``ident``, being under way, takes after
    ``changes``. For another temperature the plan's duration says nothing; a new one does.
    """
    fields = {change["field"] for change in changes if change["step_id"] == ident}
    return "duration_minutes" in fields or (before and TEMPERATURE not in fields)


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


def _change(state: dict, changes: list) -> None:
    """Make ``changes`` in the state; what is under way may take another time then."""
    for ident, entry in state["preparations"].items():
        if entry["status"] == "started":
            entry["ready_known"] = ready_known(changes, ident, entry["ready_known"])
    state["changes"] += changes


def _noted(state: dict, record: dict, changes: list, **more) -> list:
    noted = [{**change, **more, "seq": record["seq"], "recorded_at": record["recorded_at"]}
             for change in changes]
    return [_stated(state, record, change) if change["field"] == TEMPERATURE else change
            for change in noted]


def _approved(state, plan, record):
    proposal_id = record["data"]["proposal_id"]
    proposal = open_proposal(state, proposal_id)
    _refuse_settled(state, plan, proposal["changes"])
    proposal["status"] = "approved"
    changes = _noted(state, record, proposal["changes"], by="approved", deviation=proposal_id)
    _forget_reports(state, changes)
    _change(state, changes)


def _rejected(state, plan, record):
    open_proposal(state, record["data"]["proposal_id"])["status"] = "rejected"


def later_changes(state: dict, changes: list) -> list:
    """Those of ``changes`` that are of a step still to come, which only approval changes."""
    return [change for change in changes
            if change["step_id"] in state["steps"] and change["step_id"] != state["current"]
            and not is_over(state, change["step_id"])]


def _forget_reports(state, changes):
    """What is said or agreed now takes the place of what was reported before, but a temperature
    told late not that of one that counts more.
    """
    now = {(change["step_id"], change["field"]): change for change in changes}

    def replaced(old):
        new = now.get((old["step_id"], old["field"]))
        return new is not None and (old["field"] != TEMPERATURE or replaces(new, old))
    state["not_applied"] = [old for old in state["not_applied"] if not replaced(old)]


def _reported(state, plan, record):
    changes, heat = record["data"].get("changes", []), record["data"].get("heat")
    entry = state["deviations"][record["id"]] = {
        "status": "reported", "statement": record["data"]["statement"], "changes": changes}
    said = _noted(state, record, changes, by="reported", deviation=record["id"])
    if heat:
        entry["heat"] = heat
        _heat(state, plan, record, heat)
        # To switch off what nothing needs any more is what everyone does in the end.
        entry["as_usual"] = heat.get("off", False) and all(
            is_settled(state, plan, ident) for ident in heat_users(plan)[heat["equipment"]])
    later = later_changes(state, said)
    _forget_reports(state, said)
    _change(state, [change for change in said if change not in later])
    for change in changes:  # what counts for a step is put last, whenever it was told
        counting = change["field"] == TEMPERATURE and last_said(state, (change["step_id"],))
        if counting:
            state["changes"].remove(counting)
            state["changes"].append(counting)
    state["not_applied"] += [change for change in later if change["field"] != TEMPERATURE
                             or not any(replaces(old, change) for old in state["not_applied"]
                                        if old["field"] == TEMPERATURE
                                        and old["step_id"] == change["step_id"])]


# --- what is set now -------------------------------------------------------------------

def heated_by(item: dict, plan: dict) -> set:
    """The things that a step or preparation makes hot, optional ones too."""
    return {name for name in (*item["equipment"], *item["optional_equipment"])
            if plans._heated(name, plan["equipment"])}


def heat_users(plan: dict) -> dict:
    """``{equipment: ids}`` of the steps and preparations that use it at a temperature."""
    users = {}
    for item in (*plan["steps"], *plan["preparations"]):
        if "temperature_c" in item["settings"]:
            for name in sorted(heated_by(item, plan)):
                users.setdefault(name, []).append(item["id"])
    return users


def _degrees(statement: dict) -> float:
    """What a change or a heat says; a thing that is off is below all others."""
    if statement.get("off"):
        return float("-inf")
    return statement["to"] if "to" in statement else statement["temperature_c"]


def _statements(state: dict) -> list:
    """All that is kept of what was said or agreed about a temperature."""
    changes = [change for change in (*state["changes"], *state["not_applied"])
               if change["field"] == TEMPERATURE and "heat" not in change]
    return [*changes, *(entry for entries in state["heat"].values() for entry in entries)]


def _comes_after(record: dict, old: dict) -> bool | None:
    """Whether what ``record`` says of a temperature is newer than ``old``, which was kept
    before: ``None`` if it was told late and nobody can say.
    """
    at, known = when(record), when(old["said"])
    late = record.get("late", False)
    if at is not None and known is not None and abs(at - known) > TOLERANCE:
        return at > known
    return None if late else True


def _stated(state: dict, record: dict, statement: dict) -> dict:
    """``statement`` with its time and the ``seq`` of those that it does not come after.

    That is settled now, once and for all, since a time may become unknown later.
    """
    order = {old["seq"]: _comes_after(record, old) for old in _statements(state)}
    return {**statement, "said": _held(record), "seq": record["seq"],
            "before": [seq for seq, after in order.items() if after is False],
            "unsure": [seq for seq, after in order.items() if after is None]}


def replaces(one: dict, other: dict) -> bool:
    """Whether ``one`` statement about a temperature is newer than the ``other`` for certain."""
    if one["seq"] == other["seq"]:  # in one report, that of a step before that of a thing
        return "field" in one and "field" not in other
    if one["seq"] > other["seq"]:
        return other["seq"] not in one["before"] + one["unsure"]
    return one["seq"] in other["before"]


def counts_before(one: dict, other: dict) -> bool:
    """Whether ``one`` replaces the ``other``, or says more if nobody knows which is newer: so
    no heat is hidden.
    """
    return replaces(one, other) or (
        not replaces(other, one) and _degrees(one) > _degrees(other))


def _standing(statements: list) -> list:
    """Those that no other replaces."""
    return [one for one in statements if not any(replaces(other, one) for other in statements)]


def last_said(state: dict, idents) -> dict | None:
    """The change of a temperature that counts among those of the steps and preparations named:
    the hottest that is not replaced.
    """
    return max(_standing([change for change in state["changes"] if "heat" not in change
                          and change["field"] == TEMPERATURE and change["step_id"] in idents]),
               key=_degrees, default=None)


def _heat(state: dict, plan: dict, record: dict, heat: dict) -> None:
    """Keep what a thing is set to, or that it is off, with all else that may still be so."""
    name = heat["equipment"]
    said = _stated(state, record, {
        **{key: heat[key] for key in heat if key != "equipment"},
        "deviation": record["id"], "recorded_at": record["recorded_at"]})
    state["heat"][name] = _standing([*state["heat"].get(name, ()), said])
    _forget_reports(state, [{**said, "step_id": ident, "field": TEMPERATURE}
                            for ident in heat_users(plan)[name]])


def heat_now(state: dict, plan: dict) -> dict:
    """What was reported to be set or off and still is, as far as anyone said.

    A temperature approved later takes its place: that of a preparation at once, that of a step
    when the step begins. Nothing is deleted for it, so that a step opened again finds the heat
    there that it had. Of several reports that may be so, the hottest counts.
    """
    users, live = heat_users(plan), {}
    for name, entries in state["heat"].items():
        agreed = [change for change in state["changes"]
                  if change["by"] == "approved" and change["field"] == TEMPERATURE
                  and change["step_id"] in users[name]
                  and (change["step_id"] not in state["steps"]
                       or change["step_id"] == state["current"]
                       or is_over(state, change["step_id"]))]
        left = [entry for entry in entries
                if not any(counts_before(change, entry) for change in agreed)]
        if left:
            live[name] = max(left, key=_degrees)
    return live


def heats_of(item: dict, plan: dict, live: dict) -> tuple:
    """``(hottest, off)`` of the ``live`` heats of what ``item`` uses: the one that is set
    highest, as ``(equipment, entry)`` or ``None``, and those that are off, as such pairs.
    """
    used = [(name, live[name]) for name in sorted(heated_by(item, plan) & set(live))]
    return (max((pair for pair in used if not pair[1].get("off")),
                key=lambda pair: _degrees(pair[1]), default=None),
            [pair for pair in used if pair[1].get("off")])


def without_heat(item: dict, state: dict, plan: dict, live: dict) -> list:
    """What ``item`` needs at a temperature though it is off, unless one was agreed to since."""
    if "temperature_c" not in item["settings"]:
        return []
    agreed = [change for change in state["changes"] if change["by"] == "approved"
              and (change["step_id"], change["field"]) == (item["id"], TEMPERATURE)]
    return [name for name, entry in heats_of(item, plan, live)[1]
            if name in item["equipment"] and not any(
                counts_before(change, entry) for change in agreed)]


def _temperature(item: dict, changes: list):
    """What ``item`` is set to after ``changes``."""
    return next((change["to"] for change in reversed(changes)
                 if (change["step_id"], change["field"]) == (item["id"], TEMPERATURE)),
                item["settings"].get("temperature_c"))


def _follow_heat(before: dict, state: dict, plan: dict, record: dict) -> None:
    """Make what is set now the temperature of all that is not over and uses it.

    What is over keeps the temperature it had. What was said or agreed of one step counts for
    it only if that is newer than every heat it uses.
    """
    if not state["heat"]:
        return
    live = heat_now(state, plan)
    for item in (*plan["steps"], *plan["preparations"]):
        ident = item["id"]
        if is_settled(state, plan, ident):
            continue
        hottest, off = heats_of(item, plan, live)
        # What is off is not at what was reported of the step before.
        state["changes"] = [change for change in state["changes"] if not (
            change["step_id"] == ident and change["field"] == TEMPERATURE and (
                "heat" in change or change["by"] == "reported" and any(
                    replaces(entry, change) for _, entry in off)))]
        own = last_said(state, (ident,))
        if (hottest and "temperature_c" in item["settings"]
                and hottest[1]["temperature_c"] != _temperature(item, state["changes"])
                and (own is None or any(
                    counts_before(entry, own) for name, entry in live.items()
                    if name in heated_by(item, plan)))):
            name, entry = hottest
            state["changes"].append({
                "step_id": ident, "field": TEMPERATURE, "to": entry["temperature_c"],
                "by": "reported", "heat": name,
                **{key: entry[key] for key in ("deviation", "seq", "recorded_at")}})
    for item in plan["preparations"]:
        entry = state["preparations"][item["id"]]
        if entry["status"] != "open" and heats_of(item, plan, live)[1]:
            entry["ready_known"] = False
        if (entry["status"] == "started"
                and before["preparations"][item["id"]]["status"] == "started"
                and _temperature(item, state["changes"]) != _temperature(item, before["changes"])
                and not any(change["step_id"] == item["id"] and change["seq"] == record["seq"]
                            and "heat" not in change for change in state["changes"])):
            entry["ready_known"] = False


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
    "preparation_started": _preparation("started"),
    "preparation_done": _preparation("done"), "observation": _nothing,
    "deviation_proposed": _proposed, "deviation_approved": _approved,
    "deviation_rejected": _rejected, "deviation_reported": _reported, "paused": _paused,
    "resumed": _resumed, "finished": _finished, "abandoned": _abandoned,
}
TYPES = tuple(_EFFECTS)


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
