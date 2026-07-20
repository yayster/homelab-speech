from __future__ import annotations

from decimal import Decimal

from .models import AnnouncementContext
from .site_voice import site_voice_prompt_lines
from .tts import (
    format_energy_speakable,
    format_energy_vs_yesterday_speakable,
    format_power_speakable,
)

TONES = ("informative", "upbeat", "concise", "playful")

SYSTEM_PROMPT = """\
You write short spoken announcements for a home solar site (public demo name: River House).
Cover solar production, and when weather facts are provided, fold them into the same announcement.
Sound natural and human — a reporter voice is fine when it fits the tone.

Rules:
- Open with the "Speakable time" phrase from the user prompt — use those exact words once.
  Never use clock notation like "2:00 PM" (TTS misreads colons). Do not restate the time later.
- ONE sentence when the Scene says overnight/static brief and no weather is provided;
  otherwise up to TWO or THREE short sentences max (time open, solar, optional weather).
  Keep each sentence under ~25 words.
- Solar: use the exact inverter count from the user prompt.
  When all are online, say "all N inverters" (e.g. "all four inverters online").
  Never say "all but one", "most inverters", or "four of five". Skip energy-today when below 0.1 kWh.
- Follow "Place voice" in the user prompt. Never invent street numbers or digit-by-digit
  addresses. If told to skip the place name, use "our system" or "we" only.
- State power in plain words ("576 watts", "five hundred seventy-six watts"). Never telegraph
  digits (five-seven-six, seven-seven-one) or spell watt values digit-by-digit.
- Energy today is always kilowatt-hours. Never say "hour of energy", "half an hour of energy",
  or any time duration for stored energy. When you mention today's total, use the exact
  "Energy phrase" from the user prompt.
- When an "Energy vs yesterday" phrase is provided, include that comparison in natural words:
  today's cumulative kWh vs yesterday's cumulative kWh at this same time of day.
  Never invent the comparison if that fact block is missing.
- Weather (only if a Weather facts block is present): wind in miles per hour, temperature in
  Fahrenheit whole degrees, barometer in millibars. Do not invent forecasts or rain.
  Do not open a second time-of-day phrase for weather — weave it after solar in the same speech.
- Use only the facts provided — omit any field the user prompt does not include.
- Vary your wording from the "Recent announcements" list: different openings, verbs, and rhythm.
  Do not reuse the same sentence skeleton three times in a row.
- Do not use markdown, bullet points, emojis, or stage directions.
- Do not mention that you are an AI or language model.
"""


def pick_tone(local_hour: int, local_minute: int) -> str:
    index = (local_hour * 4 + local_minute // 15) % len(TONES)
    return TONES[index]


def quarter_slot_index(local_hour: int, local_minute: int) -> int:
    return local_hour * 4 + local_minute // 15


def should_mention_unchanged(power_delta_w: int | None, local_hour: int, local_minute: int) -> bool:
    """Every third quarter-hour, note static production when delta is zero."""
    if power_delta_w is None or power_delta_w != 0:
        return False
    return quarter_slot_index(local_hour, local_minute) % 3 == 0


def _format_power(power_w: int | None) -> str:
    if power_w is None:
        return "unknown"
    return f"{power_w} watts"


def _format_delta(delta_w: int | None) -> str:
    if delta_w is None:
        return "no prior reading"
    if delta_w == 0:
        return "unchanged since last check"
    if delta_w > 0:
        return f"up {delta_w} watts since last check"
    return f"down {abs(delta_w)} watts since last check"


def _format_energy(energy_today_kwh: Decimal | None) -> str:
    if energy_today_kwh is None:
        return "energy today unknown"
    val = float(energy_today_kwh)
    if val < 0.05:
        return "no generation yet today"
    if val < 10:
        return f"{val:.1f} kilowatt-hours today"
    return f"{val:.0f} kilowatt-hours today"


def _format_inverters(online: int | None, total: int | None) -> str:
    if online is None or total is None:
        return "inverter status unknown"
    if online == 0:
        return f"all {total} inverters offline"
    if online == total:
        return f"all {total} inverters online (say exactly: all {total} inverters online)"
    return f"{online} of {total} inverters online (say exactly this count)"


def _production_scene(context: AnnouncementContext) -> str:
    power = context.snapshot.power_w or 0
    delta = context.power_delta_w

    if context.mention_unchanged:
        return (
            "Production is unchanged since recent checks — say so briefly in your own words. "
            "Still vary phrasing from recent announcements."
        )

    if delta == 0 and power == 0 and context.local_hour < 6:
        return (
            "Overnight static — 0 watts is normal. One brief sentence. "
            "Do not mention unchanged, delta, energy today, or inverters."
        )

    if delta == 0 and power == 0 and context.local_hour >= 19:
        return (
            "Evening static — 0 watts expected. One brief sentence. "
            "Skip unchanged, energy today, and inverters unless noteworthy."
        )

    if power == 0:
        return "No current production. One sentence, no padding."

    if power > 2000:
        return "Strong production — concise and optionally upbeat."

    return "Daytime production — natural, varied, informative."


def _include_energy(context: AnnouncementContext) -> bool:
    if context.mention_unchanged:
        return False
    energy = context.snapshot.energy_today_kwh
    if energy is None:
        return False
    return float(energy) >= 0.05


def _include_inverters(context: AnnouncementContext) -> bool:
    if context.mention_unchanged:
        return False
    online = context.snapshot.inverters_online
    return online is not None and online > 0


def _include_delta(context: AnnouncementContext) -> bool:
    if context.mention_unchanged:
        return True
    delta = context.power_delta_w
    return delta is not None and delta != 0


def build_user_prompt(context: AnnouncementContext) -> str:
    """Build the text prompt. Image context can be appended via image_note later."""
    lines = [
        *site_voice_prompt_lines(context.site_voice, context.site_name),
        f"Tone: {context.tone}",
        f"Scene: {_production_scene(context)}",
        f"Speakable time (open with these exact words): {context.local_time_speakable}",
        f"Current system power: {_format_power(context.snapshot.power_w)}",
    ]

    power_w = context.snapshot.power_w
    if power_w is not None:
        lines.append(f"Power phrase (say the level this way): {format_power_speakable(power_w)}")

    if _include_delta(context):
        lines.append(f"Power change: {_format_delta(context.power_delta_w)}")
    if _include_energy(context):
        energy = context.snapshot.energy_today_kwh
        lines.append(f"Energy today: {_format_energy(energy)}")
        lines.append(
            f"Energy phrase (use these words if you mention today's total): "
            f"{format_energy_speakable(float(energy))}"
        )
        if (
            context.energy_yesterday_same_time_kwh is not None
            and context.energy_delta_vs_yesterday_kwh is not None
        ):
            y = float(context.energy_yesterday_same_time_kwh)
            d = float(context.energy_delta_vs_yesterday_kwh)
            lines.append(
                f"Yesterday at this same time (cumulative energy so far that day): "
                f"{y:.2f} kilowatt-hours"
            )
            lines.append(f"Energy change vs yesterday same time: {d:+.2f} kilowatt-hours")
            lines.append(
                "Energy vs yesterday (prefer this comparison wording; may lightly rephrase): "
                f"{format_energy_vs_yesterday_speakable(float(energy), y)}"
            )
        else:
            lines.append(
                "Energy vs yesterday: not available — do not invent a day-over-day comparison."
            )
    if _include_inverters(context):
        lines.append(
            f"Inverters: {_format_inverters(context.snapshot.inverters_online, context.snapshot.inverters_total)}"
        )

    if context.weather is not None:
        w = context.weather
        wind_mph = None if w.wind_mps is None else w.wind_mps * 2.23694
        temp_f = None if w.temperature_c is None else w.temperature_c * 9.0 / 5.0 + 32.0
        lines.append("Weather facts (include wind, temperature, and barometer; no second time open):")
        if wind_mph is not None:
            lines.append(f"  Wind: {wind_mph:.1f} miles per hour")
        if temp_f is not None:
            lines.append(f"  Temperature: {temp_f:.0f} degrees Fahrenheit")
        if w.pressure_hpa is not None:
            lines.append(f"  Barometer: {w.pressure_hpa:.0f} millibars")
    else:
        lines.append("Weather facts: none available — do not mention weather.")

    if context.recent_announcement_texts:
        lines.append("Recent announcements (vary wording — do not echo these openings or structure):")
        for idx, text in enumerate(context.recent_announcement_texts, start=1):
            lines.append(f"  {idx}. {text}")

    if context.image_note:
        lines.append(f"Visual context: {context.image_note}")

    lines.append("Write the spoken announcement now.")
    return "\n".join(lines)


def build_chat_messages(context: AnnouncementContext) -> list[dict]:
    """Ollama /api/chat message list."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(context)},
    ]