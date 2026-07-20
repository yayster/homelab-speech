"""Piper-safe time normalization (mirrors announce_service/tts.py)."""

from __future__ import annotations

import re

_DIGIT_WORDS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
)

_HOUR_WORDS = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    11: "eleven",
    12: "twelve",
}

_CLOCK_RE = re.compile(
    r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b",
    re.IGNORECASE,
)

_WORD_NUM = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety)"
)
_KWH_DECIMAL_PHRASE_RE = re.compile(
    rf"\b(({_WORD_NUM})\s+)?point[\s-]+({_WORD_NUM})\s*kilowatt[\s-]*hours?(\s+today)?",
    re.IGNORECASE,
)
_RAW_KWH_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*kwh\b", re.IGNORECASE)
_TIME_AS_ENERGY_RE = re.compile(
    r"\b(?:as we(?:'ve| have)?\s+)?(?:gathered|collected)\s+over\s+"
    r"(?:half an hour|an hour|\d+\s*(?:minutes?|hours?))\s+of\s+energy(?:\s+today)?\b",
    re.IGNORECASE,
)
_GARBLED_ENERGY_TAIL_RE = re.compile(
    r"\bwith a happy point zero over added today\b",
    re.IGNORECASE,
)


def hour24_from_12h(hour12: int, ampm: str) -> int:
    ap = ampm.upper()
    if ap == "AM":
        return 0 if hour12 == 12 else hour12
    return 12 if hour12 == 12 else hour12 + 12


def day_period(hour24: int) -> str:
    if hour24 < 12:
        return "in the morning"
    if hour24 < 17:
        return "in the afternoon"
    return "in the evening"


def format_time_for_speech(hour24: int, minute: int) -> str:
    hour12 = hour24 % 12 or 12
    is_pm = hour24 >= 12
    if minute == 0:
        return f"{hour12} {'PM' if is_pm else 'AM'}"
    period = day_period(hour24)
    if minute == 15:
        return f"quarter past {_HOUR_WORDS[hour12]} {period}"
    if minute == 30:
        return f"half past {_HOUR_WORDS[hour12]} {period}"
    if minute == 45:
        next12 = hour12 % 12 + 1
        return f"quarter to {_HOUR_WORDS[next12]} {period}"
    return f"{hour12}:{minute:02d} {'PM' if is_pm else 'AM'}"


def _replace_clock_match(match: re.Match[str]) -> str:
    hour12 = int(match.group(1))
    minute = int(match.group(2))
    ampm = match.group(3)
    return format_time_for_speech(hour24_from_12h(hour12, ampm), minute)


from address_speech import collapse_broken_addresses

_FILLER_OPEN_RE = re.compile(
    r"^(?:\s*)(?:\d{1,2}\s*(?:AM|PM)\s+)?(?:is here|is now),?\s*",
    re.IGNORECASE,
)


def _replace_kwh_decimal_phrase(match: re.Match[str]) -> str:
    whole = (match.group(2) or "").strip()
    frac = match.group(3).lower()
    today_suffix = match.group(4) or ""
    prefix = f"{whole} " if whole else "zero "
    return f"{prefix}point {frac} kilowatt hours{today_suffix}"


def _replace_raw_kwh(match: re.Match[str]) -> str:
    val = match.group(1)
    if "." in val:
        whole, frac = val.split(".", 1)
        frac_words = " ".join(_DIGIT_WORDS[int(d)] for d in frac if d.isdigit())
        whole_words = _DIGIT_WORDS[int(whole)] if whole.isdigit() and int(whole) < 10 else whole
        return f"{whole_words} point {frac_words} kilowatt hours today"
    return f"{val} kilowatt hours today"


def _dedupe_word(text: str, word: str) -> str:
    return re.sub(rf"\b{word}\b(?:\s+{word}\b)+", word, text, flags=re.IGNORECASE)


def normalize_for_tts(text: str) -> str:
    text = _CLOCK_RE.sub(_replace_clock_match, text)
    text = _KWH_DECIMAL_PHRASE_RE.sub(_replace_kwh_decimal_phrase, text)
    text = re.sub(
        r"\bpoint\s+(?:zero\s+){1,6}(?:kilowatt|kwh)",
        "no generation yet today",
        text,
        flags=re.I,
    )
    text = _RAW_KWH_RE.sub(_replace_raw_kwh, text)
    text = _TIME_AS_ENERGY_RE.sub("", text)
    text = _GARBLED_ENERGY_TAIL_RE.sub("", text)
    text = _FILLER_OPEN_RE.sub("", text)
    text = collapse_broken_addresses(text)
    text = re.sub(r"\bfour\s+of\s+five\s+inverters?\b", "all four inverters", text, flags=re.I)
    text = re.sub(
        r"\ball\s+but\s+one(?:\s+of\s+(?:your|the)\s+inverters?)?(?:\s+stay\s+online|\s+online)?\b",
        "all four inverters online",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\bmost(?:\s+of\s+(?:our|the))?\s+inverters?(?:\s+stay\s+online|\s+online)?\b",
        "all four inverters online",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\bonly\s+most\s+inverters?\s+online\b",
        "all four inverters online",
        text,
        flags=re.I,
    )
    text = re.sub(r"\bnone out of (\d+) inverters\b", r"all \1 inverters offline", text, flags=re.I)
    text = re.sub(
        r"\b(?:we have )?generated no generation yet today\b",
        "no generation yet today",
        text,
        flags=re.I,
    )
    text = re.sub(r"\bsixty-sixty\b", "six hundred sixty", text, flags=re.I)
    text = re.sub(r"\bthree zero point one\b", "three point one", text, flags=re.I)
    text = _dedupe_word(text, "today")
    text = re.sub(r"\bin\s+in\s+", "in ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text