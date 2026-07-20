"""Collapse broken / over-spoken site name forms into a clean place label.

Public demo uses a fictional site ("River House"). Production trees may use
different private patterns — do not commit real addresses here.
"""

from __future__ import annotations

import re

_DIGIT_WORDS = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
)

# Generic: spoken digit salad + fictional street-ish tokens LLM/TTS invents.
_BROKEN_SITE_RE = re.compile(
    r"\b(?:"
    r"(?:five\s+){2,4}six|"
    r"five\s+hundred(?:\s+and)?\s+forty[- ]six|"
    r"five\s+forty[- ]six|"
    r"five\s+four\s+six|"
    r"\d{2,4}"
    r")\s+(?:river(?:side)?|riverton|mangled|mangles?)(?:\s+(?:avenue|street|road|lane))?\b",
    re.IGNORECASE,
)

_AT_BROKEN_SITE_RE = re.compile(
    r"\s+at\s+(?:"
    r"(?:five\s+){2,4}six|"
    r"five\s+hundred(?:\s+and)?\s+forty[- ]six|"
    r"five\s+forty[- ]six|"
    r"five\s+four\s+six|"
    r"\d{2,4}"
    r")\s+(?:river(?:side)?|riverton|mangled|mangles?)(?:\s+(?:avenue|street|road|lane))?",
    re.IGNORECASE,
)

_HOUSE_NUMBER_RE = re.compile(
    r"\b(\d{2,4})\s+(River(?:side)?\b|Riverton\b)",
    re.IGNORECASE,
)

DEFAULT_SITE = "the River House"


def collapse_broken_addresses(text: str, fallback: str = DEFAULT_SITE) -> str:
    """Normalize garbled site phrases to ``fallback`` (default: River House)."""
    text = _BROKEN_SITE_RE.sub(fallback, text)
    text = _AT_BROKEN_SITE_RE.sub(f" at {fallback}", text)

    def _spoken_digits(match: re.Match[str]) -> str:
        spoken = " ".join(_DIGIT_WORDS[int(d)] for d in match.group(1))
        return f"{spoken} {match.group(2)}"

    text = _HOUSE_NUMBER_RE.sub(_spoken_digits, text)
    text = _BROKEN_SITE_RE.sub(fallback, text)
    text = re.sub(r"\bat\s+at\s+", "at ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthe\s+the\s+", "the ", text, flags=re.IGNORECASE)
    return text


def mentions_place(text: str) -> bool:
    """True if text appears to name a residential/site place for QC."""
    lower = text.lower()
    return bool(
        re.search(
            r"\b(?:river\s+house|riverhouse|riverton|homestead|yellow\s+house|"
            r"middle\s+of\s+the\s+block|avenue|our\s+(?:roof|array|place|system))\b",
            lower,
        )
    )
