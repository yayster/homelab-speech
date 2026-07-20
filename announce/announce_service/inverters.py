"""Installed inverter counting — exclude retired ECU slots with no telemetry."""

from __future__ import annotations


def parse_retired_serials(raw: str) -> frozenset[str]:
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def reconcile_counts(
    *,
    ecu_online: int | None,
    ecu_total: int | None,
    active_online: int | None,
    active_total: int | None,
) -> tuple[int | None, int | None, str | None]:
    """
    Prefer per-inverter telemetry over ECU aggregate fields.

    Returns (online, total, note) where note explains a correction for logs.
    """
    if active_total is None or active_total <= 0:
        return ecu_online, ecu_total, None

    if ecu_total == active_total and ecu_online == active_online:
        return active_online, active_total, None

    note = (
        f"inverter count corrected from ECU {ecu_online}/{ecu_total} "
        f"to installed {active_online}/{active_total}"
    )
    return active_online, active_total, note