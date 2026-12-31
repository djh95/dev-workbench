from datetime import timedelta

from dev_workbench.infra.clock import UtcClock


def test_utc_clock_returns_aware_utc() -> None:
    now = UtcClock().now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)
