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
    off. ``unsure`` are the preparations under way that nobody knows the end of.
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
        if states.is_over(state, item["before_step"]):
            continue
        entry, start = state["preparations"][item["id"]], item["start_at"]
        if entry["status"] == "done":  # still at its temperature
            item = {**item, "duration_minutes": 0}
            start = {"step": state["current"], "offset_minutes": 0}
        elif entry["status"] == "started":
            spent = states.since(entry["started"], state, now)["minutes"]
            if spent is None or not states.ready_known(
                    changes, item["id"], entry["ready_known"]):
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


_RATING, _MISSING = "temperature_exceeds_rating", "equipment_unavailable"


def _findings(run_plan: dict, state: dict, now: datetime, equipment: dict,
              changes: list) -> list:
    """The planner's checks of what is left to do, in words that fit a run, without what
    ``equipment_warnings`` says.
    """
    steps, preparations, unsure = _remaining(run_plan, state, now, changes)
    declared = run_plan["equipment"]
    findings = [f for f in plans.equipment_findings(steps, preparations, equipment, declared)
                if f["code"] not in (_RATING, _MISSING)]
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
    """Whether ``finding`` was not there before, or, about a time, was not as bad."""
    values = finding["values"]
    for old in before:
        known = old["values"]
        if old["code"] != finding["code"]:
            continue
        if finding["code"] != "preparation_too_late":
            if known == values:
                return False
        elif ((known["item"], known["step"]) == (values["item"], values["step"])
              and values["minutes"] - values["available_minutes"]
              <= known["minutes"] - known["available_minutes"]):
            return False
    return True


def _of_equipment(code: str, run_plan: dict, items: tuple, equipment: dict,
                  language: str) -> list:
    """The findings with ``code`` about the ``(steps, preparations)`` in ``items``."""
    return [f for f in plans.equipment_findings(
        *items, equipment, run_plan["equipment"], language) if f["code"] == code]


def _check_changes(run_plan: dict, state: dict, changes: list, clock: Clock, equipment: dict,
                   approving: bool) -> list:
    """The warnings about ``changes``; ``illegal_transition`` if approving them would be an
    error: a temperature above a rating, whatever was reported before, or a preparation that
    comes too late, unless it did without them already.
    """
    before = _findings(run_plan, state, clock.now, equipment, [])
    new = [f for f in _findings(run_plan, state, clock.now, equipment, changes)
           if _is_new(f, before)]
    only_these = plans.with_changes(run_plan, changes)
    heated = {change["step_id"] for change in changes if change["field"] == states.TEMPERATURE}
    # What is set to a temperature is looked at alone, or something hotter would hide it.
    at_it = plans.equipment_findings(*([item for item in items if item["id"] in heated]
                                       for items in only_these), equipment, run_plan["equipment"])
    errors = [f for f in at_it if f["code"] == _RATING]
    errors += [f for f in new if f["level"] == "error"]
    if errors and approving:
        raise DoughjoError(
            "illegal_transition", f"the change cannot be approved: {errors[0]['message']}. It "
            "stays proposed; propose another, or reject it", errors)
    said = {(f["code"], f["values"].get("item")) for f in new}
    new += [f for f in at_it if f["code"] not in (_RATING, _MISSING)
            and (f["code"], f["values"]["item"]) not in said]
    new += plans.override_findings(run_plan, *only_these, "this change", "the plan")
    return (equipment_warnings(run_plan, state, equipment, "en", changes)
            + [warning(f["code"], f["message"], **f["values"]) for f in new])


def equipment_warnings(run_plan: dict, state: dict, equipment: dict, language: str,
                       proposed: list = ()) -> list:
    """Equipment that is not there for what is left to do, and equipment that is used above its
    rating by it, or is that hot still.

    ``proposed`` are changes to be counted as if they were made.
    """
    changes = [*sorted(state["changes"] + state["not_applied"],
                       key=lambda change: change["seq"]), *proposed]
    steps, preparations = plans.with_changes(run_plan, changes)
    hot = [item for item in preparations if _still_hot(item, run_plan, state, steps, changes)]
    to_do = [item for item in preparations
             if not states.is_settled(state, run_plan, item["id"])]
    steps = [step for step in steps if not states.is_over(state, step["id"])]
    return [warning(f["code"], f["message"], **f["values"])
            for code, items in ((_MISSING, to_do), (_RATING, hot))
            for f in _of_equipment(code, run_plan, (steps, items), equipment, language)]


def _still_hot(item: dict, run_plan: dict, state: dict, steps: list, changes: list) -> bool:
    """Whether what the preparation ``item`` heats still is, or will be, at its temperature.

    That lasts until the last step that uses the same things is over. Once they are hot, a
    temperature set later for one of those steps takes its place.
    """
    heated = _heated_by(item, run_plan)
    users = [step["id"] for step in steps if _heated_by(step, run_plan) & heated]
    if all(states.is_over(state, ident) for ident in (item["before_step"], *users)):
        return False
    if not states.is_settled(state, run_plan, item["id"]):
        return True
    set_last = [change["step_id"] for change in changes if change["field"] == states.TEMPERATURE
                and change["step_id"] in (item["id"], *users)]
    return not set_last or set_last[-1] == item["id"]


def _heated_by(item: dict, run_plan: dict) -> set:
    return {name for name in (*item["equipment"], *item["optional_equipment"])
            if plans._heated(name, run_plan["equipment"])}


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
    data, approving = record["data"], record["type"] == "deviation_approved"
    if approving or record["type"] == "deviation_proposed":
        changes = (before["deviations"][data["proposal_id"]] if approving else data)["changes"]
        equipment = workspaces.profile_get(ws)["data"].get("equipment", {})
        return _check_changes(run_plan, before, changes, clock, equipment, approving)
    if record["type"] == "deviation_reported":
        later = states.later_changes(before, data.get("changes", []))
        said = equipment_warnings(run_plan, after, *equipment_now(ws, run_plan)[:1], "en")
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
