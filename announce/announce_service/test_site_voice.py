"""Quick checks for site voice rotation and address collapse."""

from __future__ import annotations

from announce_service.address_speech import collapse_broken_addresses, mentions_place
from announce_service.site_voice import pick_site_voice
from announce_service.tts import normalize_for_tts


def test_pick_site_voice_omits_every_third_slot() -> None:
    voice = pick_site_voice(local_hour=6, local_minute=0, tone="concise")
    assert voice.mention_place is False
    assert voice.phrase is None


def test_collapse_digit_salad_to_river_house() -> None:
    raw = "Power rose at five four six Riverton Avenue today."
    cleaned = collapse_broken_addresses(raw)
    assert "five four six" not in cleaned.lower()
    assert "river house" in cleaned.lower()


def test_normalize_strips_hundreds_form() -> None:
    text = normalize_for_tts(
        "At five hundred forty-six Riverton we are at 600 watts with all four inverters online."
    )
    assert "five hundred forty" not in text.lower()
    assert "river house" in text.lower() or "600" in text or "six hundred" in text.lower()


def test_mentions_place_detects_site_not_bare_power() -> None:
    assert mentions_place("the River House is bright")
    assert not mentions_place("producing six hundred watts with four inverters")
