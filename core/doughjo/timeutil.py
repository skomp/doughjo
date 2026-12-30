"""Aware timestamps and physical elapsed time."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .errors import DoughjoError

PRECISIONS = ("exact", "approximate", "unknown")


def now(tz: str) -> datetime:
    """The current time in the IANA zone named ``tz``."""
    try:
        zone = ZoneInfo(tz)
    except (KeyError, ValueError, TypeError, OSError):
        raise DoughjoError("invalid", f"unknown time zone: {tz!r}") from None
    return datetime.now(zone)


def parse(text: str) -> datetime:
    """An ISO 8601 timestamp that states its offset."""
    try:
        value = datetime.fromisoformat(text)
    except (ValueError, TypeError):
        raise DoughjoError("invalid", f"not an ISO 8601 timestamp: {text!r}") from None
    if value.utcoffset() is None:
        raise DoughjoError("invalid", f"timestamp has no UTC offset: {text!r}")
    return value


def elapsed(start: datetime | None, end: datetime | None, precision: str) -> dict:
    """Minutes from ``start`` to ``end``, or ``None`` with the reason it is not known."""
    if precision not in PRECISIONS:
        raise DoughjoError("invalid", f"precision must be one of {', '.join(PRECISIONS)}")
    for value in (start, end):
        if value is not None and value.utcoffset() is None:
            raise DoughjoError("invalid", "timestamp has no UTC offset")
    if start is None or end is None:
        return _unknown("start time is unknown" if start is None else "end time is unknown")
    if precision == "unknown":
        return _unknown("the time was recorded without a known precision")
    # Two times in one zone subtract as wall-clock readings; UTC gives the physical time.
    seconds = (end.astimezone(timezone.utc) - start.astimezone(timezone.utc)).total_seconds()
    if seconds < 0:
        return _unknown("end time is before start time")
    return {"minutes": round(seconds / 60, 2), "precision": precision, "reason": None}


def _unknown(reason: str) -> dict:
    return {"minutes": None, "precision": "unknown", "reason": reason}
