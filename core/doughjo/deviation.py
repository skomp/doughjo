"""What a deviation from the plan would do, checked before it is agreed to and while it lasts.

The planner's checks are made again for what is left of a run: the steps not over yet and the
preparations still of use, with the time that has passed taken off.
"""

from datetime import datetime

from . import plan as plans, state as states, workspace as workspaces
from .errors import DoughjoError
from .events import Clock, out_of_range, warning
from .workspace import Workspace


def _remaining(run_plan: dict, state: dict, now: datetime, changes: list) -> tuple:
    """``(steps, preparations, unsure)``: what is left to do, with the time already spent taken
    off. ``unsure`` are the preparations under way for a time nobody knows.
    """
    steps, preparations = plans.with_changes(run_plan, state["changes"] + changes)
    passed = states.elapsed(state, run_plan, now)["minutes"]
    left, unsure = [], []
    for step in steps:
        if states.is_over(state, step["id"]):
            continue
        duration = step["duration_minutes"]
        if step["id"] == state["current"] and duration is not None:
            if passed is None:
                step = {**step, "duration_minutes": None, "optional": False}
            else:
                step = {**step, "duration_minutes": {
                    **duration, "earliest": max(0, round(duration["earliest"] - passed, 2))}}
        left.append(step)
    waiting = []
    for item in preparations:
        if states.is_settled(state, run_plan, item["id"]):
            continue
        entry, start = state["preparations"][item["id"]], item["start_at"]
        if entry["status"] == "started":
            spent = states.since(entry["started"], state, now)["minutes"]
            if spent is None:
                unsure.append(item["id"])
            else:
                item = {**item, "duration_minutes": max(
                    0, round(item["duration_minutes"] - spent, 2))}
            start = {"step": state["current"], "offset_minutes": 0}
        elif start["step"] == state["current"] and passed is not None:
            start = {**start, "offset_minutes": max(0, round(start["offset_minutes"] - passed, 2))}
        elif states.is_over(state, start["step"]):
            start = {"step": state["current"], "offset_minutes": 0}
        waiting.append({**item, "start_at": start})
    return left, waiting, unsure


def _findings(ws: Workspace, run_plan: dict, state: dict, now: datetime, changes: list) -> list:
    """The planner's checks of what is left to do, in words that fit a run."""
    steps, preparations, unsure = _remaining(run_plan, state, now, changes)
    equipment = workspaces.profile_get(ws)["data"].get("equipment", {})
    declared = run_plan["equipment"]
    findings = plans.equipment_findings(steps, preparations, equipment, declared)
    for finding in plans.timing_findings(steps, preparations, declared):
        values = finding["values"]
        if finding["code"] == "preparation_too_late" and values["item"] not in unsure:
            minutes, available = values["minutes"], values["available_minutes"]
            finding = {**finding, "message": (
                f"{values['item']!r} needs {minutes:g} more minutes, and {values['step']!r} can "
                f"begin in {available:g}"), "values": {
                    key: values[key] for key in ("item", "step", "minutes", "available_minutes")}}
        elif finding["code"] in ("preparation_too_late", "preparation_timing_unknown"):
            finding = {**finding, "level": "warning", "code": "preparation_timing_unknown",
                       "message": f"whether {values['item']!r} is ready before "
                       f"{values['step']!r} cannot be told, because a time is not known",
                       "values": {key: values[key] for key in ("item", "step")}}
        findings.append(finding)
    return findings


def _is_new(finding: dict, before: list) -> bool:
    """Whether ``finding`` was not there before, or not as bad."""
    values = finding["values"]
    for old in before:
        known = old["values"]
        if ((old["code"], known.get("item"), known.get("step"))
                == (finding["code"], values.get("item"), values.get("step"))
                and set(finding["where"]) <= set(old["where"])
                and values.get("temperature", 0) <= known.get("temperature", 0)
                and values.get("available_minutes", 0) >= known.get("available_minutes", 0)):
            return False
    return True


def _check_changes(ws: Workspace, run_plan: dict, state: dict, changes: list, clock: Clock,
                   approving: bool) -> list:
    """The warnings about ``changes``; ``illegal_transition`` if approving them would be an
    error. What was wrong without them already does not count against them.
    """
    before = _findings(ws, run_plan, state, clock.now, [])
    new = [f for f in _findings(ws, run_plan, state, clock.now, changes) if _is_new(f, before)]
    errors = [f for f in new if f["level"] == "error"]
    if errors and approving:
        raise DoughjoError(
            "illegal_transition", f"the change cannot be approved: {errors[0]['message']}. It "
            "stays proposed; propose another, or reject it", errors)
    return [warning(f["code"], f["message"], **f["values"]) for f in new]


def rating_warnings(run_plan: dict, state: dict, equipment: dict, language: str) -> list:
    """Equipment that is used above its rating by what the person reports having done.

    They are said until the step, or the one a preparation serves, is over.
    """
    changes = state["changes"] + state["not_applied"]
    reported = {change["step_id"] for change in changes if change["by"] == "reported"}
    steps, preparations = plans.with_changes(run_plan, changes)
    steps = [s for s in steps if s["id"] in reported and not states.is_over(state, s["id"])]
    preparations = [p for p in preparations if p["id"] in reported
                    and not states.is_over(state, p["before_step"])]
    return [warning(f["code"], f["message"], **f["values"])
            for f in plans.equipment_findings(steps, preparations, equipment,
                                              run_plan["equipment"], language)
            if f["code"] == "temperature_exceeds_rating"]


def equipment_now(ws: Workspace, run_plan: dict) -> tuple:
    """``(equipment, warnings)``: the profile's, or if it cannot be read the plan's copy."""
    try:
        return workspaces.profile_get(ws)["data"].get("equipment", {}), []
    except DoughjoError as error:
        return run_plan["profile"]["equipment"], [warning(
            "profile_unreadable", f"{error.message}. What the plan says about the equipment "
            "is used")]


def said_about(ws: Workspace, run_plan: dict, record: dict, before: dict, after: dict,
               clock: Clock) -> list:
    """What the person should hear about a record that can be written."""
    data = record["data"]
    if record["type"] == "deviation_proposed":
        return _check_changes(ws, run_plan, before, data["changes"], clock, approving=False)
    if record["type"] == "deviation_approved":
        changes = before["deviations"][data["proposal_id"]]["changes"]
        return _check_changes(ws, run_plan, before, changes, clock, approving=True)
    if record["type"] == "deviation_reported":
        later = states.later_changes(before, data.get("changes", []))
        said = rating_warnings(run_plan, after, *equipment_now(ws, run_plan)[:1], "en")
        if later:
            said.append(warning(
                "later_step_not_changed", "it is recorded, but a step still to come is changed "
                "only by a proposed deviation and the user's agreement: "
                + ", ".join(f"{c['field']} of {c['step_id']!r}" for c in later),
                changes=later))
        return said
    limits = record["type"] == "observation" and out_of_range(run_plan, data)
    if limits:
        return [warning("out_of_range", f"{data['kind']} {data['value']} {data['unit']} is "
                        "outside the range that is expected; it is recorded as it was said",
                        kind=data["kind"], value=data["value"], **limits)]
    return []
