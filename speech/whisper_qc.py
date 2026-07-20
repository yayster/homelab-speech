"""Whisper quality control — transcribe Piper output and score fidelity."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
import tempfile
import wave

_DIGIT_TIME_RE = re.compile(r"\d\s*-\s*\d\s*-\s*\d")
_COLLAPSED_TIME_RE = re.compile(r"\b\d{3}\s*p\.?\s*m\.?\b", re.IGNORECASE)
_WATT_GARBAGE_RE = re.compile(r"\b\d{1,4}\s+in\s+\d{1,4}\s+watts?\b", re.IGNORECASE)
_ADDRESS_GARBAGE_RE = re.compile(
    r"\b(?:mangles?|mangel|mangled avenue|evan yu|avenue yu|riverton yu)\b",
    re.IGNORECASE,
)
_INVERTER_RE = re.compile(
    r"\b(\d+)\s+out\s+of\s+(\d+)\s+inverters?\b|\bfour\s+of\s+five\s+inverters?\b|"
    r"\ball\s+but\s+one\b|\bmost\s+inverters?\b",
    re.IGNORECASE,
)
_WATTS_DIGIT_RE = re.compile(r"\b(\d{1,5})\s+watts?\b", re.IGNORECASE)
_VERBAL_HUNDREDS_RE = re.compile(
    r"\b((?:one|two|three|four|five|six|seven|eight|nine)\s+hundred(?:\s+and\s+)?"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:\s+\w+)?)\s+watts?\b",
    re.IGNORECASE,
)
_SITE_OK_RE = re.compile(
    r"\b(?:river\s+house|riverhouse|riverton|homestead|yellow\s+house|"
    r"middle\s+of\s+the\s+block|five\s+hundred\s+block|"
    r"our\s+(?:system|roof|array|place)|the\s+array)\b",
    re.IGNORECASE,
)

# Function words ignored when comparing content (hallucination / fidelity checks).
_STOPWORDS = frozenset(
    """
    a an the and or but if as at by for from in into of on onto to with without
    is are was were be been being am it its this that these those there here
    i you he she we they me him her us them my your his our their
    do does did done have has had having will would shall should can could
    may might must now then so just than too very not no nor only also
    about up out over under again further once more less most some any all
    each few other such own same than too very s t d ll ve re
    """.split()
)

_NUMBER_WORDS = {
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
    "thirteen": "13",
    "fourteen": "14",
    "fifteen": "15",
    "sixteen": "16",
    "seventeen": "17",
    "eighteen": "18",
    "nineteen": "19",
    "twenty": "20",
    "thirty": "30",
    "forty": "40",
    "fifty": "50",
    "sixty": "60",
    "seventy": "70",
    "eighty": "80",
    "ninety": "90",
    "hundred": "100",
    "thousand": "1000",
}


@dataclass(frozen=True)
class QCResult:
    ok: bool
    heard: str
    issues: tuple[str, ...]
    score: float


@dataclass(frozen=True)
class FidelityMetrics:
    """Content-word precision/recall between intended script and Whisper transcript."""

    recall: float
    precision: float
    extra_words: tuple[str, ...]
    missing_words: tuple[str, ...]
    intended_content: int
    heard_content: int


class WhisperQC:
    def __init__(
        self,
        *,
        enabled: bool = True,
        model_size: str = "tiny.en",
        sample_rate: int = 22050,
        min_score: float = 0.72,
        min_coverage: float = 0.55,
        min_content_recall: float = 0.72,
        min_content_precision: float = 0.78,
        max_extra_content_words: int = 2,
    ):
        self.enabled = enabled
        self.model_size = model_size
        self.sample_rate = sample_rate
        self.min_score = min_score
        self.min_coverage = min_coverage
        self.min_content_recall = min_content_recall
        self.min_content_precision = min_content_precision
        self.max_extra_content_words = max_extra_content_words
        self._model = None

    def _load_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        return self._model

    @staticmethod
    def pcm_to_wav(pcm: bytes, path: Path, sample_rate: int) -> None:
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(pcm)

    def transcribe_pcm(self, pcm: bytes) -> str:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)
        try:
            self.pcm_to_wav(pcm, wav_path, self.sample_rate)
            segments, _ = self._load_model().transcribe(str(wav_path))
            return " ".join(segment.text.strip() for segment in segments)
        finally:
            wav_path.unlink(missing_ok=True)

    @staticmethod
    def _expected_watt_values(intended: str) -> list[int]:
        values: list[int] = []
        for match in _WATTS_DIGIT_RE.finditer(intended):
            values.append(int(match.group(1)))
        word_to_num = {
            "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
            "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
            "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
            "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
        }

        def words_to_int(parts: list[str]) -> int | None:
            total = 0
            current = 0
            for part in parts:
                if part == "hundred":
                    current = max(current, 1) * 100
                elif part == "and":
                    continue
                elif part in word_to_num:
                    current += word_to_num[part]
                else:
                    return None
            total += current
            return total

        for match in _VERBAL_HUNDREDS_RE.finditer(intended.lower()):
            chunk = match.group(1).lower().replace("-", " ")
            parts = [p for p in re.split(r"\s+", chunk) if p not in {"watts", "watt"}]
            parsed = words_to_int(parts)
            if parsed is not None:
                values.append(parsed)

        verbal_power = re.search(
            r"\b((?:one|two|three|four|five|six|seven|eight|nine)\s+hundred"
            r"(?:\s+and\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|"
            r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
            r"nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety))?)\s+watts?\b",
            intended.lower(),
        )
        if verbal_power:
            values.append(verbal_power.group(1).strip())
        return values

    @staticmethod
    def _mentions_place(text: str) -> bool:
        from address_speech import mentions_place

        return mentions_place(text)

    @staticmethod
    def is_solar_script(text: str) -> bool:
        """True when the script looks like a solar/power announcement."""
        lower = text.lower()
        return bool(
            re.search(r"\bwatt", lower)
            or re.search(r"\binverter", lower)
            or re.search(r"\bkilowatt", lower)
            or re.search(r"\bkwh\b", lower)
        )

    @staticmethod
    def _normalize_token(token: str) -> str:
        t = token.lower().strip("'")
        if t in _NUMBER_WORDS:
            return _NUMBER_WORDS[t]
        # Collapse "point" fractions loosely: leave as-is; digits stay digits.
        if t.endswith("s") and len(t) > 3 and t[:-1] in _NUMBER_WORDS:
            return _NUMBER_WORDS[t[:-1]]
        # Common Whisper variants
        if t in {"pm", "p", "p.m"}:
            return "pm"
        if t in {"am", "a", "a.m"}:
            return "am"
        if t in {"kwh", "kw", "kilowatts", "kilowatt"}:
            return "kilowatt"
        if t in {"watts", "watt"}:
            return "watt"
        return t

    @classmethod
    def _content_tokens(cls, text: str) -> list[str]:
        """Content words for fidelity. Numbers are excluded (solar has its own watt checks;
        Whisper often flips eight↔8 which would false-positive otherwise)."""
        raw = re.findall(r"[a-z0-9]+", text.lower())
        out: list[str] = []
        for tok in raw:
            norm = cls._normalize_token(tok)
            if not norm or norm in _STOPWORDS:
                continue
            # Pure digits / number-words: skip for bag-of-words fidelity.
            if norm.isdigit() or tok in _NUMBER_WORDS or norm in {"100", "1000"}:
                continue
            if len(norm) == 1 and norm.isalpha():
                # Single letters are classic XTTS syllable junk ("Z").
                out.append(norm)
                continue
            out.append(norm)
        return out

    @classmethod
    def fidelity_metrics(cls, intended: str, heard: str) -> FidelityMetrics:
        intended_toks = cls._content_tokens(intended)
        heard_toks = cls._content_tokens(heard)
        i_set = set(intended_toks)
        h_set = set(heard_toks)
        if not i_set:
            return FidelityMetrics(
                recall=1.0 if not h_set else 0.0,
                precision=1.0 if not h_set else 0.0,
                extra_words=tuple(sorted(h_set)),
                missing_words=(),
                intended_content=0,
                heard_content=len(h_set),
            )
        overlap = i_set & h_set
        recall = len(overlap) / len(i_set)
        precision = len(overlap) / len(h_set) if h_set else 0.0
        return FidelityMetrics(
            recall=recall,
            precision=precision,
            extra_words=tuple(sorted(h_set - i_set)),
            missing_words=tuple(sorted(i_set - h_set)),
            intended_content=len(i_set),
            heard_content=len(h_set),
        )

    def detect_fidelity_issues(self, intended: str, heard: str) -> list[str]:
        """Flag hallucinations / poor match that solar-specific rules miss."""
        issues: list[str] = []
        metrics = self.fidelity_metrics(intended, heard)
        if metrics.intended_content == 0:
            return issues

        # Single-letter extras are almost always TTS junk ("Z", "A").
        letter_junk = [w for w in metrics.extra_words if len(w) == 1 and w.isalpha()]
        if letter_junk:
            issues.append(
                f"hallucinated syllable junk in audio: {', '.join(letter_junk[:6])}"
            )

        if len(metrics.extra_words) > self.max_extra_content_words:
            sample = ", ".join(metrics.extra_words[:8])
            issues.append(
                f"hallucinated/extra words in audio ({len(metrics.extra_words)}): {sample}"
            )
        elif (
            metrics.precision < self.min_content_precision
            and len(metrics.extra_words) >= 1
            and metrics.heard_content >= 3
        ):
            sample = ", ".join(metrics.extra_words[:8])
            issues.append(f"low content precision ({metrics.precision:.2f}): extras={sample}")

        if metrics.recall < self.min_content_recall and metrics.intended_content >= 4:
            issues.append(
                f"poor content recall ({metrics.recall:.2f}; "
                f"missing e.g. {', '.join(metrics.missing_words[:6])})"
            )

        # Heard much longer than intended → likely invented filler mid-utterance.
        if (
            metrics.intended_content >= 6
            and metrics.heard_content >= metrics.intended_content + 3
            and metrics.precision < 0.9
        ):
            issues.append("heard much longer than intended (likely invented filler)")

        return issues

    @staticmethod
    def detect_issues(intended: str, heard: str) -> list[str]:
        """Solar-oriented + structural issues. Fidelity is layered in evaluate()."""
        issues: list[str] = []
        intended_lower = intended.lower()
        heard_lower = heard.lower()
        intended_clean = intended.strip()
        heard_clean = heard.strip()
        is_solar = WhisperQC.is_solar_script(intended)

        if is_solar and len(intended_clean) < 40:
            issues.append("intended text too short to announce")
        if is_solar and len(intended_clean) >= 40 and "watt" not in intended_lower:
            issues.append("intended text missing power reading")

        if len(intended_clean) >= 40 and len(heard_clean) < 20:
            issues.append("heard transcription too short")

        if is_solar and _DIGIT_TIME_RE.search(heard_lower):
            issues.append("digit-by-digit time")
        if is_solar and _COLLAPSED_TIME_RE.search(heard_lower):
            issues.append("collapsed numeric time")
        if _WATT_GARBAGE_RE.search(heard_lower):
            issues.append("garbled watt reading (e.g. '200 in 6 watts')")

        if WhisperQC._mentions_place(intended_lower):
            if _ADDRESS_GARBAGE_RE.search(heard_lower):
                issues.append("site name mangled")
            elif not _SITE_OK_RE.search(heard_lower):
                issues.append("site name missing or unclear")

        if len(intended) > 100:
            intended_words = len(intended_lower.split())
            heard_words = len(heard_lower.split())
            coverage = heard_words / max(intended_words, 1)
            if coverage < 0.45:
                issues.append("transcription much shorter than intended (likely truncated)")
            elif coverage < 0.58:
                issues.append("transcription shorter than intended")

        for watts in WhisperQC._expected_watt_values(intended):
            if isinstance(watts, str):
                if watts not in heard_lower and not all(
                    token in heard_lower for token in watts.split()[:2]
                ):
                    issues.append(f"expected '{watts} watts' not clearly heard")
                continue
            if str(watts) not in heard_lower.replace(",", ""):
                verbal_ok = False
                if watts >= 100 and "hundred" in heard_lower:
                    hundreds = watts // 100
                    hundred_words = {
                        1: "one", 2: "two", 3: "three", 4: "four", 5: "five",
                        6: "six", 7: "seven", 8: "eight", 9: "nine",
                    }
                    if (
                        str(hundreds) in heard_lower
                        or hundred_words.get(hundreds, "") in heard_lower
                    ):
                        verbal_ok = True
                if watts < 100 and str(watts) in heard_lower:
                    verbal_ok = True
                if not verbal_ok:
                    issues.append(f"expected ~{watts} watts not clearly heard")
                    break

        if _INVERTER_RE.search(intended_lower):
            if "inverter" not in heard_lower and not re.search(r"\b[1-5]\s+of\s+[1-5]\b", heard_lower):
                issues.append("inverter status not heard")

        if (
            "kilowatt" in intended_lower
            and "kilowatt" not in heard_lower
            and "kwh" not in heard_lower
            and len(intended.split()) > 22
        ):
            issues.append("energy-today phrase likely dropped")

        if len(re.findall(r"\btoday\b", intended_lower)) >= 2:
            issues.append("repeated 'today' in intended text")
        if len(re.findall(r"\btoday\b", heard_lower)) >= 3:
            issues.append("repeated 'today' in heard audio")

        return issues

    def score_match(self, intended: str, heard: str, issues: list[str]) -> float:
        score = 1.0
        score -= min(0.65, 0.14 * len(issues))

        if len(intended) > 80:
            coverage = len(heard.strip()) / max(len(intended.strip()), 1)
            if coverage < self.min_coverage:
                score -= 0.35 * (1.0 - coverage / self.min_coverage)
            elif coverage < 0.75:
                score -= 0.12

        metrics = self.fidelity_metrics(intended, heard)
        if metrics.intended_content >= 4:
            # Blend precision/recall so invented mid-span junk pulls the score down
            # even when solar-specific issue list is empty.
            fidelity = 0.55 * metrics.recall + 0.45 * metrics.precision
            if fidelity < 0.95:
                score -= min(0.45, (0.95 - fidelity) * 0.9)
            if len(metrics.extra_words) > self.max_extra_content_words:
                score -= min(0.25, 0.06 * (len(metrics.extra_words) - self.max_extra_content_words))

        if WhisperQC._mentions_place(intended) and _SITE_OK_RE.search(heard.lower()):
            score += 0.05
        if _WATT_GARBAGE_RE.search(heard.lower()):
            score -= 0.25

        return max(0.0, min(1.0, score))

    def evaluate(self, intended: str, pcm: bytes) -> QCResult:
        if not self.enabled:
            return QCResult(True, "", (), 1.0)

        heard = self.transcribe_pcm(pcm)
        issues = self.detect_issues(intended, heard)
        issues.extend(self.detect_fidelity_issues(intended, heard))
        # de-dupe while preserving order
        seen: set[str] = set()
        deduped: list[str] = []
        for issue in issues:
            if issue not in seen:
                seen.add(issue)
                deduped.append(issue)
        issues = deduped

        score = self.score_match(intended, heard, issues)
        is_solar = self.is_solar_script(intended)
        ok = not issues and score >= self.min_score

        # Solar: allow a high-score override when only mild issues remain.
        if is_solar and issues and score >= max(self.min_score + 0.12, 0.86):
            hard = any(
                key in issue
                for issue in issues
                for key in (
                    "garbled watt",
                    "site name mangled",
                    "hallucinated",
                    "low content precision",
                    "poor content recall",
                    "invented filler",
                )
            )
            if not hard:
                ok = True

        # General (agent/manual) speech: fidelity is the gate. Never force-fail
        # solely because the script is not a power reading.
        if not is_solar:
            hard_fail = any(
                key in issue
                for issue in issues
                for key in (
                    "hallucinated",
                    "low content precision",
                    "poor content recall",
                    "invented filler",
                    "heard transcription too short",
                )
            )
            if hard_fail:
                ok = False
            elif not issues and score >= self.min_score:
                ok = True
            elif issues and score >= max(self.min_score + 0.15, 0.88) and not hard_fail:
                ok = True
            else:
                ok = bool(not issues and score >= self.min_score)

        return QCResult(ok=ok, heard=heard, issues=tuple(issues), score=score)

    def check(self, intended: str, pcm: bytes) -> tuple[bool, str, list[str]]:
        """Backward-compatible wrapper."""
        result = self.evaluate(intended, pcm)
        return result.ok, result.heard, list(result.issues)