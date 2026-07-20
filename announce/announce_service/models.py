from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .site_voice import SiteVoice


@dataclass(frozen=True)
class SolarSnapshot:
    recorded_at: datetime
    power_w: int | None
    energy_today_kwh: Decimal | None
    inverters_online: int | None
    inverters_total: int | None


@dataclass(frozen=True)
class WeatherSnapshot:
    """Roof weather station (optional; from weather DB)."""

    recorded_at: datetime
    wind_mps: float | None
    temperature_c: float | None
    pressure_hpa: float | None


@dataclass(frozen=True)
class AnnouncementContext:
    site_name: str
    site_name_speakable: str
    site_voice: SiteVoice
    local_time_text: str
    local_time_speakable: str
    local_hour: int
    tone: str
    snapshot: SolarSnapshot
    power_delta_w: int | None
    previous_announcement_text: str | None
    recent_announcement_texts: tuple[str, ...] = ()
    mention_unchanged: bool = False
    image_note: str | None = None
    weather: WeatherSnapshot | None = None
    # kWh today vs yesterday's cumulative at the same clock time
    energy_yesterday_same_time_kwh: Decimal | None = None
    energy_delta_vs_yesterday_kwh: Decimal | None = None


@dataclass
class PreparedAnnouncement:
    target_at: datetime
    local_time_text: str
    local_time_speakable: str
    tone: str
    snapshot: SolarSnapshot
    power_delta_w: int | None
    generated_text: str
    llm_model: str
    llm_error: str | None = None
    speech_queued: bool = False