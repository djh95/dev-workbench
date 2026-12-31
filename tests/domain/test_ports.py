from datetime import UTC, datetime, timedelta, timezone

import pytest

from dev_workbench.domain import (
    AgentSessionRepository,
    Batch,
    Clock,
    FetchResult,
    ForgeGateway,
    ItemFilter,
    LocalAgent,
    SearchQuery,
    SyncState,
    SyncStateRepository,
    SyncStatus,
    WorkItemRepository,
)
from dev_workbench.domain.ports import Involvement
from dev_workbench.domain.shared import InvalidInputError, ItemState, ScopeName

WHEN = datetime(2026, 12, 31, 4, 0, tzinfo=UTC)
PLUS8 = timezone(timedelta(hours=8))
NAIVE = datetime(2026, 12, 31, 4, 0)  # noqa: DTZ001 — 用来断言拒绝无时区时间


def test_f4_ports_are_importable() -> None:
    assert Clock.__name__ == "Clock"
    assert ForgeGateway.__name__ == "ForgeGateway"
    assert WorkItemRepository.__name__ == "WorkItemRepository"
    assert SyncStateRepository.__name__ == "SyncStateRepository"
    assert AgentSessionRepository.__name__ == "AgentSessionRepository"
    assert LocalAgent.__name__ == "LocalAgent"
    assert Involvement.MENTIONED.value == "mentioned"


def test_batch_defaults() -> None:
    batch: Batch[object] = Batch(items=(), next_cursor=None)
    assert batch.total_count is None
    assert batch.cost == 0
    assert batch.search_requests == 0


def test_fetch_result_defaults() -> None:
    result = FetchResult(patches=())
    assert result.gone == ()
    assert result.inaccessible == ()
    assert result.cost == 0


def test_item_filter_defaults_to_open() -> None:
    assert ItemFilter().states == frozenset({ItemState.OPEN})


@pytest.mark.parametrize(
    ("factory", "field"),
    [
        (lambda value: SearchQuery(updated_since=value), "updated_since"),
        (lambda value: ItemFilter(closed_since=value), "closed_since"),
        (lambda value: ItemFilter(stale_before=value), "stale_before"),
        (lambda value: SyncState(watermark=value), "watermark"),
        (lambda value: SyncState(run_started_at=value), "run_started_at"),
        (lambda value: SyncState(last_reconciled_at=value), "last_reconciled_at"),
        (
            lambda value: SyncStatus(scope=ScopeName.AUTHORED, last_success_at=value),
            "last_success_at",
        ),
        (
            lambda value: SyncStatus(
                scope=ScopeName.AUTHORED, last_success_at=WHEN, retry_at=value
            ),
            "retry_at",
        ),
    ],
)
def test_port_times_normalize_to_utc(factory: object, field: str) -> None:
    local = datetime(2026, 12, 31, 12, 0, tzinfo=PLUS8)
    obj = factory(local)  # type: ignore[operator]
    assert getattr(obj, field) == WHEN


@pytest.mark.parametrize(
    "factory",
    [
        lambda: SearchQuery(updated_since=NAIVE),
        lambda: ItemFilter(closed_since=NAIVE),
        lambda: ItemFilter(stale_before=NAIVE),
        lambda: SyncState(watermark=NAIVE),
        lambda: SyncState(run_started_at=NAIVE),
        lambda: SyncState(last_reconciled_at=NAIVE),
        lambda: SyncStatus(scope=ScopeName.AUTHORED, last_success_at=NAIVE),
        lambda: SyncStatus(scope=ScopeName.AUTHORED, last_success_at=WHEN, retry_at=NAIVE),
    ],
)
def test_port_times_reject_naive(factory: object) -> None:
    with pytest.raises(InvalidInputError, match="timezone-aware UTC"):
        factory()  # type: ignore[operator]
