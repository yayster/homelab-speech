from __future__ import annotations

from .models import AnnouncementContext
from .tts import format_energy_vs_yesterday_speakable


def _energy_vs_yesterday_clause(context: AnnouncementContext) -> str:
    today = context.snapshot.energy_today_kwh
    yest = context.energy_yesterday_same_time_kwh
    if today is None or yest is None:
        return ""
    if float(today) < 0.05:
        return ""
    return " " + format_energy_vs_yesterday_speakable(float(today), float(yest))


def _weather_clause(context: AnnouncementContext) -> str:
    w = context.weather
    if w is None:
        return ""
    parts: list[str] = []
    if w.wind_mps is not None:
        mph = w.wind_mps * 2.23694
        if mph < 0.5:
            parts.append("the air is nearly still")
        else:
            parts.append(f"wind around {mph:.0f} miles an hour")
    if w.temperature_c is not None:
        f = w.temperature_c * 9.0 / 5.0 + 32.0
        parts.append(f"{round(f)} degrees")
    if w.pressure_hpa is not None:
        parts.append(f"barometer {round(w.pressure_hpa)} millibars")
    if not parts:
        return ""
    return " Weather on the roof: " + ", ".join(parts) + "."


def template_announcement(context: AnnouncementContext) -> str:
    """Deterministic spoken fallback when the LLM is unavailable."""
    power = context.snapshot.power_w
    power_text = f"{power} watts" if power is not None else "an unknown amount of power"
    delta = context.power_delta_w
    if delta is None:
        delta_text = ""
    elif delta == 0:
        delta_text = ", unchanged since the last check"
    elif delta > 0:
        delta_text = f", up {delta} watts since the last check"
    else:
        delta_text = f", down {abs(delta)} watts since the last check"

    time_text = context.local_time_speakable or context.local_time_text
    place = ""
    if context.site_voice.mention_place and context.site_voice.phrase:
        place = f" at {context.site_voice.phrase}"
    subject = f"our system{place}" if place else "our system"
    weather = _weather_clause(context)
    energy_cmp = _energy_vs_yesterday_clause(context)
    if context.mention_unchanged and delta == 0:
        return (
            f"{time_text}, and {subject} is still at {power_text}, "
            f"unchanged since the last check.{energy_cmp}{weather}"
        )
    if delta == 0 and not context.mention_unchanged:
        return (
            f"{time_text}, and {subject} is producing {power_text}."
            f"{energy_cmp}{weather}"
        )
    return (
        f"{time_text}, and {subject} is producing {power_text}{delta_text}."
        f"{energy_cmp}{weather}"
    )