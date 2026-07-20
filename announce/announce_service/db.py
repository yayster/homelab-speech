from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .config import Settings
from .models import SolarSnapshot, WeatherSnapshot

LOG = logging.getLogger(__name__)


class Database:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._conn: psycopg.Connection | None = None
        self._weather_conn: psycopg.Connection | None = None

    def connect(self) -> None:
        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.settings.postgres_dsn, autocommit=False)
        LOG.info(
            "connected to postgres at %s:%s/%s",
            self.settings.postgres_host,
            self.settings.postgres_port,
            self.settings.postgres_db,
        )

    def connect_weather(self) -> None:
        if self._weather_conn is None or self._weather_conn.closed:
            self._weather_conn = psycopg.connect(
                self.settings.weather_postgres_dsn, autocommit=True
            )
        LOG.info(
            "connected to weather postgres at %s:%s/%s",
            self.settings.postgres_host,
            self.settings.postgres_port,
            self.settings.weather_postgres_db,
        )

    def close(self) -> None:
        if self._conn and not self._conn.closed:
            self._conn.close()
        self._conn = None
        if self._weather_conn and not self._weather_conn.closed:
            self._weather_conn.close()
        self._weather_conn = None

    def ensure_schema(self, schema_path: Path) -> None:
        self.connect()
        sql = schema_path.read_text(encoding="utf-8")
        with self._conn.cursor() as cur:
            cur.execute(sql)
        self._conn.commit()
        LOG.info("schema ensured from %s", schema_path)

    def latest_solar_snapshot(self) -> SolarSnapshot | None:
        self.connect()
        assert self._conn is not None
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT recorded_at, power_w, energy_today_kwh,
                       inverters_online, inverters_total
                FROM solar_system_readings
                ORDER BY recorded_at DESC
                LIMIT 1
                """
            )
            row = cur.fetchone()
        if not row:
            return None
        return SolarSnapshot(
            recorded_at=row["recorded_at"],
            power_w=row["power_w"],
            energy_today_kwh=row["energy_today_kwh"],
            inverters_online=row["inverters_online"],
            inverters_total=row["inverters_total"],
        )

    def active_inverter_counts(self, retired_serials: frozenset[str]) -> tuple[int | None, int | None]:
        """
        Count physical inverters that actually report telemetry.

        Retired/swapped units may linger in the ECU inverter list with empty
        placeholders (no ecu_reported_at) — those are excluded here.
        """
        self.connect()
        assert self._conn is not None
        with self._conn.cursor() as cur:
            cur.execute(
                """
                WITH latest AS (
                    SELECT max(recorded_at) AS ts FROM solar_inverter_readings
                ),
                per_serial AS (
                    SELECT DISTINCT ON (inverter_serial)
                        inverter_serial,
                        online,
                        ecu_reported_at
                    FROM solar_inverter_readings
                    WHERE recorded_at = (SELECT ts FROM latest)
                      AND inverter_serial IS NOT NULL
                    ORDER BY inverter_serial, recorded_at DESC
                )
                SELECT
                    count(*) FILTER (
                        WHERE ecu_reported_at IS NOT NULL
                          AND inverter_serial NOT IN (SELECT unnest(%s::text[]))
                    ) AS active_total,
                    count(*) FILTER (
                        WHERE ecu_reported_at IS NOT NULL
                          AND inverter_serial NOT IN (SELECT unnest(%s::text[]))
                          AND online IS TRUE
                    ) AS active_online
                FROM per_serial
                """,
                (list(retired_serials), list(retired_serials)),
            )
            row = cur.fetchone()
        if not row:
            return None, None
        total, online = row[0], row[1]
        if not total:
            return None, None
        return int(online), int(total)

    def energy_yesterday_same_time(
        self,
        target_at: datetime,
        *,
        window_minutes: int = 15,
    ) -> Decimal | None:
        """energy_today_kwh from the reading closest to (target_at - 1 day).

        Compares cumulative generation so far today with yesterday's cumulative
        total at approximately the same wall-clock moment.
        """
        self.connect()
        assert self._conn is not None
        if target_at.tzinfo is None:
            target_at = target_at.replace(tzinfo=timezone.utc)
        anchor = target_at - timedelta(days=1)
        window = timedelta(minutes=window_minutes)
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT energy_today_kwh, recorded_at
                FROM solar_system_readings
                WHERE energy_today_kwh IS NOT NULL
                  AND recorded_at BETWEEN %(lo)s AND %(hi)s
                ORDER BY abs(extract(epoch FROM (recorded_at - %(anchor)s)))
                LIMIT 1
                """,
                {
                    "lo": anchor - window,
                    "hi": anchor + window,
                    "anchor": anchor,
                },
            )
            row = cur.fetchone()
        if not row or row["energy_today_kwh"] is None:
            return None
        val = row["energy_today_kwh"]
        LOG.info(
            "yesterday same-time energy_today_kwh=%s at %s (anchor %s)",
            val,
            row["recorded_at"],
            anchor.isoformat(),
        )
        return Decimal(str(val))

    def latest_weather_snapshot(self, max_age_seconds: int) -> WeatherSnapshot | None:
        """Latest roof weather reading if fresh enough; None if disabled/missing/stale."""
        try:
            self.connect_weather()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("weather db connect failed: %s", exc)
            return None
        assert self._weather_conn is not None
        with self._weather_conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT recorded_at, wind_mps, temperature_c, pressure_hpa
                FROM weather_readings
                ORDER BY recorded_at DESC
                LIMIT 1
                """
            )
            row = cur.fetchone()
        if not row:
            return None
        recorded = row["recorded_at"]
        # age check in Python for tz-aware values
        from datetime import timezone

        now = datetime.now(timezone.utc)
        rec = recorded if recorded.tzinfo else recorded.replace(tzinfo=timezone.utc)
        age = (now - rec.astimezone(timezone.utc)).total_seconds()
        if age > max_age_seconds:
            LOG.info("weather reading stale age=%.0fs (max=%ss)", age, max_age_seconds)
            return None
        return WeatherSnapshot(
            recorded_at=recorded,
            wind_mps=float(row["wind_mps"]) if row["wind_mps"] is not None else None,
            temperature_c=float(row["temperature_c"]) if row["temperature_c"] is not None else None,
            pressure_hpa=float(row["pressure_hpa"]) if row["pressure_hpa"] is not None else None,
        )

    def recent_announcement_texts(self, limit: int = 3) -> list[str]:
        self.connect()
        assert self._conn is not None
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT generated_text
                FROM announce_log
                WHERE generated_text IS NOT NULL AND generated_text <> ''
                ORDER BY announced_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
        return [row[0] for row in rows]

    def get_state(self) -> dict:
        self.connect()
        assert self._conn is not None
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT last_announced_at, last_power_w, last_announcement_text
                FROM announce_state
                WHERE id = 1
                """
            )
            row = cur.fetchone()
        return row or {}

    def save_success(
        self,
        *,
        announced_at: datetime,
        local_time_text: str,
        power_w: int | None,
        power_delta_w: int | None,
        inverters_online: int | None,
        inverters_total: int | None,
        energy_today_kwh: Decimal | None,
        tone: str,
        generated_text: str,
        llm_model: str,
        speech_published: bool,
    ) -> None:
        self.connect()
        assert self._conn is not None
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE announce_state
                SET last_announced_at = %(announced_at)s,
                    last_power_w = %(power_w)s,
                    last_announcement_text = %(generated_text)s
                WHERE id = 1
                """,
                {
                    "announced_at": announced_at,
                    "power_w": power_w,
                    "generated_text": generated_text,
                },
            )
            cur.execute(
                """
                INSERT INTO announce_log (
                    announced_at, local_time_text, power_w, power_delta_w,
                    inverters_online, inverters_total, energy_today_kwh,
                    tone, generated_text, llm_model, speech_published, error
                ) VALUES (
                    %(announced_at)s, %(local_time_text)s, %(power_w)s, %(power_delta_w)s,
                    %(inverters_online)s, %(inverters_total)s, %(energy_today_kwh)s,
                    %(tone)s, %(generated_text)s, %(llm_model)s, %(speech_published)s, NULL
                )
                """,
                {
                    "announced_at": announced_at,
                    "local_time_text": local_time_text,
                    "power_w": power_w,
                    "power_delta_w": power_delta_w,
                    "inverters_online": inverters_online,
                    "inverters_total": inverters_total,
                    "energy_today_kwh": energy_today_kwh,
                    "tone": tone,
                    "generated_text": generated_text,
                    "llm_model": llm_model,
                    "speech_published": speech_published,
                },
            )
        self._conn.commit()

    def save_failure(
        self,
        *,
        announced_at: datetime,
        local_time_text: str,
        error: str,
        power_w: int | None = None,
        power_delta_w: int | None = None,
        tone: str | None = None,
        generated_text: str | None = None,
        llm_model: str | None = None,
    ) -> None:
        self.connect()
        assert self._conn is not None
        with self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO announce_log (
                    announced_at, local_time_text, power_w, power_delta_w,
                    tone, generated_text, llm_model, speech_published, error
                ) VALUES (
                    %(announced_at)s, %(local_time_text)s, %(power_w)s, %(power_delta_w)s,
                    %(tone)s, %(generated_text)s, %(llm_model)s, false, %(error)s
                )
                """,
                {
                    "announced_at": announced_at,
                    "local_time_text": local_time_text,
                    "power_w": power_w,
                    "power_delta_w": power_delta_w,
                    "tone": tone,
                    "generated_text": generated_text or "(failed)",
                    "llm_model": llm_model,
                    "error": error,
                },
            )
        self._conn.commit()

    def health_check(self) -> dict:
        self.connect()
        assert self._conn is not None
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    (SELECT last_announced_at FROM announce_state WHERE id = 1) AS last_announced_at,
                    (SELECT COUNT(*) FROM announce_log) AS log_rows
                """
            )
            row = cur.fetchone()
        return {"database": "ok", **row}