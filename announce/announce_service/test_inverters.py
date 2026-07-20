from announce_service.inverters import reconcile_counts


def test_reconcile_uses_active_when_ecu_stale() -> None:
    online, total, note = reconcile_counts(
        ecu_online=4,
        ecu_total=5,
        active_online=4,
        active_total=4,
    )
    assert (online, total) == (4, 4)
    assert note is not None


def test_reconcile_keeps_ecu_when_active_missing() -> None:
    online, total, note = reconcile_counts(
        ecu_online=3,
        ecu_total=5,
        active_online=None,
        active_total=None,
    )
    assert (online, total) == (3, 5)
    assert note is None