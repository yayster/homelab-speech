"""Tests for quarter-hour model rotation."""

from __future__ import annotations

from announce_service.config import Settings
from announce_service.model_menu import DEFAULT_TASTING_MENU, menu_position, pick_tasting_model


def test_pick_rotates_every_quarter_hour() -> None:
    menu = ("alpha", "beta", "gamma", "delta")
    assert pick_tasting_model(menu, 10, 0) == "alpha"
    assert pick_tasting_model(menu, 10, 15) == "beta"
    assert pick_tasting_model(menu, 10, 30) == "gamma"
    assert pick_tasting_model(menu, 10, 45) == "delta"
    assert pick_tasting_model(menu, 11, 0) == "alpha"


def test_menu_position_is_one_based() -> None:
    # 4:30 → slot 18 → index 0 → position 1 of 3
    assert menu_position(("a", "b", "c"), 4, 30) == (1, 3)
    assert menu_position(("a", "b", "c"), 4, 45) == (2, 3)


def test_settings_resolve_uses_menu_when_enabled(monkeypatch) -> None:
    monkeypatch.setenv("OLLAMA_TASTING_MENU_ENABLED", "true")
    monkeypatch.setenv("OLLAMA_TASTING_MENU", "one,two")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    settings = Settings.from_env()
    assert settings.resolve_ollama_model(0, 15) == "two"


def test_default_menu_has_six_models() -> None:
    assert len(DEFAULT_TASTING_MENU) == 6