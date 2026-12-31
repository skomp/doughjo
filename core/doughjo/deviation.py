"""What a deviation from the plan would do, checked before it is agreed to and while it lasts.

The planner's checks are made again for what is left of a run: the steps not over yet and the
preparations still of use, with the time that has passed taken off.
"""

from datetime import datetime

from . import plan as plans, state as states, workspace as workspaces
from .errors import DoughjoError
from .events import Clock, out_of_range, warning
from .workspace import Workspace, is_unknown, unknown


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
            if entry["unready"]:
                unsure.append(item["id"])
            else:
                item = {**item, "duration_minutes": 0}
            start = {"step": state["current"], "offset_minutes": 0}
        elif entry["status"] == "started":
            spent = states.since(entry["started"], state, now)["minutes"]
            if spent is None or entry["unready"] or not states.duration_known(
                    changes, item["id"]):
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
_PROPOSED = "proposal_exceeds_rating"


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


def _too_hot(finding: dict, run_plan: dict) -> dict:
    """The finding that a proposal would exceed a rating: unlike a real excess, not yet so."""
    values = finding["values"]
    title = run_plan["equipment"].get(values["item"], {}).get("title", values["item"])
    return {**finding, "code": _PROPOSED, "values": {**values, "steps": finding["where"]},
            "message": f"{plans._text(title, 'en')!r} can stand {plans._number(values['rating'])} "
            f"°C, and the change would use it at {plans._number(values['temperature'])} °C"}


def _check_changes(run_plan: dict, state: dict, changes: list, clock: Clock, equipment: dict,
                   approving: bool) -> list:
    """The findings about ``changes``; ``illegal_transition`` if approving them would be an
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
    too_hot = [_too_hot(f, run_plan) for f in at_it if f["code"] == _RATING]
    errors = too_hot + [f for f in new if f["level"] == "error"]
    if errors and approving:
        raise DoughjoError(
            "illegal_transition", f"the change cannot be approved: {errors[0]['message']}. It "
            "stays proposed; propose another, or reject it", errors)
    said = {(f["code"], f["values"].get("item")) for f in new}
    new += [f for f in at_it if f["code"] not in (_RATING, _MISSING)
            and (f["code"], f["values"]["item"]) not in said]
    new += plans.override_findings(run_plan, *only_these, "this change", "the plan")
    proposed = [warning(_PROPOSED, f"{f['message']}. It cannot be approved, and the proposal has "
                        "set nothing", **f["values"]) for f in too_hot]
    return proposed + [warning(f["code"], f["message"], **f["values"]) for f in new]


def equipment_warnings(run_plan: dict, state: dict, equipment: dict, language: str) -> list:
    """Equipment that is off or not there for what is left to do, and equipment that is used
    above its rating by it, or is that hot still.
    """
    steps, preparations = plans.with_changes(run_plan, state["changes"])
    live = states.heat_now(state, run_plan)
    left = [step for step in steps if not states.is_over(state, step["id"])]
    to_do = [item for item in preparations if not states.is_settled(state, run_plan, item["id"])]
    planned = {item["id"]: item["settings"].get("temperature_c")
               for item in (*run_plan["steps"], *run_plan["preparations"])}

    def at_most(item):
        """``item`` as hot as it is agreed to be, or as what it uses is now if that is more."""
        found = [item["settings"].get("temperature_c"),
                 states.heats_of(item, run_plan, live)[0]]
        if planned[item["id"]] is None or found[1] is None:
            return item
        return {**item, "settings": {**item["settings"], "temperature_c": max(
            degrees for degrees in found if degrees is not None)}}
    hot = [at_most(item) for item in to_do]
    for item in preparations:
        if item not in to_do and states.in_use(item, state, run_plan):
            if not states.still_hot(item, state, run_plan, live):
                item = {**item, "settings": {}}
            hot.append(at_most(item))
    users = [at_most(step) for step in left]
    hotter = tuple([item for item in items if planned[item["id"]] is not None
                    and item["settings"].get("temperature_c", planned[item["id"]])
                    > planned[item["id"]] and states.heats_of(item, run_plan, live)[0]]
                   for items in (users, hot))
    return [warning(f["code"], f["message"], **f["values"])
            for code, items in ((_MISSING, to_do), (_RATING, hot))
            for f in _of_equipment(code, run_plan, (users, items), equipment, language)] + (
        _unknown_ratings(run_plan, hotter, equipment, language)
        + _off(run_plan, state, live, (*left, *to_do), language))


def _off(run_plan: dict, state: dict, live: dict, items: tuple, language: str) -> list:
    """What was switched off and is needed at a temperature by ``items``."""
    needed_by = {}
    for item in items:
        for name in states.without_heat(item, state, run_plan, live):
            needed_by.setdefault(name, []).append(item)
    said = []
    for name, found in needed_by.items():
        title = plans._text(run_plan["equipment"].get(name, {}).get("title", name), language)
        users = ", ".join(f"{item['id']!r} at {plans._number(item['settings']['temperature_c'])} °C"
                          for item in found)
        said.append(warning(
            "heat_is_off", f"{title!r} was reported as switched off, and it is needed: {users}. "
            "If it is on again, report what it is set to as heat", equipment=name,
            needed_by=[item["id"] for item in found]))
    return said


def _unknown_ratings(run_plan: dict, hotter: tuple, equipment: dict, language: str) -> list:
    """What nobody knows the rating of, where the heat is more than was planned."""
    return [warning(f["code"], f["message"], **f["values"])
            for f in plans.equipment_findings(*hotter, equipment, run_plan["equipment"], language)
            if f["code"] in ("rating_unknown", "equipment_unknown") and is_unknown(
                equipment.get(f["values"]["item"], {}).get(
                    "max_temperature_c", unknown("not_asked")))]


def equipment_now(ws: Workspace, run_plan: dict) -> tuple:
    """``(equipment, warnings)``: the profile's, or if it cannot be read the plan's copy."""
    try:
        return workspaces.profile_get(ws)["data"].get("equipment", {}), []
    except DoughjoError as error:
        return run_plan["profile"]["equipment"], [warning(
            "profile_unreadable", f"{error.message}. What the plan says about the equipment "
            "is used")]


def _not_applied(run_plan: dict, before: dict, heat: dict) -> list:
    """That a heat told late does not change what counts, which was higher ``before``."""
    name, said = heat["equipment"], "off" if "off" in heat else heat["temperature_c"]
    counts = states.what_counts(before, run_plan, name)
    if said == counts or counts == "off" or (said != "off" and said > counts):
        return []
    title = plans._text(run_plan["equipment"].get(name, {}).get("title", name), "en")
    return [warning(
        "late_heat_not_applied", f"what was said of {title!r} is recorded, but it was told late "
        f"and does not change what counts now: {plans._number(counts)} °C. If it is set like that "
        "now, report it without late", equipment=name, heat=heat, counts=counts)]


def said_about(ws: Workspace, run_plan: dict, record: dict, before: dict, after: dict,
               clock: Clock) -> list:
    """What the person should hear about a record that can be written."""
    data, approving = record["data"], record["type"] == "deviation_approved"
    if approving or record["type"] == "deviation_proposed":
        changes = (before["deviations"][data["proposal_id"]] if approving else data)["changes"]
        equipment = workspaces.profile_get(ws)["data"].get("equipment", {})
        found = _check_changes(run_plan, before, changes, clock, equipment, approving)
        return equipment_warnings(run_plan, after, equipment, "en") + found
    if record["type"] == "deviation_reported":
        later = states.later_changes(before, data.get("changes", []))
        said = equipment_warnings(run_plan, after, *equipment_now(ws, run_plan)[:1], "en")
        if "heat" in data and record.get("late"):
            said += _not_applied(run_plan, before, data["heat"])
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
