"""What a deviation from the plan would do, checked before it is agreed to and while it lasts.

The planner's checks are made again for what is left of a run: the steps not over yet and the
preparations still of use, with the time that has passed taken off.
"""

import math
import re
from datetime import datetime

from . import plan as plans, state as states, workspace as workspaces
from .errors import DoughjoError
from .events import Clock, out_of_range, warning
from .workspace import Workspace, is_unknown, unknown


def _remaining(run_plan: dict, state: dict, now: datetime, changes: list) -> tuple:
    """``(steps, preparations, unsure, spare, at_best)``: what is left to do, with the time already
    spent taken off. ``unsure`` are the preparations under way that nobody knows the end of; they
    are given the least time they can need. ``spare`` has the minutes that each preparation has left
    over, less than none if it is too late, as far as anyone knows. ``at_best`` is ``(steps,
    preparations)`` to judge what was started at a known time: if nobody knows when the current
    step began, as if it began just now.
    """
    steps, preparations = plans.with_changes(run_plan, state["changes"] + changes)
    passed = states.elapsed(state, run_plan, now)["minutes"]
    left, whole, unsure, spare = [], [], [], {}
    for step in steps:
        if states.is_over(state, step["id"]):
            continue
        duration = step["duration_minutes"]
        if step["id"] == state["current"] and duration is not None:
            if passed is None:
                whole.append({**step, "optional": False})
                step = {**step, "duration_minutes": None, "optional": False}
            else:
                step = {**step, "duration_minutes": {
                    **duration, "earliest": max(0, round(duration["earliest"] - passed, 2))}}
        left.append(step)
        whole += [step] if len(whole) < len(left) else []
    waiting, begun, begins = [], [], plans._offsets(whole)
    for item in preparations:
        if states.is_over(state, item["before_step"]):
            continue
        entry, start = state["preparations"][item["id"]], item["start_at"]
        needed = item["duration_minutes"]
        if entry["status"] == "done":  # still at its temperature
            if entry["unready"]:
                unsure.append(item["id"])
            else:
                needed = 0
            item = {**item, "duration_minutes": 0}
            start = {"step": state["current"], "offset_minutes": 0}
        elif entry["status"] == "started":
            spent = states.since(entry["started"], state, now)["minutes"]
            if spent is None or entry["unready"] or not states.duration_known(
                    changes, item["id"]):
                unsure.append(item["id"])
            if spent is not None:
                needed = max(0, round(needed - spent, 2))
            item = {**item, "duration_minutes": 0 if spent is None else needed}
            start = {"step": state["current"], "offset_minutes": 0}
        elif start["step"] == state["current"] and passed is not None:
            start = {**start, "offset_minutes": max(0, round(start["offset_minutes"] - passed, 2))}
        elif states.is_over(state, start["step"]):
            start = {"step": state["current"], "offset_minutes": 0}
        waiting.append({**item, "start_at": start})
        if entry["status"] == "started" and spent is not None:
            begun.append(waiting[-1])
        spare[item["id"]] = round(float(
            begins[item["before_step"]]["earliest"] - begins[start["step"]]["earliest"])
            - start["offset_minutes"] - needed, 2)
    return left, waiting, unsure, spare, (whole, begun)


_RATING, _MISSING = "temperature_exceeds_rating", "equipment_unavailable"
_PROPOSED = "proposal_exceeds_rating"


def _findings(run_plan: dict, state: dict, now: datetime, equipment: dict,
              changes: list) -> list:
    """``(finding, spare)`` for each of the planner's checks of what is left to do, in words that
    fit a run, without what ``equipment_warnings`` says. ``spare`` are the minutes that a
    preparation has left over, for a finding about its time.
    """
    steps, preparations, unsure, spare, at_best = _remaining(run_plan, state, now, changes)
    declared = run_plan["equipment"]
    too_late = {f["values"]["item"]: f for f in plans.timing_findings(*at_best, declared)
                if f["code"] == "preparation_too_late"}
    findings = [(f, None) for f in plans.equipment_findings(
        steps, preparations, equipment, declared) if f["code"] not in (_RATING, _MISSING)]
    unknown_time = {item["id"]: item["before_step"] for item in preparations
                    if item["id"] in unsure}
    for finding in plans.timing_findings(steps, preparations, declared):
        if finding["code"] == "preparation_timing_unknown":
            finding = too_late.get(finding["values"]["item"], finding)
        values = finding["values"]
        if finding["code"] == "preparation_timing_unknown":
            unknown_time[values["item"]] = values["step"]
            continue
        if finding["code"] == "preparation_too_late":
            minutes, available = values["minutes"], values["available_minutes"]
            finding = {**finding, "message": (
                f"{values['item']!r} needs {minutes:g} more minutes, and {values['step']!r} can "
                f"begin in {available:g}"), "values": {
                    key: values[key] for key in ("item", "step", "minutes", "available_minutes")}}
            findings.append((finding, spare[values["item"]]))
        else:
            findings.append((finding, None))
    return findings + [({
        "level": "warning", "code": "preparation_timing_unknown",
        "message": f"whether {ident!r} is ready before {step!r} cannot be told, because a time is "
        "not known", "values": {"item": ident, "step": step}}, spare[ident])
        for ident, step in unknown_time.items()]


def _is_new(finding: dict, spare: float | None, before: list) -> bool:
    """Whether ``finding`` was not there before, or, about a time, there was more to spare."""
    values = finding["values"]
    same = [(old["values"], had) for old, had in before if old["code"] == finding["code"]]
    if spare is None:
        return all(known != values for known, _ in same)
    return not any(known["item"] == values["item"] and spare >= had for known, had in same)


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
    new = [f for f, spare in _findings(run_plan, state, clock.now, equipment, changes)
           if _is_new(f, spare, before)]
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

    def hottest(item):
        """The highest temperature of what ``item`` uses; after "off" the one told late."""
        used = states.heated_by(item, run_plan) & set(live)
        return max((degrees for name in used for degrees in (
            live[name].get("temperature_c", live[name].get("late_c")),) if degrees), default=None)

    def at_most(item):
        """``item`` as hot as it is agreed to be, or as anything it uses may be now if that is
        more.
        """
        found = [item["settings"].get("temperature_c"), hottest(item)]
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
                    > planned[item["id"]] and hottest(item)]
                   for items in (users, hot))
    return [warning(f["code"], f["message"], **f["values"])
            for code, items in ((_MISSING, to_do), (_RATING, hot))
            for f in _of_equipment(code, run_plan, (users, items), equipment, language)] + (
        _unknown_ratings(run_plan, hotter, equipment, language)
        + _off(run_plan, state, live, (*left, *to_do), language)
        + [_part_warning(run_plan, part, language) for part in _reported_in_part(
            run_plan, state, live, left)])


def left_on(run_id: str, run_plan: dict, state: dict, language: str, clock_of) -> list:
    """What was last reported as on in a run that is over. A temperature agreed to since does not
    hide it: nobody said that the thing is off.
    """
    return [warning(
        "heat_left_on", f"the run is over, and {_title(run_plan, name, language)!r} was last "
        f"reported as set to {plans._number(entry['temperature_c'])} °C; nobody said that it is "
        "off. Ask now. Once it is off, record that with "
        f"'doughjo run heat {run_id} --equipment {name} --off --at now'", equipment=name,
        temperature_c=entry["temperature_c"], since=clock_of(entry["said"]))
        for name in states.heat_users(run_plan)
        for entry in [state["heat"].get(name, {"off": True})] if "off" not in entry]


# The most dangerous first. A list that is long is not always read to its end.
_FIRST = ("temperature_exceeds_rating", "heat_left_on", "rating_unknown", "heat_is_off",
          "heat_reported_in_part")


def heat_first(warnings: list) -> list:
    """``warnings`` with those about heat before all others, which stay in their order."""
    return sorted(warnings, key=lambda said: (
        _FIRST.index(said["code"]) if said["code"] in _FIRST else len(_FIRST)))


def _title(run_plan: dict, name: str, language: str) -> str:
    return plans._text(run_plan["equipment"].get(name, {}).get("title", name), language)


def _reported_in_part(run_plan: dict, state: dict, live: dict, left: list) -> list:
    """What was reported at less than planned, while a step in ``left`` uses it together with
    something else that a preparation heats and that nobody said anything about.
    """
    heated = [states.heated_by(item, run_plan) for item in run_plan["preparations"]
              if "temperature_c" in item["settings"]]
    found = []
    for name, entry in live.items():
        others = {other for names in heated if name not in names for other in names - set(live)}
        steps = [step for step in run_plan["steps"] if "temperature_c" in step["settings"]
                 and step["id"] in {still["id"] for still in left}
                 and name in states.heated_by(step, run_plan)
                 and states.heated_by(step, run_plan) & others
                 and not states._took_over(step, state, entry)
                 and entry.get("temperature_c", math.inf) < states.agreed(step, state)]
        if steps:
            silent = others & set().union(*(states.heated_by(s, run_plan) for s in steps))
            found.append({
                "equipment": name, "temperature_c": entry["temperature_c"],
                "steps": [step["id"] for step in steps], "as_planned": [
                    {"equipment": other, "temperature_c": next(
                        states.agreed(step, state) for step in steps
                        if other in states.heated_by(step, run_plan))}
                    for other in sorted(silent)]})
    return found


def _part_warning(run_plan: dict, part: dict, language: str) -> dict:
    others = ", ".join(f"{_title(run_plan, other['equipment'], language)!r} at "
                       f"{plans._number(other['temperature_c'])} °C"
                       for other in part["as_planned"])
    return warning(
        "heat_reported_in_part", f"only {_title(run_plan, part['equipment'], language)!r} was "
        f"reported, as set to {plans._number(part['temperature_c'])} °C. Nothing was said of what "
        f"is used with it, so that still counts as planned: {others}. If it is set to something "
        "else, report it as heat too", **part)


def _off(run_plan: dict, state: dict, live: dict, items: tuple, language: str) -> list:
    """What was switched off and is needed at a temperature by ``items``."""
    needed_by = {}
    for item in items:
        for name in states.without_heat(item, state, run_plan, live):
            needed_by.setdefault(name, []).append(item)
    said = []
    for name, found in needed_by.items():
        title = _title(run_plan, name, language)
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
    """That a heat told late does not change what counted ``before``: more, or "off"."""
    name, said = heat["equipment"], "off" if "off" in heat else heat["temperature_c"]
    counts = states.what_counts(before, run_plan, name)
    if said == counts or "off" not in (said, counts) and said > counts:
        return []
    now = "it is off" if counts == "off" else f"{plans._number(counts)} °C"
    return [warning(
        "late_heat_not_applied", f"what was said of {_title(run_plan, name, 'en')!r} is recorded, "
        f"but it was told late and does not change what counts now: {now}. If it is set like that "
        "now, report it without late", equipment=name, heat=heat, counts=counts)]


_DEGREES = re.compile(r"[°º]|\bgrad\b|\bdegrees?\b|\bcelsius\b|\bfahrenheit\b"
                      r"|\d\s*(?-i:[CF])\b", re.IGNORECASE)


def _only_in_words(run_plan: dict, data: dict) -> list:
    """A temperature that is only in the words of a report: nothing reckons with it."""
    if "heat" in data or is_unknown(data["statement"]) or not (
            _DEGREES.search(data["statement"]) and states.heat_users(run_plan)):
        return []
    return [warning(
        "not_counted_as_heat", "it is recorded as it was said, but the degrees in it do not "
        "count: no warning and no ready time takes them into account. If something is set to "
        "another temperature now, record that with 'doughjo run heat'")]


def said_about(ws: Workspace, run_plan: dict, record: dict, before: dict, after: dict,
               clock: Clock) -> list:
    """What the person should hear about a record that can be written."""
    data, approving = record["data"], record["type"] == "deviation_approved"
    if approving or record["type"] == "deviation_proposed":
        changes = (before["deviations"][data["proposal_id"]] if approving else data)["changes"]
        equipment = workspaces.profile_get(ws)["data"].get("equipment", {})
        found = _check_changes(run_plan, before, changes, clock, equipment, approving)
        return equipment_warnings(run_plan, after, equipment, "en") + found
    if record.get("after_run") and "heat" in data:
        return _not_applied(run_plan, before, data["heat"]) if record.get("late") else []
    if record["type"] == "deviation_reported":
        later = states.later_changes(before, data.get("changes", []))
        said = equipment_warnings(run_plan, after, *equipment_now(ws, run_plan)[:1], "en")
        said += _only_in_words(run_plan, data)
        if "heat" in data and record.get("late"):
            said += _not_applied(run_plan, before, data["heat"])
        if later:
            said.append(warning(
                "later_step_not_changed", "it is recorded, but a step still to come is changed "
                "only by a proposed deviation and the user's agreement: "
                + ", ".join(f"{c['field']} of {c['step_id']!r}" for c in later),
                changes=later))
        return said
    if record["type"] == "step_reopened":
        lost = [change for change in after["not_applied"] if change not in before["not_applied"]]
        return [warning(
            "report_not_applied", "what was reported does not count any more, since the step is "
            "still to come again: "
            + ", ".join(f"{change['field']} of {change['step_id']!r}" for change in lost)
            + ". If it still holds once that step has begun, record it again",
            changes=[{key: change[key] for key in ("step_id", "field")} for change in lost])
        ] if lost else []
    if record["type"] == "observation" and data["kind"] != "correction" and (
            data["kind"] not in run_plan["measurements"]
            and "value" in data and not is_unknown(data["value"])):
        kinds = [{"kind": name, "unit": run_plan["measurements"][name]["unit"]}
                 for name in sorted(run_plan["measurements"])]
        return [warning(
            "kind_not_in_plan", f"it is recorded, but the plan measures no {data['kind']!r:.80}, "
            "so the review and the comparison of runs do not count this value. The kinds of this "
            f"plan are: {', '.join(entry['kind'] for entry in kinds) or 'none'}. If it is one of "
            "them, record it again under that kind", kind=data["kind"], kinds=kinds)]
    limits = record["type"] == "observation" and out_of_range(run_plan, data)
    if limits:
        return [warning("out_of_range", f"{data['kind']} {data['value']} {data['unit']} is "
                        "outside the range that is expected; it is recorded as it was said",
                        kind=data["kind"], value=data["value"], **limits)]
    return []
