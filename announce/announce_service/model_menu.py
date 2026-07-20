"""Rotate Ollama models by quarter-hour — the tasting menu."""

from __future__ import annotations

# Curated primary-host lineup for text-only solar announcements (no vision/toy models).
DEFAULT_TASTING_MENU: tuple[str, ...] = (
    "gemma4:12b",
    "qwen3.6:35b",
    "mistral-small:24b",
    "gemma4:31b",
    "lfm2.5:latest",
    "laguna-unlocked:latest",
)


def quarter_slot_index(local_hour: int, local_minute: int) -> int:
    return local_hour * 4 + local_minute // 15


def pick_tasting_model(menu: tuple[str, ...], local_hour: int, local_minute: int) -> str:
    """Pick one model from the menu for this quarter-hour."""
    if not menu:
        raise ValueError("tasting menu is empty")
    slot = quarter_slot_index(local_hour, local_minute)
    return menu[slot % len(menu)]


def menu_position(menu: tuple[str, ...], local_hour: int, local_minute: int) -> tuple[int, int]:
    """Return (1-based index, total) for logging."""
    slot = quarter_slot_index(local_hour, local_minute)
    return (slot % len(menu) + 1, len(menu))