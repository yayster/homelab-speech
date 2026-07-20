#!/usr/bin/env python3
"""Unit tests for Whisper QC heuristics and repair passes."""

from __future__ import annotations

import unittest

from tts_normalize import normalize_for_tts
from tts_repair import repair_for_attempt
from whisper_qc import WhisperQC


INTENDED_815 = (
    "Quarter past eight in the morning at the River House has our system "
    "cranking up a robust two hundred and six watts, which is an impressive ninety-two "
    "watt jump since we last checked, with point-one kilowatt-hours already added to "
    "today's total while all but one of your inverters stay online."
)

HEARD_815_BAD = (
    "Quarter past 8 in the morning at 546 Mangles, Evan Yu has our system cranking up "
    "a robust 200 in 6 watts, which is an im"
)


class WhisperQCTests(unittest.TestCase):
    def test_detects_815_garbling(self) -> None:
        issues = WhisperQC.detect_issues(INTENDED_815, HEARD_815_BAD)
        self.assertIn("garbled watt reading (e.g. '200 in 6 watts')", issues)
        self.assertIn("site name mangled", issues)
        self.assertTrue(any("truncat" in issue or "shorter" in issue for issue in issues))

    def test_detects_missing_inverter_line(self) -> None:
        heard = (
            "Quarter past eight in the morning, the system is at two hundred and six watts."
        )
        issues = WhisperQC.detect_issues(INTENDED_815, heard)
        self.assertIn("inverter status not heard", issues)

    def test_good_transcript_passes(self) -> None:
        intended = (
            "Quarter past eight in the morning, the system is at two hundred and six watts. "
            "Four of five inverters are online."
        )
        heard = intended
        issues = WhisperQC.detect_issues(intended, heard)
        qc = WhisperQC(enabled=False)
        score = qc.score_match(intended, heard, issues)
        self.assertEqual(issues, [])
        self.assertGreaterEqual(score, 0.85)
        self.assertEqual(qc.detect_fidelity_issues(intended, heard), [])

    def test_agent_speech_does_not_require_power_reading(self) -> None:
        intended = (
            "Hello. Take a slow breath with me. Soft light, quiet air, and nothing urgent "
            "for a moment. You are safe here."
        )
        heard = intended
        issues = WhisperQC.detect_issues(intended, heard)
        self.assertNotIn("intended text missing power reading", issues)
        self.assertFalse(WhisperQC.is_solar_script(intended))

    def test_detects_xtts_mid_utterance_hallucinations(self) -> None:
        """Regression: mid-utterance invented names should fail fidelity QC."""
        intended = (
            "Hello. Take a slow breath with me. Soft light, quiet air, and nothing urgent "
            "for a moment. You are safe here. Let your shoulders drop, and let the room "
            "hold you gently."
        )
        heard = (
            "Hello. Now Kia, take a slow breath with me. Now a sun. Soft light, quiet air, "
            "and nothing urgent for a moment. Adya, the Z. You are safe her. Let your "
            "shoulders drop, and let the room hold you gently."
        )
        qc = WhisperQC(enabled=False)
        fidelity = qc.detect_fidelity_issues(intended, heard)
        self.assertTrue(
            any("hallucin" in i or "precision" in i or "filler" in i for i in fidelity),
            msg=fidelity,
        )
        metrics = qc.fidelity_metrics(intended, heard)
        self.assertLess(metrics.precision, 0.85)
        self.assertIn("adya", metrics.extra_words)
        self.assertIn("kia", metrics.extra_words)
        self.assertTrue(
            any("syllable junk" in i for i in fidelity) or "z" in metrics.extra_words,
            msg=fidelity,
        )
        score = qc.score_match(intended, heard, fidelity)
        self.assertLess(score, 0.86)

    def test_clean_agent_transcript_high_fidelity(self) -> None:
        intended = (
            "Ready for review. The speaker warmup and quality control changes are live."
        )
        heard = intended
        qc = WhisperQC(enabled=False)
        self.assertEqual(qc.detect_fidelity_issues(intended, heard), [])
        metrics = qc.fidelity_metrics(intended, heard)
        self.assertGreaterEqual(metrics.precision, 0.99)
        self.assertGreaterEqual(metrics.recall, 0.99)

    def test_number_word_normalization_does_not_false_positive(self) -> None:
        intended = "The system is at two hundred and six watts with four of five inverters."
        heard = "The system is at 206 watts with 4 of 5 inverters."
        qc = WhisperQC(enabled=False)
        fidelity = qc.detect_fidelity_issues(intended, heard)
        self.assertEqual(fidelity, [], msg=fidelity)


class EnergyNormalizeTests(unittest.TestCase):
    def test_three_point_one_kwh_no_double_today(self) -> None:
        text = normalize_for_tts(
            "we collected three point one kilowatt-hours today with four of five inverters online."
        )
        self.assertEqual(text.lower().count("today"), 1)
        self.assertIn("three point one kilowatt hours today", text.lower())


class HalfPastRegressionTests(unittest.TestCase):
    def test_attempt_3_does_not_reduce_to_half_past_only(self) -> None:
        text = (
            "Half past one in the afternoon saw power climb ninety-seven watts to six hundred "
            "ninety-six at the River House, adding twenty-nine kilowatt-hours to the "
            "day's total with four of five inverters online."
        )
        for attempt in range(5):
            repaired = repair_for_attempt(text, attempt)
            self.assertNotEqual(repaired.strip().lower(), "half past.")
            self.assertGreater(len(repaired), 40, msg=f"attempt {attempt}: {repaired!r}")
            self.assertIn("watt", repaired.lower())


class NormalizeRepairTests(unittest.TestCase):
    def test_normalize_fixes_inverter_phrase(self) -> None:
        text = normalize_for_tts(
            "All but one of your inverters stay online at the River House."
        )
        self.assertIn("all four inverters online", text.lower())

    def test_normalize_collapses_digit_salad_site(self) -> None:
        text = normalize_for_tts(
            "Power is up at five four six Riverton Avenue with four of five inverters online."
        )
        self.assertIn("river house", text.lower())
        self.assertNotIn("five four six", text.lower())

    def test_normalize_fixes_point_one_energy(self) -> None:
        text = normalize_for_tts("with point-one kilowatt-hours already added today.")
        self.assertEqual(text.lower().count("today"), 1)
        self.assertIn("zero point one kilowatt hours", text.lower())

    def test_repair_progressively_shortens(self) -> None:
        lengths = [len(repair_for_attempt(INTENDED_815, i)) for i in range(5)]
        self.assertGreater(lengths[0], lengths[-1])
        self.assertIn("all four inverters", repair_for_attempt(INTENDED_815, 0).lower())

    def test_minimal_core_keeps_time_power_inverters(self) -> None:
        minimal = repair_for_attempt(INTENDED_815, 4)
        self.assertIn("quarter past eight", minimal.lower())
        self.assertIn("watts", minimal.lower())
        self.assertIn("all four inverters", minimal.lower())


if __name__ == "__main__":
    unittest.main()
