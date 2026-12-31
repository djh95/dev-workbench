import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dev_workbench.domain.memory import FrozenClock
from dev_workbench.domain.ports import SyncStatus
from dev_workbench.domain.shared.enums import ItemKind, ScopeName
from dev_workbench.domain.shared.values import ItemRef, RepoRef
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.usage_log import SqliteUsageLog

WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
NEXT_DAY = datetime(2027, 1, 1, 1, 0, tzinfo=UTC)
REPO = RepoRef("github", "octo", "demo")
FIRST = ItemRef(REPO, ItemKind.PULL_REQUEST, 1)
SECOND = ItemRef(REPO, ItemKind.PULL_REQUEST, 2)


def _log(tmp_path: Path) -> tuple[Database, SqliteUsageLog]:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    return database, SqliteUsageLog(database, FrozenClock(WHEN))


def test_sqlite_usage_log_exports_local_metrics(tmp_path: Path) -> None:
    _, log = _log(tmp_path)
    log.record_visit(WHEN)
    log.record_visit(LATER)
    log.record_visit(NEXT_DAY)
    log.record_sync(SyncStatus(scope=ScopeName.AUTHORED, last_success_at=WHEN, fetched=2))
    log.record_lag(ScopeName.AUTHORED, timedelta(seconds=12))
    log.record_shown(FIRST, "inbox:watch", WHEN)
    log.record_shown(SECOND, "inbox:watch", WHEN)
    log.record_shown(FIRST, "inbox:watch", LATER)
    log.record_irrelevant(FIRST, "inbox:watch", ("mention",), WHEN)
    unseen = ItemRef(REPO, ItemKind.PULL_REQUEST, 3)
    log.record_irrelevant(unseen, "inbox:watch", ("mention",), WHEN)
    log.record_acted(FIRST, "my_prs", timedelta(seconds=30), WHEN)
    payload = json.loads(log.export())
    assert payload["visit_days"] == 2
    assert payload["lags"] == [{"scope": "authored", "seconds": 12.0}]
    assert payload["noise"]["inbox:watch"] == {"irrelevant": 1, "shown": 2, "ratio": 0.5}
    assert payload["acted_wait_seconds"] == [30.0]


def test_sqlite_usage_log_survives_reopen(tmp_path: Path) -> None:
    database, log = _log(tmp_path)
    log.record_visit(WHEN)
    exported = log.export()
    database.close()
    reopened = SqliteUsageLog(Database(tmp_path / "workbench.sqlite"), FrozenClock(WHEN))
    assert json.loads(reopened.export())["visit_days"] == 1
    assert reopened.export() == exported
