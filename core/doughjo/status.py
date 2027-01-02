"""What a run needs of a person now, in one language and small enough to read every time.

Every time of day is given in the zone of the workspace, and every number of minutes comes
with how it is known. What is not known is ``null`` with a reason, never a guess.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import calc, plan as plans, run as runs, state as states, timeutil
from .deviation import equipment_now, equipment_warnings, heat_first, left_on
from .errors import DoughjoError
from .events import out_of_range, warning
from .workspace import Workspace, is_unknown

RECENT = 5  # observations shown
_START_UNKNOWN = "start_unknown"
# Why it is not known when a preparation is ready.
_UNREADY = {
    states.SWITCHED_OFF: "what it heats was reported as switched off",
    states.OTHER_TEMPERATURE: "what it heats was set to another temperature than it says, and how "
    "long it takes then is not known",
    states.TOLD_LATE: "it was told late, and what it heats may have been changed since",
    states.NOT_SAID_NOW: "something was said about the temperature of what it heats, and this was "
    "not said to be now, so it may have been before that",
    _START_UNKNOWN: "how long ago it was started is not known",
}
MAX_NOTE = 300  # characters of a note shown; --full has all of it


def _short(text: str) -> str:
    return text if len(text) <= MAX_NOTE else text[:MAX_NOTE - 1] + "…"


def _drop_empty(entry: dict) -> dict:
    return {key: value for key, value in entry.items()
            if not (value is None or value is False or value == [] or value == {})}


class _View:
    def __init__(self, run: runs.Run, now: datetime, language: str, zone):
        self.run, self.now, self.language, self.zone = run, now, language, zone
        self.plan, self.state = run.plan, run.state
        steps, preparations = plans.with_changes(run.plan, run.state["changes"])
        self.steps = {step["id"]: step for step in steps}
        self.preparations = preparations
        self.original = {i["id"]: i for i in (*run.plan["steps"], *run.plan["preparations"])}
        self.active = run.unfinished
        self.current = run.state["current"] if self.active else None
        self.elapsed = states.elapsed(run.state, run.plan, now)

    def said(self, value):
        return plans._text(value, self.language)

    def clock(self, value: datetime | None) -> str | None:
        """A time of day here; in the offset it was given in if the zone is not known."""
        if value is None:
            return None
        return (value if self.zone is None else value.astimezone(self.zone)).isoformat(
            timespec="seconds")

    def clock_of(self, moment: dict | None) -> str | None:
        return self.clock(states.when(moment))

    def after(self, moment: dict, minutes) -> datetime:
        """``minutes`` of physical time later: a change of the clocks is no time."""
        later = states.when(moment).astimezone(timezone.utc) + timedelta(minutes=minutes)
        return later.astimezone(states.when(moment).tzinfo)

    def named(self, ident: str | None) -> dict | None:
        return ident and {"id": ident, "title": self.said(self.original[ident]["title"])}

    def equipment(self, names: list) -> list:
        declared = self.plan["equipment"]
        return [self.said(declared.get(name, {}).get("title", name)) for name in names]

    def value(self, ident: str, field: str):
        """What the approved plan says there."""
        if field.startswith("settings."):
            return self.original[ident]["settings"].get(field.removeprefix("settings."))
        value = self.original[ident].get(field)
        return self.said(value) if field == "instruction" else value

    def changes(self, changes: list) -> list:
        return [{"step_id": c["step_id"], "field": c["field"],
                 "from": self.value(c["step_id"], c["field"]),
                 "to": self.said(c["to"]) if c["field"] == "instruction" else c["to"],
                 **self.change_in_words(c),
                 **({"by": c["by"]} if "by" in c else {})} for c in changes]

    def in_words(self, settings: dict) -> dict:
        return plans.settings_in_words(self.plan, settings, self.language)

    def change_in_words(self, change: dict) -> dict:
        """The title of a changed setting, with both values, if the bundle has one for it."""
        _, setting, key = change["field"].partition("settings.")
        words = self.in_words({key: change["to"]}) if setting else {}
        if not words:
            return {}
        before = self.in_words({key: self.value(change["step_id"], change["field"])})
        entry = words[key]
        return {"in_words": {"title": entry["title"], "from": before[key]["value"],
                             "to": entry["value"],
                             **({"unit": entry["unit"]} if "unit" in entry else {})}}

    def common(self, item: dict) -> dict:
        """What steps and preparations share, with every approved or reported change made."""
        changed = [c for c in self.state["changes"] if c["step_id"] == item["id"]]
        return _drop_empty({
            "instruction": self.said(item.get("instruction")),
            "duration_minutes": item["duration_minutes"], "settings": item["settings"],
            "settings_in_words": self.in_words(item["settings"]),
            "equipment": self.equipment(item["equipment"]),
            "optional_equipment": self.equipment(item["optional_equipment"]),
            "changed": [{k: v for k, v in c.items() if k != "step_id"}
                        for c in self.changes(changed)]})

    # --- the current step and the next -------------------------------------------------

    def current_step(self) -> dict | None:
        if self.current is None:
            return None
        step = self.steps[self.current]
        measurements = self.plan["measurements"]
        shown = {
            **self.named(self.current), **self.common(step),
            "passive": step["passive"], "optional": step["optional"],
            "readiness": [self.said(sign) for sign in step["readiness"]],
            "check_in": self.said(step.get("check_in")),
            "measurements": [{"kind": name, "title": self.said(measurements[name]["title"]),
                              "unit": measurements[name]["unit"]}
                             for name in step["measurements"]]}
        if step["passive"] and step["duration_minutes"]:
            shown.update(self.due(step["duration_minutes"]))
        return shown

    def due(self, duration: dict) -> dict:
        start = states.began(self.state, self.plan, self.current)
        if states.when(start) is None:
            return {"earliest_due": None, "usual_due_range": None}

        def at(key):
            return self.clock(self.after(start, duration[key]))
        return {"earliest_due": at("earliest"),
                "usual_due_range": {"from": at("min"), "to": at("max")},
                "due_precision": start["time_precision"]}

    def next_step(self) -> dict | None:
        ids = states.order(self.plan)
        if self.current is None or self.current == ids[-1]:
            return None
        step = self.steps[ids[ids.index(self.current) + 1]]
        return {**self.named(step["id"]), **_drop_empty({
            "phase": self.phase_title(step), "passive": step["passive"],
            "optional": step["optional"], "duration_minutes": step["duration_minutes"],
            "equipment": self.equipment(step["equipment"])})}

    def previous_step(self) -> dict | None:
        ids = states.order(self.plan)
        end = ids.index(self.state["current"]) if self.state["current"] else len(ids)
        if end == 0:
            return None
        entry = self.state["steps"][ids[end - 1]]
        return {**self.named(ids[end - 1]), "status": entry["status"],
                "ended": self.clock_of(entry["ended"]),
                "time_precision": entry["ended"]["time_precision"]}

    def phase_title(self, step: dict) -> str:
        return next(self.said(p["title"]) for p in self.plan["phases"]
                    if p["id"] == step["phase"])

    def phase(self) -> dict | None:
        if self.current is None:
            return None
        step = self.steps[self.current]
        return {"id": step["phase"], "title": self.phase_title(step)}

    # --- preparations ------------------------------------------------------------------

    def all_preparations(self) -> tuple:
        """``(due now, outstanding, warnings)``."""
        due, outstanding, warnings = [], [], []
        if self.current is None:
            return due, outstanding, warnings
        ids = states.order(self.plan)
        index = ids.index(self.current)
        # Someone who reports being at a step does it with whatever it needed.
        underway = index and self.state["steps"][ids[index - 1]].get("basis") == "reconciled"
        for item in self.preparations:
            entry = self.state["preparations"][item["id"]]
            served = item["before_step"]
            needed = self.first_use(item, ids)
            in_time = ids.index(needed) >= index
            under_way = entry["status"] == "started" and self.under_way(item, entry)
            reason = entry["unready"] or under_way and under_way.get("ready_reason_code")
            if in_time and ids.index(served) <= index and reason:
                warnings.append(warning(
                    "readiness_unknown", f"whether {self.said(item['title'])!r} is ready for "
                    f"{self.said(self.original[needed]['title'])!r} is not known: "
                    f"{_UNREADY[reason]}. Ask whether it is ready now, and record "
                    "preparation_done, or else preparation_started, with occurred_at \"now\"",
                    preparation_id=item["id"], step=needed,
                    status=entry["status"], reason=reason))
            elif (in_time and ids.index(served) <= index and under_way
                    and under_way["ready_in_minutes"]):
                minutes, at = under_way["ready_in_minutes"], under_way["ready_at_earliest"]
                warnings.append(warning(
                    "preparation_not_ready", f"{self.said(item['title'])!r} is not ready for "
                    f"{self.said(self.original[needed]['title'])!r} yet: it takes {minutes:g} more "
                    f"minutes, until {at[11:16]} at the earliest", preparation_id=item["id"],
                    step=needed, ready_in_minutes=minutes, ready_at=at,
                    precision=under_way["ready_precision"]))
            if entry["status"] == "done":
                if reason and in_time:
                    outstanding.append({
                        **self.named(item["id"]), "before_step": self.named(served),
                        "status": "done", **self.unready(reason)})
                continue
            if ids.index(served) <= index:
                warnings.append(warning(
                    "preparation_not_recorded", f"{self.said(item['title'])!r} was never "
                    f"recorded as done, and {self.said(self.original[served]['title'])!r} is "
                    f"{'under way' if served == self.current else 'over'}",
                    preparation_id=item["id"], step=served, status=entry["status"]))
            shown = {**self.named(item["id"]), "before_step": self.named(served)}
            if under_way:
                if in_time:
                    outstanding.append({**shown, "status": "started", **under_way})
                continue
            if ids.index(served) < index or served == self.current and underway:
                continue
            waits = self.waits(item, ids)
            if waits is None:
                due.append({**shown, **self.common(item)})
            else:
                outstanding.append({**shown, "status": "not_started", "ready_in_minutes": None,
                                    "duration_minutes": item["duration_minutes"], **waits})
        return due, outstanding, warnings

    def first_use(self, item: dict, ids: list) -> str:
        """The step that needs what the preparation ``item`` heated to be hot: the first one from
        ``before_step`` on that heats the same thing and was not skipped, else ``before_step``.
        That is also the step if ``item`` heats nothing.
        """
        if "temperature_c" not in item["settings"]:
            return item["before_step"]
        heated, served = states.heated_by(item, self.plan), item["before_step"]
        return next((ident for ident in ids[ids.index(served):]
                     if "temperature_c" in self.original[ident]["settings"]
                     and states.heated_by(self.original[ident], self.plan) & heated
                     and self.state["steps"][ident]["status"] != "skipped"), served)

    def waits(self, item: dict, ids: list) -> dict | None:
        """What an open preparation still waits for; ``None`` if it is due."""
        start = item["start_at"]
        if ids.index(start["step"]) > ids.index(self.current):
            return {"starts_with": self.named(start["step"]),
                    "offset_minutes": start["offset_minutes"]}
        if states.is_over(self.state, start["step"]) or start["offset_minutes"] == 0:
            return None
        passed = self.elapsed["minutes"]
        if passed is None:
            return {"due_in_minutes": None, "due_precision": "unknown",
                    "reason": f"it is due {start['offset_minutes']} "
                    f"minutes into this step, and {self.elapsed['reason']}"}
        left = round(start["offset_minutes"] - passed, 2)
        return None if left <= 0 else {
            "due_in_minutes": left, "due_precision": self.elapsed["precision"]}

    def unready(self, reason: str) -> dict:
        return {"ready_in_minutes": None, "ready_precision": "unknown",
                "ready_reason": _UNREADY[reason], "ready_reason_code": reason}

    def under_way(self, item: dict, entry: dict) -> dict:
        started = entry["started"]
        passed = states.since(started, self.state, self.now)
        shown = {"started": self.clock_of(started), "elapsed": passed,
                 "duration_minutes": item["duration_minutes"], "ready_at_earliest": None,
                 "ready_precision": started["time_precision"]}
        if entry["unready"] or passed["minutes"] is None:
            return {**shown, **self.unready(entry["unready"] or _START_UNKNOWN)}
        return {**shown, "ready_at_earliest": self.clock(
                    self.after(started, item["duration_minutes"])),
                "ready_in_minutes": max(0, round(
                    item["duration_minutes"] - passed["minutes"], 2))}

    # --- what was recorded -------------------------------------------------------------

    def observations(self) -> list:
        records = [r for r in self.run.records if r["type"] == "observation"][-RECENT:]
        shown = []
        for record in records:
            data = record["data"]
            entry = {"id": record["id"], "step_id": record["step_id"], **data,
                     "occurred_at": self.clock_of(record),
                     "time_precision": record["time_precision"],
                     "recorded_at": self.clock(timeutil.parse(record["recorded_at"]))}
            for key in ("note", "value", "kind"):
                if isinstance(entry.get(key), str):
                    entry[key] = _short(entry[key])
            if record.get("after_run"):
                entry["after_run"] = True
            if out_of_range(self.plan, data):
                entry["out_of_range"] = True
            shown.append(entry)
        return shown

    def heat_now(self) -> list:
        """What was reported to be set, in the plan's order; nothing else is known to be."""
        live = states.heat_now(self.state, self.plan)
        return [{"equipment": name, "title": self.equipment([name])[0],
                 **{key: live[name][key] for key in ("temperature_c", "off") if key in live[name]},
                 "since": self.clock_of(live[name]["said"]),
                 "precision": live[name]["said"]["time_precision"]}
                for name in states.heat_users(self.plan) if name in live]

    def open_deviations(self) -> list:
        return [{"id": ident, "reason": _short(entry["reason"]),
                 "changes": self.changes(entry["changes"])}
                for ident, entry in self.state["deviations"].items() if entry["status"] == "open"]


def view(run: runs.Run, now: datetime, language: str, zone, equipment: dict) -> dict:
    shown = _View(run, now, language, zone)
    state, ids = run.state, states.order(run.plan)
    due, outstanding, warnings = shown.all_preparations()
    if run.unfinished:
        warnings = (runs.torn_warnings(run) + warnings
                    + equipment_warnings(run.plan, state, equipment, language))
        if states.is_behind(state, now):
            warnings.append(warning(
                "clock_behind", f"this computer's clock says {now.isoformat()}, which is before "
                f"a record made at {state['highest_recorded_at']}: ask what time it is",
                now=now.isoformat(), highest_recorded_at=state["highest_recorded_at"]))
    else:
        warnings += left_on(run.id, run.plan, state, language, shown.clock_of)
    assumed = plans.assumptions(run.plan["recipe"], language)
    number = len(ids) if state["current"] is None else ids.index(state["current"]) + 1
    return {
        "run_id": run.id, "status": state["status"], "state_version": state["state_version"],
        "plan": {"id": run.plan["id"], "revision": run.plan["revision"],
                 "title": shown.said(run.plan["recipe"]["title"]),
                 "ingredients": [{"name": shown.said(i["name"]), "mass_g": i["mass_g"],
                                  **({"optional": True} if i["optional"] else {}),
                                  **({} if calc.counts(i) else {"in_pieces": False})}
                                 for i in run.plan["recipe"]["ingredients"]],
                 "pieces": run.plan["recipe"]["pieces"],
                 **({"assumptions": assumed} if assumed else {})},
        "language": language, "now": shown.clock(now),
        "started": {"at": shown.clock_of(state["started"]),
                    "time_precision": state["started"]["time_precision"]},
        "last_recorded_at": shown.clock(timeutil.parse(state["last_recorded_at"])),
        "phase": shown.phase(), "step_number": number, "step_total": len(ids),
        "previous_step": shown.previous_step(), "current_step": shown.current_step(),
        "elapsed": {**shown.elapsed, "since": shown.clock(
            timeutil.parse(shown.elapsed["since"]) if shown.elapsed["since"] else None)},
        "next_step": shown.next_step(), "heat_now": shown.heat_now(),
        "can_finish": run.unfinished and state["current"] is None,
        "preparations_due_now": due, "preparations_outstanding": outstanding,
        "open_deviations": shown.open_deviations() if run.unfinished else [],
        "recent_observations": shown.observations(), "warnings": warnings,
    }


def status(ws: Workspace, run_id: str | None = None, now: str | None = None,
           language: str | None = None, full: bool = False) -> dict:
    """The state of the run named, else of the unfinished one, else of the newest."""
    run, damaged = runs.find(ws, run_id)
    warnings = []
    equipment, unreadable = equipment_now(ws, run.plan)
    try:
        language = plans.language_of(ws, language)
    except DoughjoError as error:
        if error.code == "invalid":
            raise
        language = ws.info["language"] if isinstance(ws.info["language"], str) else "en"
    name = ws.info["timezone"]
    zone = None if is_unknown(name) else ZoneInfo(name)
    moment = timeutil.parse(now or ws.now())
    shown = view(run, moment, language, zone, equipment)
    warnings = unreadable + [warning(
        "run_damaged", entry["problem"], run_id=entry["run_id"]) for entry in damaged]
    shown["warnings"] = heat_first(shown["warnings"] + warnings)
    if full:
        shown["emergency"] = [plans._text(text, language)
                              for text in run.plan.get("emergency", [])]
        return {**shown, "state": run.state, "plan_in_full": run.plan, "events": run.records}
    return shown
