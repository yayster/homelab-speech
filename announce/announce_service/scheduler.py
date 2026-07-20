from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone


def seconds_until_next_quarter(now: datetime | None = None) -> float:
    """Return seconds until the next :00, :15, :30, or :45 boundary."""
    now = now or datetime.now(timezone.utc)
    minute = now.minute
    second = now.second
    micro = now.microsecond

    next_minute = ((minute // 15) + 1) * 15
    if next_minute >= 60:
        hour_offset_minutes = 60 - minute
    else:
        hour_offset_minutes = next_minute - minute

    wait = hour_offset_minutes * 60 - second - (micro / 1_000_000.0)
    if wait <= 0.5:
        wait += 15 * 60
    return wait


def next_quarter_utc(now: datetime | None = None) -> datetime:
    """Return the next quarter-hour boundary (timezone-aware UTC)."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    delay = seconds_until_next_quarter(now)
    return now + timedelta(seconds=delay)


def seconds_until_next_prep(lead_seconds: int = 60, now: datetime | None = None) -> float:
    """
    Return seconds until we should start preparing the next announcement.
    Preparation begins `lead_seconds` before the quarter-hour mark.
    Returns 0 if we are already inside the lead window.
    """
    now = now or datetime.now(timezone.utc)
    wait_quarter = seconds_until_next_quarter(now)
    wait_prep = wait_quarter - lead_seconds
    if wait_prep <= 0:
        return 0.0
    return wait_prep


def sleep_until_next_prep(lead_seconds: int = 60) -> datetime:
    """Block until the prep window; return the wake time (UTC)."""
    delay = seconds_until_next_prep(lead_seconds)
    if delay > 0:
        time.sleep(delay)
    return datetime.now(timezone.utc)


def sleep_until(target: datetime) -> None:
    """Block until `target` (or return immediately if it has passed)."""
    now = datetime.now(timezone.utc)
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    delay = (target - now).total_seconds()
    if delay > 0:
        time.sleep(delay)


def sleep_until_next_quarter() -> datetime:
    """Block until the next quarter-hour mark; return the wake time (UTC)."""
    delay = seconds_until_next_quarter()
    time.sleep(delay)
    return datetime.now(timezone.utc)