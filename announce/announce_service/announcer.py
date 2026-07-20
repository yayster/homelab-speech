from __future__ import annotations

import logging
import signal
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Settings
from .db import Database
from .fallback import template_announcement
from .inverters import reconcile_counts
from .health import HealthServer, build_status
from .metrics import Metrics
from .models import AnnouncementContext, PreparedAnnouncement
from .ollama import OllamaClient
from .ollama_route import OllamaRoute, resolve_route
from .model_menu import menu_position
from .prompt import pick_tone, should_mention_unchanged
from .site_voice import pick_site_voice
from .scheduler import next_quarter_utc, sleep_until, sleep_until_next_prep
from .speech import SpeechPublisher
from .tts import (
    enforce_speakable_time_opening,
    format_site_name_for_speech,
    format_time_for_speech_from_dt,
    normalize_for_tts,
)

LOG = logging.getLogger(__name__)


class QuarterlyAnnouncer:
    def __init__(self, settings: Settings, schema_path: Path):
        self.settings = settings
        self.schema_path = schema_path
        self.db = Database(settings)
        self.llm = OllamaClient(settings)
        self.speech = SpeechPublisher(settings)
        self._running = True
        self._last_success_at: datetime | None = None
        self._last_error: str | None = None
        self._last_generated_text: str | None = None
        self._last_ollama_route: str | None = None
        self._announcements_total = 0
        self._announcements_failed = 0
        self._metrics = Metrics()
        self._health = HealthServer(
            settings.health_listen_host,
            settings.health_listen_port,
            self._health_payload,
            metrics_provider=self._metrics.render,
        )

    def _health_payload(self) -> dict:
        db_status = None
        try:
            db_status = self.db.health_check()
        except Exception as exc:  # noqa: BLE001
            db_status = {"database": "error", "error": str(exc)}
        return build_status(
            last_success_at=self._last_success_at,
            last_error=self._last_error,
            announcements_total=self._announcements_total,
            announcements_failed=self._announcements_failed,
            last_generated_text=self._last_generated_text,
            db_status=db_status,
            settings_summary={
                "site_name": self.settings.site_name,
                "timezone": self.settings.timezone,
                "ollama_model": self.settings.ollama_model,
                "ollama_auto_fallback": self.settings.ollama_auto_fallback,
                "ollama_primary": f"{self.settings.ollama_primary_model}@{self.settings.ollama_primary_host}",
                "ollama_fallback": (
                    f"{self.settings.ollama_fallback_model}@{self.settings.ollama_fallback_host}"
                    if self.settings.ollama_fallback_url
                    else None
                ),
                "last_ollama_route": self._last_ollama_route,
                "ollama_tasting_menu_enabled": self.settings.ollama_tasting_menu_enabled,
                "ollama_tasting_menu": list(self.settings.ollama_tasting_menu),
                "ollama_keep_alive": self.settings.ollama_keep_alive,
                "announce_enabled": self.settings.announce_enabled,
                "announce_prep_lead_seconds": self.settings.announce_prep_lead_seconds,
                "nats_subject": self.settings.nats_speak_subject,
            },
        )

    def _handle_signal(self, signum, _frame) -> None:
        LOG.info("received signal %s, shutting down", signum)
        self._running = False

    def setup(self) -> None:
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)
        self.db.ensure_schema(self.schema_path)
        self._health.start()
        try:
            tz = ZoneInfo(self.settings.timezone)
            target = next_quarter_utc(datetime.now().astimezone())
            local_target = target.astimezone(tz)
            route = resolve_route(
                self.settings,
                local_target.hour,
                local_target.minute,
            )
            self._last_ollama_route = route.log_label()
            self.llm.warmup(route.model, base_url=route.base_url)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("ollama warmup failed (will retry on first announce): %s", exc)

    def _local_time_text(self, moment: datetime) -> str:
        tz = ZoneInfo(self.settings.timezone)
        local = moment.astimezone(tz)
        return local.strftime("%-I:%M %p").lstrip("0")

    def _local_time_speakable(self, moment: datetime) -> str:
        tz = ZoneInfo(self.settings.timezone)
        local = moment.astimezone(tz)
        return format_time_for_speech_from_dt(local)

    def prepare_announcement(self, target_at: datetime) -> PreparedAnnouncement:
        """Fetch solar data and generate LLM text ahead of the quarter-hour."""
        local_time_text = self._local_time_text(target_at)
        local_time_speakable = self._local_time_speakable(target_at)
        tz = ZoneInfo(self.settings.timezone)
        local_target = target_at.astimezone(tz)
        tone = pick_tone(local_target.hour, local_target.minute)

        snapshot = self.db.latest_solar_snapshot()
        if snapshot is None:
            raise RuntimeError("no solar readings in database")

        active_online, active_total = self.db.active_inverter_counts(
            self.settings.retired_inverter_serials
        )
        inv_online, inv_total, inv_note = reconcile_counts(
            ecu_online=snapshot.inverters_online,
            ecu_total=snapshot.inverters_total,
            active_online=active_online,
            active_total=active_total,
        )
        if inv_note:
            LOG.info(inv_note)
            snapshot = replace(
                snapshot,
                inverters_online=inv_online,
                inverters_total=inv_total,
            )

        state = self.db.get_state()
        last_power = state.get("last_power_w")
        current_power = snapshot.power_w
        power_delta = None
        if current_power is not None and last_power is not None:
            power_delta = current_power - last_power

        recent_texts = tuple(self.db.recent_announcement_texts(limit=3))
        mention_unchanged = should_mention_unchanged(
            power_delta, local_target.hour, local_target.minute
        )

        site_voice = pick_site_voice(local_target.hour, local_target.minute, tone)

        weather = None
        if self.settings.weather_announce_enabled:
            weather = self.db.latest_weather_snapshot(
                self.settings.weather_max_age_seconds
            )
            if weather:
                LOG.info(
                    "weather included wind_mps=%s temp_c=%s press=%s",
                    weather.wind_mps,
                    weather.temperature_c,
                    weather.pressure_hpa,
                )
            else:
                LOG.info("weather not included (missing or stale)")

        energy_yesterday = self.db.energy_yesterday_same_time(target_at)
        energy_delta_vs_yesterday = None
        if (
            energy_yesterday is not None
            and snapshot.energy_today_kwh is not None
        ):
            energy_delta_vs_yesterday = (
                snapshot.energy_today_kwh - energy_yesterday
            )
            LOG.info(
                "energy vs yesterday same time: today=%s yesterday=%s delta=%s",
                snapshot.energy_today_kwh,
                energy_yesterday,
                energy_delta_vs_yesterday,
            )
        else:
            LOG.info("energy vs yesterday same time: not available")

        context = AnnouncementContext(
            site_name=self.settings.site_name,
            site_name_speakable=format_site_name_for_speech(self.settings.site_name),
            site_voice=site_voice,
            local_time_text=local_time_text,
            local_time_speakable=local_time_speakable,
            local_hour=local_target.hour,
            tone=tone,
            snapshot=snapshot,
            power_delta_w=power_delta,
            previous_announcement_text=state.get("last_announcement_text"),
            recent_announcement_texts=recent_texts,
            mention_unchanged=mention_unchanged,
            weather=weather,
            energy_yesterday_same_time_kwh=energy_yesterday,
            energy_delta_vs_yesterday_kwh=energy_delta_vs_yesterday,
        )

        route = resolve_route(
            self.settings,
            local_target.hour,
            local_target.minute,
        )
        self._last_ollama_route = route.log_label()
        llm_model = route.db_label()
        if route.tasting_menu:
            pos, total = menu_position(
                self.settings.ollama_tasting_menu,
                local_target.hour,
                local_target.minute,
            )
            LOG.info("tasting menu pick %s/%s for %s: %s", pos, total, local_time_text, route.model)

        llm_error: str | None = None
        try:
            generated = self.llm.generate_announcement(
                context,
                model=route.model,
                base_url=route.base_url,
            )
            LOG.info(
                "prepared (%s, route=%s, place=%s) for %s: %s",
                tone,
                route.log_label(),
                site_voice.phrase or "omit",
                local_time_text,
                generated,
            )
        except Exception as llm_exc:  # noqa: BLE001
            llm_error = str(llm_exc)
            generated = template_announcement(context)
            self._metrics.record_llm_fallback()
            LOG.warning(
                "llm failed during prep route=%s (%s); using template for %s: %s",
                route.log_label(),
                llm_error,
                local_time_text,
                generated,
            )

        return PreparedAnnouncement(
            target_at=target_at,
            local_time_text=local_time_text,
            local_time_speakable=local_time_speakable,
            tone=tone,
            snapshot=snapshot,
            power_delta_w=power_delta,
            generated_text=generated,
            llm_model=llm_model,
            llm_error=llm_error,
        )

    def _prepare_spoken_text(self, generated: str, speakable_time: str) -> str:
        text = normalize_for_tts(generated)
        return enforce_speakable_time_opening(text, speakable_time)

    def deliver_announcement(self, prepared: PreparedAnnouncement) -> None:
        """Record the quarter-hour announcement (speech is queued at prep when enabled)."""
        self._announcements_total += 1
        self._metrics.record_success()
        announced_at = datetime.now().astimezone()

        speech_published = False
        spoken_text = self._prepare_spoken_text(
            prepared.generated_text,
            prepared.local_time_speakable,
        )
        self._last_generated_text = spoken_text
        if spoken_text != prepared.generated_text:
            LOG.info("spoken text: %r -> %r", prepared.generated_text[:80], spoken_text[:80])
        if prepared.speech_queued:
            speech_published = True
        elif self.settings.announce_enabled:
            LOG.warning("speech was not queued at prep; publishing immediately at deliver")
            self.speech.publish(spoken_text, speak_at=prepared.target_at)
            speech_published = True
        else:
            LOG.info("ANNOUNCE_ENABLED=false; skipping speech publish")

        self.db.save_success(
            announced_at=announced_at,
            local_time_text=prepared.local_time_text,
            power_w=prepared.snapshot.power_w,
            power_delta_w=prepared.power_delta_w,
            inverters_online=prepared.snapshot.inverters_online,
            inverters_total=prepared.snapshot.inverters_total,
            energy_today_kwh=prepared.snapshot.energy_today_kwh,
            tone=prepared.tone,
            generated_text=spoken_text,
            llm_model=(
                prepared.llm_model
                if not prepared.llm_error
                else f"{prepared.llm_model} (template)"
            ),
            speech_published=speech_published,
        )
        self._last_success_at = announced_at
        self._last_error = prepared.llm_error
        LOG.info(
            "delivered at %s power_w=%s delta=%s speech=%s",
            prepared.local_time_text,
            prepared.snapshot.power_w,
            prepared.power_delta_w,
            speech_published,
        )

    def announce_once(self) -> None:
        """Immediate prepare + deliver (for manual testing)."""
        now_utc = datetime.now().astimezone()
        try:
            prepared = self.prepare_announcement(now_utc)
            self.deliver_announcement(prepared)
        except Exception as exc:  # noqa: BLE001
            self._announcements_failed += 1
            self._metrics.record_deliver_failure()
            self._last_error = str(exc)
            LOG.exception("announcement failed: %s", exc)
            local_time_text = self._local_time_text(now_utc)
            try:
                self.db.save_failure(
                    announced_at=now_utc,
                    local_time_text=local_time_text,
                    error=str(exc),
                    llm_model=self.settings.ollama_model,
                )
            except Exception as db_exc:  # noqa: BLE001
                LOG.error("failed to log error to database: %s", db_exc)

    def run(self) -> None:
        self.setup()
        lead = self.settings.announce_prep_lead_seconds
        if self.settings.ollama_auto_fallback and self.settings.ollama_fallback_url:
            LOG.info(
                "quarterly announcer started site=%s primary=%s@%s fallback=%s@%s prep_lead=%ss",
                self.settings.site_name,
                self.settings.ollama_primary_model,
                self.settings.ollama_primary_host,
                self.settings.ollama_fallback_model,
                self.settings.ollama_fallback_host,
                lead,
            )
        elif self.settings.ollama_tasting_menu_enabled:
            LOG.info(
                "quarterly announcer started site=%s tasting_menu=%s keep_alive=%s prep_lead=%ss",
                self.settings.site_name,
                list(self.settings.ollama_tasting_menu),
                self.settings.ollama_keep_alive,
                lead,
            )
        else:
            LOG.info(
                "quarterly announcer started site=%s model=%s keep_alive=%s prep_lead=%ss",
                self.settings.site_name,
                self.settings.ollama_model,
                self.settings.ollama_keep_alive,
                lead,
            )
        while self._running:
            prep_at = sleep_until_next_prep(lead)
            if not self._running:
                break

            target_at = next_quarter_utc(prep_at)
            LOG.info(
                "prep window at %s for quarter %s (%s)",
                prep_at.isoformat(),
                target_at.isoformat(),
                self._local_time_text(target_at),
            )

            try:
                prepared = self.prepare_announcement(target_at)
                if self.settings.announce_enabled:
                    spoken_text = self._prepare_spoken_text(
                        prepared.generated_text,
                        prepared.local_time_speakable,
                    )
                    self.speech.publish(spoken_text, speak_at=target_at)
                    prepared.speech_queued = True
                    LOG.info(
                        "queued speech for %s (%d chars, speak_at=%s)",
                        self._local_time_text(target_at),
                        len(spoken_text),
                        target_at.isoformat(),
                    )
                else:
                    LOG.info("ANNOUNCE_ENABLED=false; skipping speech queue at prep")
            except Exception as exc:  # noqa: BLE001
                self._announcements_failed += 1
                self._metrics.record_prep_failure()
                self._last_error = str(exc)
                LOG.exception("prep failed for %s: %s", target_at.isoformat(), exc)
                try:
                    self.db.save_failure(
                        announced_at=datetime.now().astimezone(),
                        local_time_text=self._local_time_text(target_at),
                        error=str(exc),
                        llm_model=self.settings.ollama_model,
                    )
                except Exception as db_exc:  # noqa: BLE001
                    LOG.error("failed to log prep error: %s", db_exc)
                # Wait until after this quarter so we do not spin-retry every second
                sleep_until(target_at)
                continue

            if not self._running:
                break

            sleep_until(target_at)
            if not self._running:
                break

            LOG.info("quarter-hour deliver at %s", target_at.isoformat())
            try:
                self.deliver_announcement(prepared)
            except Exception as exc:  # noqa: BLE001
                self._announcements_failed += 1
                self._metrics.record_deliver_failure()
                self._last_error = str(exc)
                LOG.exception("deliver failed for %s: %s", target_at.isoformat(), exc)
                try:
                    self.db.save_failure(
                        announced_at=datetime.now().astimezone(),
                        local_time_text=prepared.local_time_text,
                        error=str(exc),
                        power_w=prepared.snapshot.power_w,
                        power_delta_w=prepared.power_delta_w,
                        tone=prepared.tone,
                        generated_text=prepared.generated_text,
                        llm_model=self.settings.ollama_model,
                    )
                except Exception as db_exc:  # noqa: BLE001
                    LOG.error("failed to log deliver error: %s", db_exc)

        self.db.close()
        LOG.info("quarterly announcer stopped")