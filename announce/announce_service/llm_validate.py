"""Reject LLM announcements that garble energy, power, or place phrasing."""

from __future__ import annotations

import re

from .models import AnnouncementContext
from .prompt import _include_energy
from .tts import opening_matches_speakable_time

_DIGIT_WORD = r"(?:zero|one|two|three|four|five|six|seven|eight|nine)"
_TELEGRAPH_RE = re.compile(
    rf"\b{_DIGIT_WORD}-{_DIGIT_WORD}(?:-{_DIGIT_WORD})?\b",
    re.IGNORECASE,
)
_TIME_AS_ENERGY_RE = re.compile(
    r"\b(?:half an hour|an hour|quarter hour|half a hour|\d+\s*(?:minutes?|hours?))\s+of\s+energy\b",
    re.IGNORECASE,
)
_GARBLED_ENERGY_RE = re.compile(
    r"\b(?:point\s+zero\s+over|over\s+added\s+today|added\s+to\s+the\s+day)\b",
    re.IGNORECASE,
)
_DOUBLE_AT_PLACE_RE = re.compile(r"\bat\s+the\s+\w+(?:\s+\w+)?\s+at\s+", re.IGNORECASE)
_HAS_KWH_RE = re.compile(r"kilowatt[\s-]*hours?|\bkwh\b", re.IGNORECASE)


def validate_announcement(text: str, context: AnnouncementContext) -> tuple[bool, list[str]]:
    """Return (ok, issues). Issues are short human-readable rejection reasons."""
    issues: list[str] = []
    lower = text.lower()

    if _TELEGRAPH_RE.search(text):
        issues.append("use plain power numbers, not telegraph digit groups like five-seven-six")

    if _TIME_AS_ENERGY_RE.search(text):
        issues.append("energy is kilowatt-hours, never a duration like half an hour of energy")

    if _GARBLED_ENERGY_RE.search(text):
        issues.append("garbled energy phrase — use the Energy phrase from the prompt")

    if _DOUBLE_AT_PLACE_RE.search(text):
        issues.append('do not stack "at" twice in the place name')

    if context.local_time_speakable and not opening_matches_speakable_time(
        text, context.local_time_speakable
    ):
        issues.append(
            f'open with exact speakable time: "{context.local_time_speakable}"'
        )

    if _include_energy(context) and re.search(r"\b(?:energy|gathered|added)\b", lower):
        if not _HAS_KWH_RE.search(text):
            issues.append("when mentioning today's total, say kilowatt-hours")

    # Solar is always required when we have a power reading (including 0 W)
    power = context.snapshot.power_w
    if power is not None:
        has_power = bool(
            re.search(r"\bwatt", lower)
            or re.search(r"\bproducing\b", lower)
            or re.search(r"\bgeneration\b", lower)
            or re.search(r"\boutput\b", lower)
            or re.search(r"\bsolar\b", lower)
            or re.search(r"\bpower\b", lower)
        )
        if not has_power:
            issues.append("must state solar power (watts / producing / generation)")

    # When weather is included, require wind + temp + barometer cues
    if context.weather is not None:
        missing_wx = []
        if context.weather.wind_mps is not None and not any(
            w in lower for w in ("wind", "breeze", "calm", "still", "gust", "miles an hour", "mph")
        ):
            missing_wx.append("wind")
        if context.weather.temperature_c is not None and not any(
            w in lower for w in ("degree", "degrees", "temperature", "temp", "warm", "cool", "hot", "cold")
        ):
            missing_wx.append("temperature")
        if context.weather.pressure_hpa is not None and not any(
            w in lower for w in ("barometer", "millibar", "pressure", "hectopascal")
        ):
            missing_wx.append("barometer")
        if missing_wx:
            issues.append("weather facts missing: " + ", ".join(missing_wx))

    return (len(issues) == 0, issues)