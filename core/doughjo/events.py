"""What an event may say, and what its time comes to.

``request_of`` checks an event for form alone, so that the same words can be known again
later. Only ``resolved`` looks at the clock. A moment made with its help keeps what was said
in ``time_given``: ``"now"`` or ``{"minutes_ago": 10}``.
"""

from datetime import timedelta

from . import jsonio, paths, plan as plans, schema, state as states, timeutil
from .errors import DoughjoError
from .workspace import is_unknown


def invalid(message: str, details=None) -> DoughjoError:
    return DoughjoError("invalid", message, details)


def warning(code: str, message: str, **values) -> dict:
    return {"code": code, "message": message, "values": values}


# --- time ------------------------------------------------------------------------------

class Clock:
    """The computer's clock while something is recorded, and how far it can be believed."""

    def __init__(self, now: str, state: dict | None):
        self.text = now
        self.now = timeutil.parse(now)
        self.last = None if state is None else state["highest_recorded_at"]
        self.behind = state is not None and self.now < timeutil.parse(self.last)
        self.wrong = state is not None and states.is_behind(state, self.now)

    def warnings(self) -> list:
        if not self.behind:
            return []
        return [warning(
            "clock_behind", f"this computer's clock says {self.text}, which is before a "
            f"record made at {self.last}. It was recorded all the same"
            + ("; its times until now, and one worked out from it for this record, are not "
               "relied on any more" if self.wrong else ""),
            now=self.text, highest_recorded_at=self.last)]


def stated_time(given: dict) -> dict:
    """What a request says about a time, checked for form but not yet for sense."""
    at, ago, precision = (given.get(k) for k in ("occurred_at", "minutes_ago", "time_precision"))
    if precision is not None and precision not in timeutil.PRECISIONS:
        raise invalid(f"time_precision must be one of {', '.join(timeutil.PRECISIONS)}")
    if ago is not None:
        if at is not None:
            raise invalid("give occurred_at or minutes_ago, not both")
        if not schema.is_number(ago) or ago < 0:
            raise invalid("minutes_ago must be a number of at least 0")
        if precision not in (None, "approximate"):
            raise invalid("a time given as minutes_ago is approximate")
        return {"minutes_ago": int(ago) if ago == int(ago) else ago}
    if at is None:
        if precision not in (None, "unknown"):
            raise invalid(f"time_precision {precision} needs a time in occurred_at")
        return {}
    if at == "now":
        if precision not in (None, "exact"):
            raise invalid("the time 'now' is exact; leave time_precision out")
        return {"now": True}
    if precision not in ("exact", "approximate"):
        raise invalid("a time in occurred_at needs time_precision exact or approximate")
    return {"occurred_at": timeutil.parse(at).isoformat(), "time_precision": precision}


def contradicts(clock: Clock, state: dict | None) -> bool:
    """Whether the clock says a time well before one that is known to have been."""
    latest = None if state is None else states.latest_known(state)
    return latest is not None and states.when(latest) - clock.now > states.TOLERANCE


def resolved(stated: dict, clock: Clock, state: dict | None) -> dict:
    """The moment that ``stated`` comes to, with ``time_given`` if the clock was needed."""
    if not stated:
        return dict(states.UNKNOWN_TIME)
    if "occurred_at" in stated:
        # A clock known to be wrong is no reason to doubt what the person says.
        if not clock.wrong and states.when(stated) - clock.now > states.TOLERANCE:
            raise invalid(f"the time {stated['occurred_at']} is in the future: it is "
                           f"{clock.text} now")
        return stated
    given = "now" if "now" in stated else stated
    if clock.wrong or contradicts(clock, state):
        return {**states.UNKNOWN_TIME, "time_given": given}
    if given == "now":
        latest = None if state is None else states.latest_known(state)
        if latest is not None and clock.now < states.when(latest):
            # Moments apart: no earlier than what is known to have been.
            return {"occurred_at": latest["occurred_at"], "time_precision": "approximate",
                    "time_given": given}
        return {"occurred_at": clock.text, "time_precision": "exact", "time_given": given}
    try:
        at = (clock.now - timedelta(minutes=stated["minutes_ago"])).isoformat(timespec="seconds")
    except OverflowError:
        raise invalid("minutes_ago is out of range") from None
    return {"occurred_at": at, "time_precision": "approximate", "time_given": given}


def _statement_of(moment: dict) -> dict:
    """What a stored moment was made from, in the form of ``stated_time``."""
    given = moment.get("time_given")
    if given == "now":
        return {"now": True}
    if given is not None:
        return given
    return {} if moment["occurred_at"] is None else states.moment(moment)


# --- what an event may say -------------------------------------------------------------

def text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise invalid(f"{name} must be a text that is not empty")
    return value


def _text_or_unknown(value, name):
    """The words of a person, or that nobody asked for them."""
    if not is_unknown(value):
        text(value, name)


def _basis(value, name):
    if value not in ("user_confirmed", "user_reported"):
        raise invalid("basis must be user_confirmed or user_reported")
    return value


def _is_scalar(value) -> bool:
    return isinstance(value, (bool, str)) or schema.is_number(value) or is_unknown(value)


def _value(value, name):
    if not _is_scalar(value):
        raise invalid("value must be a number, a text, true, false or an unknown with a reason")
    return value


_NOTE = {"note": text}
# type: (required, optional), each from a key of data to its check.
_DATA = {
    "step_completed": ({"basis": _basis}, _NOTE),
    "step_skipped": ({}, {"reason": text, **_NOTE}),
    "reconciled": ({"reason": _text_or_unknown}, {"times": None, **_NOTE}),
    "step_reopened": ({"reason": text}, _NOTE),
    "beginning_corrected": ({"reason": _text_or_unknown}, _NOTE),
    "preparation_started": ({"preparation_id": None}, _NOTE),
    "preparation_done": ({"preparation_id": None}, _NOTE),
    "observation": ({"kind": text}, {"value": _value, "unit": text, "corrects": text, **_NOTE}),
    "deviation_proposed": ({"reason": text, "changes": None}, {"impact": text}),
    "deviation_approved": ({"proposal_id": text, "statement": text}, _NOTE),
    "deviation_rejected": ({"proposal_id": text}, {"statement": text, **_NOTE}),
    "deviation_reported": ({"statement": _text_or_unknown}, {
        "changes": None, "heat": None, "reason": text}),
    "paused": ({}, _NOTE), "resumed": ({}, _NOTE), "finished": ({}, _NOTE),
    "abandoned": ({}, {"reason": text}),
}
_KEYS = ("id", "type", "step_id", "late", "data", "occurred_at", "time_precision", "minutes_ago")
_TIME_KEYS = ("occurred_at", "time_precision", "minutes_ago")
_NAMES_A_STEP = ("step_completed", "step_skipped", "reconciled", "step_reopened",
                 "beginning_corrected")


def _data(plan: dict, kind: str, data) -> dict:
    """The ``data`` of an event, checked. The times in it stay as they were stated."""
    if not isinstance(data, dict):
        raise invalid("data must be an object")
    required, optional = _DATA[kind]
    for name in required:
        if name not in data:
            raise invalid(f"data of {kind} needs {name}")
    checks = {**required, **optional}
    for name, value in data.items():
        if name not in checks:
            raise invalid(f"data of {kind} has no {name!r:.80}; it may have "
                           f"{', '.join(checks) or 'nothing'}")
        if checks[name]:
            checks[name](value, name)
    if "changes" in data:
        plans.check_changes(plan, data["changes"])
        if kind == "deviation_reported":
            _refuse_heat(plan, data["changes"])
    if "heat" in data:
        _check_heat(plan, data["heat"])
    if "preparation_id" in data and data["preparation_id"] not in [
            item["id"] for item in plan["preparations"]]:
        raise invalid(f"there is no preparation {data['preparation_id']!r:.80}; there are "
                      f"{', '.join(item['id'] for item in plan['preparations']) or 'none'}")
    if "times" in data:
        if not isinstance(data["times"], dict):
            raise invalid("times must be an object from step id to a time")
        times = {}
        for step_id, given in data["times"].items():
            if not isinstance(given, dict) or set(given) - set(_TIME_KEYS):
                raise invalid(f"a time in times is an object with {', '.join(_TIME_KEYS)}")
            times[step_id] = stated_time(given)
        data = {**data, "times": times}
    return _observation(plan, data) if kind == "observation" else data


def _refuse_heat(plan: dict, changes: list) -> None:
    """A heat is reported of a thing, not of one step. A temperature of a step that has none can
    only be that of a thing that other steps use.
    """
    heated = sorted(states.heat_users(plan))
    for change in changes:
        if change["field"] != states.TEMPERATURE or not heated:
            continue
        item = next(item for item in (*plan["steps"], *plan["preparations"])
                    if item["id"] == change["step_id"])
        if "temperature_c" not in item["settings"] or states.heated_by(item, plan):
            raise invalid(f"a temperature of {item['id']!r} is not reported as a change: say what "
                          f"is set now with heat, for {', '.join(heated)}")


def _check_heat(plan: dict, heat) -> None:
    if not isinstance(heat, dict) or set(heat) not in (
            {"equipment", "temperature_c"}, {"equipment", "off"}) or (
            heat.get("off", True) is not True):
        raise invalid('heat is an object with equipment and temperature_c, what is set now and to '
                      'how many °C, or with equipment and "off": true if it was switched off')
    possible = sorted(states.heat_users(plan))
    if heat["equipment"] not in possible:
        raise invalid(f"no step uses {heat['equipment']!r:.80} at a temperature; the equipment "
                      f"that is heated here is {', '.join(possible) or 'none'}")
    if "temperature_c" in heat and not schema.is_number(heat["temperature_c"]):
        raise invalid("temperature_c of heat must be a number")


def _observation(plan: dict, data: dict) -> dict:
    if data["kind"] == "correction" and "note" not in data:
        raise invalid("a correction needs a note that says what is right")
    measurement = plan["measurements"].get(data["kind"])
    if measurement is None:
        return data
    if not (schema.is_number(data.get("value")) or is_unknown(data.get("value"))):
        raise invalid(f"{data['kind']} needs a value: a number in {measurement['unit']}, or an "
                       'unknown such as {"value": null, "unknown_reason": "not_measured"}')
    if data.get("unit", measurement["unit"]) != measurement["unit"]:
        raise invalid(f"{data['kind']} is given in {measurement['unit']}, not in "
                       f"{data['unit']!r:.40}")
    return {**data, "unit": measurement["unit"]}


def out_of_range(plan: dict, data: dict) -> dict | None:
    """The range of a measurement that ``data`` of an observation lies outside of."""
    measurement = plan["measurements"].get(data["kind"], {})
    value = data.get("value")
    low, high = measurement.get("minimum"), measurement.get("maximum")
    if not schema.is_number(value) or not (
            (low is not None and value < low) or (high is not None and value > high)):
        return None
    return {"minimum": low, "maximum": high}


def request_of(plan: dict, event) -> dict:
    """One event as it was asked for, checked for form: no clock and no state is needed."""
    if not isinstance(event, dict):
        raise invalid("an event must be an object")
    other = sorted(set(event) - set(_KEYS))
    if other:
        raise invalid(f"an event has no {other[0]!r:.80}; it may have {', '.join(_KEYS)}")
    kind = event.get("type")
    if kind == "run_started":
        raise DoughjoError("illegal_transition", "a run is started with 'doughjo run start'")
    if not isinstance(kind, str) or kind not in _DATA:
        raise invalid(f"type must be one of {', '.join(_DATA)}")
    if event.get("id") is not None:
        paths.check_id(event["id"], "an event id")
    step_id = event.get("step_id")
    if step_id is None and kind in _NAMES_A_STEP:
        raise invalid(f"{kind} must name the step in step_id")
    if step_id is not None and step_id not in states.order(plan):
        raise invalid(f"there is no step {step_id!r:.80}; the steps are "
                       f"{', '.join(states.order(plan))}")
    if not isinstance(event.get("late", False), bool):
        raise invalid("late must be true or false")
    stated = stated_time(event)
    if event.get("late") and not stated:
        raise invalid("a late event is one whose time is known: give the time, or leave late "
                       "out")
    return {"id": event.get("id"), "type": kind, "step_id": step_id,
            "late": event.get("late", False), "stated": stated,
            "data": _data(plan, kind, event.get("data", {}))}


def is_repeat(record: dict, request: dict) -> bool:
    """Whether ``record`` is what ``request`` asked for the first time."""
    data = record["data"]
    if "times" in data:
        data = {**data, "times": {k: _statement_of(v) for k, v in data["times"].items()}}
    return (record["type"] == request["type"]
            and request["step_id"] in (None, record["step_id"])
            and record.get("late", False) == request["late"]
            and jsonio.dumps([data, _statement_of(record)])
            == jsonio.dumps([request["data"], request["stated"]]))
