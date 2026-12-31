from datetime import UTC, datetime, timedelta
from pathlib import Path

from dev_workbench.domain import SyncState, SyncStatus
from dev_workbench.domain.shared import ScopeName
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.sync_state import SqliteSyncStateRepository

WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)


def _repo(tmp_path: Path) -> SqliteSyncStateRepository:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    return SqliteSyncStateRepository(database)


def test_sync_state_is_separated_by_owner(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.save("a", ScopeName.AUTHORED, SyncState(resume_cursor="a1"))
    repo.save("b", ScopeName.AUTHORED, SyncState(resume_cursor="b1"))
    repo.record("a", SyncStatus(scope=ScopeName.AUTHORED, last_success_at=WHEN, fetched=1))
    repo.record("b", SyncStatus(scope=ScopeName.AUTHORED, last_success_at=WHEN, fetched=2))
    assert repo.load("a", ScopeName.AUTHORED).resume_cursor == "a1"
    assert repo.load("b", ScopeName.AUTHORED).resume_cursor == "b1"
    assert repo.load("c", ScopeName.AUTHORED) == SyncState()
    assert [status.fetched for status in repo.statuses("a")] == [1]
    assert [status.fetched for status in repo.statuses("b")] == [2]


def test_save_and_record_round_trip_optional_fields(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    state = SyncState(
        watermark=WHEN,
        resume_cursor="c1",
        run_id="run-1",
        run_started_at=WHEN,
        last_reconciled_at=WHEN,
    )
    status = SyncStatus(
        scope=ScopeName.DETAIL_REFRESH,
        last_success_at=WHEN,
        duration=timedelta(seconds=3),
        fetched=4,
        progress_total=10,
        cost=2,
        search_requests=1,
        error_code="rate_limited",
        retry_at=WHEN,
        running=True,
    )
    repo.save("a", ScopeName.DETAIL_REFRESH, state)
    repo.record("a", status)
    assert repo.load("a", ScopeName.DETAIL_REFRESH) == state
    assert repo.statuses("a") == (status,)
