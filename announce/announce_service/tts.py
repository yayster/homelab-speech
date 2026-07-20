"""Text-to-speech helpers — speakable times and Piper-safe normalization."""

from __future__ import annotations

import re
from datetime import datetime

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

_TEENS = (
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)

_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")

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

_HOUR_WORD = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
)
_DAY_PERIOD = r"in the (?:morning|afternoon|evening)"
_LEADING_TIME_RE = re.compile(
    rf"^(?:"
    rf"(?:(?:quarter past|half past|quarter to)\s+{_HOUR_WORD}\s+{_DAY_PERIOD})"
    rf"|\d{{1,2}}\s*(?:AM|PM)"
    rf")\s*,?\s*",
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
    """
    Piper-friendly time phrases (Whisper-verified on t430 lessac voice).

    :00 → "2 PM" (never "2:00 PM")
    :15 → "quarter past one in the afternoon"
    :30 → "half past one in the afternoon"
    :45 → "quarter to two in the afternoon"
    """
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


def format_time_for_speech_from_dt(moment: datetime) -> str:
    return format_time_for_speech(moment.hour, moment.minute)


def opening_matches_speakable_time(text: str, speakable_time: str) -> bool:
    """True when the announcement opens with the required quarter-hour phrase."""
    if not text or not speakable_time:
        return True
    return text.strip().lower().startswith(speakable_time.strip().lower())


def _strip_leading_time_phrase(text: str) -> str:
    """Remove a wrong clock opening the LLM invented."""
    return _LEADING_TIME_RE.sub("", text.strip(), count=1).strip()


def enforce_speakable_time_opening(text: str, speakable_time: str) -> str:
    """Ensure the line opens with the scheduled quarter-hour phrase."""
    text = text.strip()
    speakable = speakable_time.strip()
    if not speakable:
        return text
    if opening_matches_speakable_time(text, speakable):
        if text and text[0].islower():
            return text[0].upper() + text[1:]
        return text

    body = _strip_leading_time_phrase(text)
    if body:
        merged = f"{speakable}, {body}"
    else:
        merged = speakable
    if merged and merged[0].islower():
        merged = merged[0].upper() + merged[1:]
    return merged


def integer_to_words(n: int) -> str:
    """Speakable cardinal for 0–9999 (e.g. 576 → five hundred seventy-six)."""
    if n < 0 or n > 9999:
        raise ValueError(f"unsupported integer for speech: {n}")
    if n < 10:
        return _DIGIT_WORDS[n]
    if n < 20:
        return _TEENS[n - 10]

    parts: list[str] = []
    if n >= 1000:
        thousands, n = divmod(n, 1000)
        parts.append(f"{integer_to_words(thousands)} thousand")
    if n >= 100:
        hundreds, n = divmod(n, 100)
        parts.append(f"{_DIGIT_WORDS[hundreds]} hundred")
    if n >= 20:
        tens, ones = divmod(n, 10)
        parts.append(_TENS[tens])
        if ones:
            parts.append(_DIGIT_WORDS[ones])
    elif n >= 10:
        parts.append(_TEENS[n - 10])
    elif n > 0:
        parts.append(_DIGIT_WORDS[n])
    return " ".join(parts)


def format_power_speakable(power_w: int) -> str:
    return f"{integer_to_words(power_w)} watts"


def format_energy_amount_speakable(energy_kwh: float) -> str:
    """Speakable kWh amount without 'today' (for comparisons)."""
    if energy_kwh < 0.05:
        return "zero kilowatt-hours"
    # Round first so e.g. 9.97 → 10.0 (not whole=9, tenths=10 → IndexError)
    if energy_kwh < 10:
        rounded = round(float(energy_kwh), 1)
        if rounded >= 10:
            return f"{integer_to_words(int(round(rounded)))} kilowatt-hours"
        whole = int(rounded)
        frac_digit = int(round((rounded - whole) * 10))
        if frac_digit >= 10:
            whole += 1
            frac_digit = 0
        if whole >= 10 and frac_digit == 0:
            return f"{integer_to_words(whole)} kilowatt-hours"
        if frac_digit <= 0:
            return f"{integer_to_words(whole)} kilowatt-hours"
        whole_words = integer_to_words(whole) if whole else "zero"
        return f"{whole_words} point {_DIGIT_WORDS[frac_digit]} kilowatt-hours"
    return f"{integer_to_words(int(round(float(energy_kwh))))} kilowatt-hours"


def format_energy_speakable(energy_kwh: float) -> str:
    """Speakable energy-today phrase for the LLM to follow."""
    if energy_kwh < 0.05:
        return "no generation yet today"
    amount = format_energy_amount_speakable(energy_kwh)
    if amount.endswith(" kilowatt-hours"):
        return f"{amount} today"
    return amount


def format_energy_vs_yesterday_speakable(
    energy_today_kwh: float,
    energy_yesterday_kwh: float,
) -> str:
    """Exact comparison phrase the LLM should paraphrase carefully."""
    today = format_energy_amount_speakable(energy_today_kwh)
    delta = energy_today_kwh - energy_yesterday_kwh
    abs_delta = abs(delta)
    # Round delta for speech (one decimal under 10 kWh, whole above)
    if abs_delta < 10:
        delta_amt = format_energy_amount_speakable(round(abs_delta, 1))
    else:
        delta_amt = format_energy_amount_speakable(float(int(round(abs_delta))))
    if abs_delta < 0.05:
        return (
            f"Today's total is {today}, about the same as yesterday "
            f"at this same time."
        )
    if delta > 0:
        return (
            f"Today's total is {today}, which is up {delta_amt} from the total "
            f"generated yesterday at this same time."
        )
    return (
        f"Today's total is {today}, which is down {delta_amt} from the total "
        f"generated yesterday at this same time."
    )


def format_site_name_for_speech(site_name: str) -> str:
    """
    Legacy speakable site — prefer site_voice.phrase from pick_site_voice().

    Formal addresses are not spoken digit-by-digit anymore.
    """
    if re.match(r"^\d+\s+", site_name.strip()):
        return "the River House"
    return site_name


def _replace_clock_match(match: re.Match[str]) -> str:
    hour12 = int(match.group(1))
    minute = int(match.group(2))
    ampm = match.group(3)
    return format_time_for_speech(hour24_from_12h(hour12, ampm), minute)


_WORD_NUM = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety)"
)
_KWH_DECIMAL_PHRASE_RE = re.compile(
    rf"\b(({_WORD_NUM})\s+)?point[\s-]+({_WORD_NUM})\s*kilowatt[\s-]*hours?(\s+today)?",
    re.IGNORECASE,
)
_VERBAL_ZERO_DECIMAL_RE = re.compile(
    r"\bpoint\s+(?:zero\s+){1,6}(?:kilowatt|kwh)",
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
    """Rewrite clock times and common LLM phrasing Piper reads poorly."""
    from .address_speech import collapse_broken_addresses

    text = _CLOCK_RE.sub(_replace_clock_match, text)
    text = _KWH_DECIMAL_PHRASE_RE.sub(_replace_kwh_decimal_phrase, text)
    text = _VERBAL_ZERO_DECIMAL_RE.sub("no generation yet today", text)
    text = _RAW_KWH_RE.sub(_replace_raw_kwh, text)
    text = _TIME_AS_ENERGY_RE.sub("", text)
    text = _GARBLED_ENERGY_TAIL_RE.sub("", text)
    text = _FILLER_OPEN_RE.sub("", text)
    text = collapse_broken_addresses(text)
    text = re.sub(
        r"\bfour\s+of\s+five\s+inverters?\b",
        "all four inverters",
        text,
        flags=re.I,
    )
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