"""Small time helpers so every timestamp the agent prints is ISO-8601 UTC."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

Clock = Callable[[], datetime]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def now_iso(clock: Clock = utcnow) -> str:
    return iso(clock())


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def hours_between(earlier: str | None, later: datetime) -> float | None:
    start = parse_iso(earlier)
    if start is None:
        return None
    delta = later - start
    return delta.total_seconds() / 3600.0
