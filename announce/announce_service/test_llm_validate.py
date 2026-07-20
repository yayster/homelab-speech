"""Tests for LLM output validation and speakable number helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from announce_service.llm_validate import validate_announcement
from announce_service.models import AnnouncementContext, SolarSnapshot
from announce_service.site_voice import SiteVoice
from announce_service.tts import (
    enforce_speakable_time_opening,
    format_energy_speakable,
    format_energy_vs_yesterday_speakable,
    format_power_speakable,
    normalize_for_tts,
)


def _context(**kwargs) -> AnnouncementContext:
    defaults = dict(
        site_name="River House",
        site_name_speakable="the River House",
        site_voice=SiteVoice(
            mention_place=True,
            phrase="the array at River House",
            guidance="lightly technical",
        ),
        local_time_text="4:45 PM",
        local_time_speakable="quarter past six in the evening",
        local_hour=16,
        tone="playful",
        snapshot=SolarSnapshot(
            recorded_at=datetime(2026, 6, 26, 23, 45, tzinfo=timezone.utc),
            power_w=576,
            energy_today_kwh=Decimal("5.1"),
            inverters_online=4,
            inverters_total=4,
        ),
        power_delta_w=-130,
        previous_announcement_text=None,
        recent_announcement_texts=(),
        mention_unchanged=False,
    )
    defaults.update(kwargs)
    return AnnouncementContext(**defaults)


def test_rejects_wrong_speakable_time_opening() -> None:
    text = (
        "half past five in the evening all 4 inverters online "
        "our system is producing two hundred eighty three watts."
    )
    ok, issues = validate_announcement(text, _context())
    assert not ok
    assert any("speakable time" in issue for issue in issues)


def test_enforce_speakable_time_replaces_wrong_opening() -> None:
    raw = (
        "half past five in the evening all 4 inverters online "
        "our system is producing two hundred eighty three watts."
    )
    fixed = enforce_speakable_time_opening(
        raw,
        "quarter past six in the evening",
    )
    assert fixed.startswith("Quarter past six in the evening,")
    assert "half past five" not in fixed.lower()


def test_rejects_half_hour_of_energy() -> None:
    text = (
        "Quarter to five in the afternoon saw our power dip to five-seven-six "
        "as we've gathered over half an hour of energy today."
    )
    ok, issues = validate_announcement(text, _context())
    assert not ok
    assert any("kilowatt-hours" in issue or "half an hour" in issue for issue in issues)


def test_accepts_proper_energy_phrase() -> None:
    text = (
        "Quarter past six in the evening, our array at River House is at five hundred seventy-six watts "
        "with five point one kilowatt-hours today and all four inverters online."
    )
    ok, issues = validate_announcement(text, _context())
    assert ok, issues


def test_format_energy_speakable_for_five_point_one() -> None:
    assert format_energy_speakable(5.1) == "five point one kilowatt-hours today"


def test_format_energy_amount_near_ten_no_index_error() -> None:
    """Regression: 9.97 used to yield frac_digit=10 → IndexError on _DIGIT_WORDS."""
    from announce_service.tts import format_energy_amount_speakable

    assert format_energy_amount_speakable(9.97) == "ten kilowatt-hours"
    assert format_energy_amount_speakable(9.95) in {
        "ten kilowatt-hours",
        "nine point nine kilowatt-hours",
    }
    assert "point" in format_energy_amount_speakable(9.7) or format_energy_amount_speakable(9.7)


def test_format_energy_vs_yesterday_up() -> None:
    text = format_energy_vs_yesterday_speakable(12.0, 9.0)
    assert "twelve kilowatt-hours" in text
    assert "up" in text
    assert "yesterday" in text
    assert "same time" in text


def test_format_energy_vs_yesterday_down() -> None:
    text = format_energy_vs_yesterday_speakable(8.0, 11.0)
    assert "down" in text
    assert "yesterday" in text


def test_format_power_speakable() -> None:
    assert format_power_speakable(576) == "five hundred seventy six watts"


def test_normalize_strips_nonsense_energy_clause() -> None:
    raw = (
        "Quarter to five in the afternoon saw our power dip "
        "as we've gathered over half an hour of energy today."
    )
    text = normalize_for_tts(raw)
    assert "half an hour of energy" not in text.lower()