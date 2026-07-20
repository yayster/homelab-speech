from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str | None = None, required: bool = False) -> str:
    value = os.getenv(name, default)
    if required and not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value or ""


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw is not None else default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw is not None else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_csv(name: str, default: str = "") -> frozenset[str]:
    raw = os.getenv(name, default)
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def _env_csv_list(name: str, default: str = "") -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    site_name: str
    retired_inverter_serials: frozenset[str]
    timezone: str
    announce_enabled: bool
    announce_prep_lead_seconds: int
    ollama_base_url: str
    ollama_model: str
    ollama_primary_url: str
    ollama_primary_model: str
    ollama_primary_host: str
    ollama_fallback_url: str
    ollama_fallback_model: str
    ollama_fallback_host: str
    ollama_auto_fallback: bool
    ollama_force_fallback: bool
    ollama_probe_timeout_seconds: float
    ollama_probe_max_load_ms: int
    ollama_tasting_menu_enabled: bool
    ollama_tasting_menu: tuple[str, ...]
    ollama_keep_alive: str
    ollama_think: bool
    ollama_num_predict: int
    ollama_num_predict_max: int
    ollama_max_attempts: int
    ollama_timeout_seconds: float
    ollama_temperature: float
    nats_url: str
    nats_speak_subject: str
    health_listen_host: str
    health_listen_port: int
    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str
    weather_announce_enabled: bool
    weather_postgres_db: str
    weather_max_age_seconds: int

    @classmethod
    def from_env(cls) -> Settings:
        legacy_base = _env("OLLAMA_BASE_URL", "http://llm-fallback:11434").rstrip("/")
        legacy_model = _env("OLLAMA_MODEL", "qwen3.5:9b")
        primary_url = _env("OLLAMA_PRIMARY_URL", legacy_base).rstrip("/")
        primary_model = _env("OLLAMA_PRIMARY_MODEL", legacy_model)
        fallback_url = _env("OLLAMA_FALLBACK_URL", "").rstrip("/")
        fallback_model = _env("OLLAMA_FALLBACK_MODEL", "qwen3.5:9b")

        def host_label(url: str, override: str, default: str) -> str:
            if override:
                return override
            return url.split("://", 1)[-1].split(":", 1)[0].split("/", 1)[0] or default

        return cls(
            site_name=_env("SITE_NAME", "River House"),
            retired_inverter_serials=_env_csv(
                "RETIRED_INVERTER_SERIALS",
                "",
            ),
            timezone=_env("TIMEZONE", "America/Los_Angeles"),
            announce_enabled=_env_bool("ANNOUNCE_ENABLED", True),
            announce_prep_lead_seconds=_env_int("ANNOUNCE_PREP_LEAD_SECONDS", 60),
            ollama_base_url=primary_url,
            ollama_model=primary_model,
            ollama_primary_url=primary_url,
            ollama_primary_model=primary_model,
            ollama_primary_host=host_label(
                primary_url, _env("OLLAMA_PRIMARY_HOST", ""), "llm-primary"
            ),
            ollama_fallback_url=fallback_url,
            ollama_fallback_model=fallback_model,
            ollama_fallback_host=host_label(
                fallback_url, _env("OLLAMA_FALLBACK_HOST", ""), "llm-fallback"
            ),
            ollama_auto_fallback=_env_bool("OLLAMA_AUTO_FALLBACK", False),
            ollama_force_fallback=_env_bool("OLLAMA_FORCE_FALLBACK", False),
            ollama_probe_timeout_seconds=_env_float("OLLAMA_PROBE_TIMEOUT_SECONDS", 25.0),
            ollama_probe_max_load_ms=_env_int("OLLAMA_PROBE_MAX_LOAD_MS", 60_000),
            ollama_tasting_menu_enabled=_env_bool("OLLAMA_TASTING_MENU_ENABLED", False),
            ollama_tasting_menu=_env_csv_list(
                "OLLAMA_TASTING_MENU",
                "gemma4:12b,qwen3.6:35b,mistral-small:24b,gemma4:31b,lfm2.5:latest,laguna-unlocked:latest",
            ),
            ollama_keep_alive=_env("OLLAMA_KEEP_ALIVE", "20m"),
            ollama_think=_env_bool("OLLAMA_THINK", False),
            ollama_num_predict=_env_int("OLLAMA_NUM_PREDICT", 512),
            ollama_num_predict_max=_env_int("OLLAMA_NUM_PREDICT_MAX", 2048),
            ollama_max_attempts=_env_int("OLLAMA_MAX_ATTEMPTS", 3),
            ollama_timeout_seconds=_env_float("OLLAMA_TIMEOUT_SECONDS", 180.0),
            ollama_temperature=_env_float("OLLAMA_TEMPERATURE", 0.9),
            nats_url=_env("NATS_URL", "nats://127.0.0.1:4222"),
            nats_speak_subject=_env("NATS_SPEAK_SUBJECT", "speak.command"),
            health_listen_host=_env("HEALTH_LISTEN_HOST", "0.0.0.0"),
            health_listen_port=_env_int("HEALTH_LISTEN_PORT", 8081),
            postgres_host=_env("POSTGRES_HOST", "metrics-db", required=True),
            postgres_port=_env_int("POSTGRES_PORT", 5432),
            postgres_db=_env("POSTGRES_DB", "solar", required=True),
            postgres_user=_env("POSTGRES_USER", "announce", required=True),
            postgres_password=_env("POSTGRES_PASSWORD", required=True),
            weather_announce_enabled=_env_bool("WEATHER_ANNOUNCE_ENABLED", True),
            weather_postgres_db=_env("WEATHER_POSTGRES_DB", "weather"),
            weather_max_age_seconds=_env_int("WEATHER_MAX_AGE_SECONDS", 300),
        )

    def resolve_ollama_model(self, local_hour: int, local_minute: int) -> str:
        if self.ollama_tasting_menu_enabled and self.ollama_tasting_menu:
            from .model_menu import pick_tasting_model

            return pick_tasting_model(self.ollama_tasting_menu, local_hour, local_minute)
        return self.ollama_model

    @property
    def postgres_dsn(self) -> str:
        return (
            f"host={self.postgres_host} port={self.postgres_port} "
            f"dbname={self.postgres_db} user={self.postgres_user} "
            f"password={self.postgres_password}"
        )

    @property
    def weather_postgres_dsn(self) -> str:
        return (
            f"host={self.postgres_host} port={self.postgres_port} "
            f"dbname={self.weather_postgres_db} user={self.postgres_user} "
            f"password={self.postgres_password}"
        )