"""Progressive text repair when Whisper QC flags Piper output."""

from __future__ import annotations

import re

from tts_normalize import normalize_for_tts

MIN_SPEAKABLE_CHARS = 48

_ENERGY_CLAUSE_RE = re.compile(
    r",?\s*(?:with|and(?: we've)?|adding)\s+"
    r"(?:point[\s-]?(?:one|zero)|zero point one|no generation yet today|"
    r"\d+(?:\.\d+)?\s*(?:kilowatt[\s-]*hours?|kwh)|"
    r"(?:one|two|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[\s-]*(?:kilowatt|kwh))"
    r"[^.]*",
    re.IGNORECASE,
)
_INVERTER_CLAUSE_RE = re.compile(
    r",?\s*(?:while|with|and)\s+"
    r"(?:all but one(?: of (?:your |the )?inverters)?|"
    r"four of five inverters(?: online)?|"
    r"\d+ out of \d+ inverters(?: online)?|"
    r"most(?: of our)? inverters(?: stay online| online)?)"
    r"[^.]*",
    re.IGNORECASE,
)
_DELTA_CLAUSE_RE = re.compile(
    r",?\s*(?:"
    r"(?:which is |and |that's )?(?:an? )?(?:impressive |solid |nice )?"
    r"(?:up|down) (?:\d+|\w+(?:\s+\w+){0,4}) watts since[^.]*|"
    r"after (?:a |an )?(?:drop|fall|jump|gain|climb|rise) (?:of )?"
    r"(?:\d+|\w+(?:\s+\w+){0,4}) watts?[^.]*|"
    r"(?:saw )?power (?:climb|rose|fell|drop(?:ped)?) [^.]{0,80}?to [^.]{0,60}?(?=,|\.|$)"
    r")",
    re.IGNORECASE,
)
_POWER_RE = re.compile(
    r"\b(?:producing|generating|putting out|shows?|has|cranking up|chugging along at|"
    r"finds|sees|reading|humming along at|is at|is producing|has us generating|"
    r"saw power (?:climb|rise|fall|drop) (?:to )?|power (?:rose|climbed|fell|dropped) (?:to )?|"
    r"(?:climbing|falling) (?:to )?)"
    r"(?:(?:a|an|the|robust|about|around|roughly)\s+){0,3}"
    r"((?:\d{1,5}|"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety|hundred)(?:\s+(?:and\s+)?\w+){0,8}))\s+watts?)\b",
    re.IGNORECASE,
)
_CURRENT_POWER_RE = re.compile(
    r"\bto\s+((?:\d{1,5}|"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|sixty|"
    r"seventy|eighty|ninety|hundred)(?:\s+(?:and\s+)?\w+){0,8}))\s+watts?)\b",
    re.IGNORECASE,
)
_VERBAL_HOUR = (
    r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
)
_TIME_OPEN_RE = re.compile(
    rf"^("
    rf"(?:quarter past|half past|quarter to)\s+(?:{_VERBAL_HOUR})"
    rf"(?:\s+in the (?:morning|afternoon|evening))?|"
    rf"(?:{_VERBAL_HOUR})\s*(?:AM|PM)|"
    rf"\d{{1,2}}\s*(?:AM|PM)|"
    rf"\d{{1,2}}:\d{{2}}\s*(?:AM|PM)"
    rf")",
    re.IGNORECASE,
)
_TIME_PRESENT_RE = re.compile(
    rf"\b(?:"
    rf"(?:quarter past|half past|quarter to)\s+(?:{_VERBAL_HOUR})|"
    rf"(?:{_VERBAL_HOUR})\s*(?:AM|PM)|"
    rf"\d{{1,2}}\s*(?:AM|PM)"
    rf")\b",
    re.IGNORECASE,
)
_INVERTER_FACT_RE = re.compile(
    r"\b(\d+)\s+out\s+of\s+(\d+)\s+inverters?\b|"
    r"\bfour\s+of\s+five\s+inverters?\b|"
    r"\ball\s+but\s+one(?:\s+of\s+(?:your|the)\s+inverters?)?\b|"
    r"\bmost(?:\s+of\s+our)?\s+inverters?\b",
    re.IGNORECASE,
)
_FILLER_RE = re.compile(
    r"\b(?:has our system|finds|shows us|sees)\s+",
    re.IGNORECASE,
)
_WATTS_PRESENT_RE = re.compile(r"\bwatts?\b", re.IGNORECASE)


def is_speakable(text: str) -> bool:
    cleaned = text.strip()
    if len(cleaned) < MIN_SPEAKABLE_CHARS:
        return False
    if not _WATTS_PRESENT_RE.search(cleaned):
        return False
    if not _TIME_PRESENT_RE.search(cleaned):
        return False
    return True


def _strip_site_clause(text: str) -> str:
    """Drop optional site/place clauses so repair can shorten solar scripts."""
    text = re.sub(
        r"\s+at\s+(?:the\s+)?(?:river\s+house|riverhouse|riverton|"
        r"homestead|"
        r"(?:five\s+){2,4}six\s+\w+(?:\s+avenue)?|"
        r"five\s+forty[- ]six\s+\w+(?:\s+avenue)?|"
        r"our\s+(?:roof|place)|the\s+array|"
        r"the\s+yellow\s+house\s+in\s+the\s+middle\s+of\s+the\s+block|"
        r"the\s+house)\s*",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\s+(?:at\s+)?(?:five\s+){2,4}six\s+\w+(?:\s+avenue)?\s*",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", text).strip()


def _split_long_sentences(text: str, max_len: int = 175) -> str:
    if len(text) <= max_len:
        return text
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    if len(parts) >= 2:
        return f"{parts[0].strip()} {parts[1].strip()}".strip()
    for sep in (" while ", " with ", "; "):
        if sep in text:
            left, right = text.split(sep, 1)
            return f"{left.strip()}. {right.strip()}"
    return text[:max_len].rsplit(" ", 1)[0] + "."


def _extract_power_phrase(text: str) -> str | None:
    match = _POWER_RE.search(text)
    if match:
        return match.group(1).strip()
    match = _CURRENT_POWER_RE.search(text)
    if match:
        return match.group(1).strip()
    return None


def _minimal_core(text: str) -> str:
    time_match = _TIME_OPEN_RE.search(text)
    power_phrase = _extract_power_phrase(text)
    inverter_match = _INVERTER_FACT_RE.search(text)

    if not time_match or not power_phrase:
        fallback = _split_long_sentences(_strip_site_clause(text), max_len=140)
        return fallback if is_speakable(fallback) else text

    time_phrase = time_match.group(1).strip()
    sentences = [f"{time_phrase}, the system is at {power_phrase}."]

    if inverter_match:
        inv = inverter_match.group(0).lower()
        if "all but one" in inv or "most" in inv or "four of five" in inv:
            sentences.append("Four of five inverters are online.")
        else:
            sentences.append(inverter_match.group(0).strip().capitalize() + ".")

    rebuilt = " ".join(sentences)
    return rebuilt if is_speakable(rebuilt) else text


def repair_for_attempt(text: str, attempt: int) -> str:
    """Return progressively shorter/safer text for each QC attempt."""
    base = normalize_for_tts(text)
    candidates: list[str] = []

    if attempt <= 0:
        candidates.append(_split_long_sentences(base))
    elif attempt == 1:
        current = _ENERGY_CLAUSE_RE.sub("", base)
        current = re.sub(r"\s+,", ",", current)
        candidates.append(_split_long_sentences(current.strip().rstrip(",")))
    elif attempt == 2:
        current = _ENERGY_CLAUSE_RE.sub("", base)
        current = _INVERTER_CLAUSE_RE.sub("", current)
        current = _strip_site_clause(current)
        current = _FILLER_RE.sub(" ", current)
        candidates.append(_split_long_sentences(current.strip(), max_len=150))
    elif attempt == 3:
        current = _ENERGY_CLAUSE_RE.sub("", base)
        current = _INVERTER_CLAUSE_RE.sub("", current)
        current = _DELTA_CLAUSE_RE.sub("", current)
        current = _strip_site_clause(current)
        current = _FILLER_RE.sub(" ", current)
        candidates.append(_split_long_sentences(current.strip(), max_len=150))
    else:
        candidates.append(_minimal_core(base))

    candidates.append(_minimal_core(base))

    for candidate in candidates:
        cleaned = re.sub(r"\s+", " ", candidate).strip()
        if is_speakable(cleaned):
            return cleaned

    minimal = _minimal_core(base)
    if is_speakable(minimal):
        return minimal

    return _split_long_sentences(_strip_site_clause(base), max_len=160)