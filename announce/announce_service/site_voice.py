"""Rotating speakable site names — no street numbers on the air."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SiteVoice:
    """How the LLM should refer to the place this quarter-hour."""

    mention_place: bool
    phrase: str | None
    guidance: str


# Fictional public demo phrases — never digit-by-digit street numbers.
_VOICE_POOL: tuple[tuple[str, str], ...] = (
    ("the River House", "warm and proprietorial — your home, not a street number"),
    ("the river homestead", "neighborly, a little storybook"),
    ("our roof", "solar-forward, casual"),
    ("the array at River House", "lightly technical but still human"),
    ("here at River House", "brief and local"),
    (
        "the yellow house in the middle of the block",
        "colorful and specific — the house everyone recognizes",
    ),
    ("our place", "everyday and unpretentious"),
)

_MORNING_PHRASES = (
    ("the river roof", "morning light — panels coming alive"),
    ("the homestead", "quiet dawn at home"),
)

_EVENING_PHRASES = (
    ("the homestead", "evening wind-down — short and soft"),
    ("our place", "end-of-day, domestic"),
)

_OMIT_GUIDANCE = (
    "Do not name the address or street this time. "
    "Say 'our system', 'we', or 'the array' — keep the place implicit."
)


def pick_site_voice(local_hour: int, local_minute: int, tone: str) -> SiteVoice:
    """
    Pick a site voice for this quarter-hour slot.

    Roughly one announcement in three skips naming the place entirely.
    Morning and evening slots get mood-matched phrases.
    """
    slot = local_hour * 4 + local_minute // 15

    if slot % 3 == 0:
        return SiteVoice(mention_place=False, phrase=None, guidance=_OMIT_GUIDANCE)

    if local_hour < 9 and slot % 2 == 1:
        phrase, hint = _MORNING_PHRASES[slot % len(_MORNING_PHRASES)]
        return SiteVoice(mention_place=True, phrase=phrase, guidance=hint)

    if local_hour >= 18:
        phrase, hint = _EVENING_PHRASES[slot % len(_EVENING_PHRASES)]
        return SiteVoice(mention_place=True, phrase=phrase, guidance=hint)

    if tone == "playful" and slot % 5 == 4:
        return SiteVoice(
            mention_place=True,
            phrase="the River House",
            guidance="playful wink — homestead beats house numbers",
        )

    phrase, hint = _VOICE_POOL[slot % len(_VOICE_POOL)]
    return SiteVoice(mention_place=True, phrase=phrase, guidance=hint)


def site_voice_prompt_lines(voice: SiteVoice, formal_site_name: str) -> list[str]:
    """Lines for the LLM user prompt."""
    lines = [
        f"Site (records only — never invent a street number): {formal_site_name}",
        f"Place voice this quarter: {voice.guidance}",
    ]
    if voice.mention_place and voice.phrase:
        lines.append(
            f"If you name the place, use exactly this phrase: {voice.phrase}. "
            "Never invent street numbers or digit-by-digit addresses."
        )
    else:
        lines.append("Do not name the place or any street number this quarter.")
    return lines
