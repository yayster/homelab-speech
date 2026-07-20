"""Tests for primary/fallback Ollama routing."""

from __future__ import annotations

from announce_service.config import Settings
from announce_service.ollama_route import ProbeResult, resolve_route


def _settings(monkeypatch, **overrides) -> Settings:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("OLLAMA_AUTO_FALLBACK", "true")
    monkeypatch.setenv("OLLAMA_PRIMARY_URL", "http://llm-primary:11434")
    monkeypatch.setenv("OLLAMA_PRIMARY_MODEL", "mistral-small:24b")
    monkeypatch.setenv("OLLAMA_FALLBACK_URL", "http://llm-fallback:11434")
    monkeypatch.setenv("OLLAMA_FALLBACK_MODEL", "qwen3.5:9b")
    monkeypatch.setenv("OLLAMA_TASTING_MENU_ENABLED", "false")
    for key, value in overrides.items():
        monkeypatch.setenv(key, value)
    return Settings.from_env()


def test_resolve_primary_when_probe_ok(monkeypatch) -> None:
    settings = _settings(monkeypatch)

    def ok_probe(*_args, **_kwargs):
        return ProbeResult(True, "load=1200ms", load_ms=1200)

    monkeypatch.setattr("announce_service.ollama_route.probe_backend", ok_probe)
    route = resolve_route(settings, 18, 15)
    assert route.host == "llm-primary"
    assert route.model == "mistral-small:24b"
    assert not route.via_fallback


def test_resolve_fallback_when_probe_fails(monkeypatch) -> None:
    settings = _settings(monkeypatch)

    def bad_probe(*_args, **_kwargs):
        return ProbeResult(False, "timeout")

    monkeypatch.setattr("announce_service.ollama_route.probe_backend", bad_probe)
    route = resolve_route(settings, 18, 15)
    assert route.via_fallback
    assert route.model == "qwen3.5:9b"
    assert "llm-fallback" in route.base_url


def test_force_fallback_skips_probe(monkeypatch) -> None:
    settings = _settings(monkeypatch, OLLAMA_FORCE_FALLBACK="true")

    def explode(*_args, **_kwargs):
        raise AssertionError("probe should not run")

    monkeypatch.setattr("announce_service.ollama_route.probe_backend", explode)
    route = resolve_route(settings, 18, 15)
    assert route.via_fallback