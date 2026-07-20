"""Prefer llm-primary when Ollama is responsive; fall back to llm-fallback when GPUs are busy."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import Settings
from .model_menu import pick_tasting_model

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class OllamaRoute:
    base_url: str
    model: str
    host: str
    tasting_menu: bool
    via_fallback: bool = False

    def log_label(self) -> str:
        suffix = " (fallback)" if self.via_fallback else ""
        return f"{self.model}@{self.host}{suffix}"

    def db_label(self) -> str:
        return self.log_label()


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    detail: str
    load_ms: int | None = None


def _host_from_url(url: str) -> str:
    without_scheme = url.split("://", 1)[-1]
    return without_scheme.split(":", 1)[0].split("/", 1)[0]


def probe_backend(
    base_url: str,
    model: str,
    *,
    timeout_seconds: float,
    max_load_ms: int | None,
) -> ProbeResult:
    """Quick chat probe — verifies the host can load and run the model."""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "OK"}],
        "stream": False,
        "think": False,
        "keep_alive": "0",
        "options": {"num_predict": 1},
    }
    url = f"{base_url.rstrip('/')}/api/chat"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        return ProbeResult(False, str(exc))

    load_ms = (data.get("load_duration") or 0) // 1_000_000
    done = data.get("done_reason")
    if done and done not in {"stop", "length"}:
        return ProbeResult(False, f"done_reason={done}", load_ms=load_ms)
    if max_load_ms is not None and load_ms > max_load_ms:
        return ProbeResult(False, f"load {load_ms}ms exceeds {max_load_ms}ms", load_ms=load_ms)
    return ProbeResult(True, f"load={load_ms}ms", load_ms=load_ms)


def _primary_route(settings: Settings, local_hour: int, local_minute: int) -> OllamaRoute:
    model = settings.ollama_primary_model
    if settings.ollama_tasting_menu_enabled and settings.ollama_tasting_menu:
        model = pick_tasting_model(settings.ollama_tasting_menu, local_hour, local_minute)
    return OllamaRoute(
        base_url=settings.ollama_primary_url,
        model=model,
        host=settings.ollama_primary_host,
        tasting_menu=settings.ollama_tasting_menu_enabled,
    )


def _fallback_route(settings: Settings) -> OllamaRoute:
    return OllamaRoute(
        base_url=settings.ollama_fallback_url,
        model=settings.ollama_fallback_model,
        host=settings.ollama_fallback_host,
        tasting_menu=False,
        via_fallback=True,
    )


def resolve_route(settings: Settings, local_hour: int, local_minute: int) -> OllamaRoute:
    """Pick Ollama host/model for this prep cycle."""
    if not settings.ollama_auto_fallback or not settings.ollama_fallback_url:
        return OllamaRoute(
            base_url=settings.ollama_base_url,
            model=settings.resolve_ollama_model(local_hour, local_minute),
            host=_host_from_url(settings.ollama_base_url),
            tasting_menu=settings.ollama_tasting_menu_enabled,
        )

    if settings.ollama_force_fallback:
        route = _fallback_route(settings)
        LOG.info("ollama forced fallback -> %s", route.log_label())
        return route

    primary = _primary_route(settings, local_hour, local_minute)
    probe = probe_backend(
        primary.base_url,
        primary.model,
        timeout_seconds=settings.ollama_probe_timeout_seconds,
        max_load_ms=settings.ollama_probe_max_load_ms,
    )
    if probe.ok:
        LOG.info("ollama primary ok (%s) -> %s", probe.detail, primary.log_label())
        return primary

    fallback = _fallback_route(settings)
    LOG.warning(
        "ollama primary unavailable (%s); using fallback %s",
        probe.detail,
        fallback.log_label(),
    )
    return fallback