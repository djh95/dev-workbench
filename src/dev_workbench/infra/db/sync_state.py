"""SyncStateRepository 的 SQLite 实现。"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import datetime, timedelta

from dev_workbench.domain.ports import SyncState, SyncStatus
from dev_workbench.domain.shared.enums import ScopeName
from dev_workbench.infra.db.connection import Database


class SqliteSyncStateRepository:
    """按 owner_id 分开保存同步水位和状态。"""

    def __init__(self, database: Database) -> None:
        self._database = database

    def load(self, owner_id: str, scope: ScopeName) -> SyncState:
        row = (
            self._database.connect()
            .execute(
                """
            SELECT watermark, resume_cursor, run_id, run_started_at, last_reconciled_at
            FROM sync_states
            WHERE owner_id = ? AND scope = ?
            """,
                (owner_id, scope.value),
            )
            .fetchone()
        )
        if row is None:
            return SyncState()
        return SyncState(
            watermark=_parse_time(row["watermark"]),
            resume_cursor=_parse_text(row["resume_cursor"]),
            run_id=_parse_text(row["run_id"]),
            run_started_at=_parse_time(row["run_started_at"]),
            last_reconciled_at=_parse_time(row["last_reconciled_at"]),
        )

    def save(self, owner_id: str, scope: ScopeName, state: SyncState) -> None:
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO sync_states (
                    owner_id, scope, watermark, resume_cursor, run_id,
                    run_started_at, last_reconciled_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, scope) DO UPDATE SET
                    watermark = excluded.watermark,
                    resume_cursor = excluded.resume_cursor,
                    run_id = excluded.run_id,
                    run_started_at = excluded.run_started_at,
                    last_reconciled_at = excluded.last_reconciled_at
                """,
                (
                    owner_id,
                    scope.value,
                    _dump_time(state.watermark),
                    state.resume_cursor,
                    state.run_id,
                    _dump_time(state.run_started_at),
                    _dump_time(state.last_reconciled_at),
                ),
            )

    def record(self, owner_id: str, status: SyncStatus) -> None:
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO sync_statuses (
                    owner_id, scope, last_success_at, duration_us, fetched,
                    progress_total, cost, search_requests, error_code, retry_at, running
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, scope) DO UPDATE SET
                    last_success_at = excluded.last_success_at,
                    duration_us = excluded.duration_us,
                    fetched = excluded.fetched,
                    progress_total = excluded.progress_total,
                    cost = excluded.cost,
                    search_requests = excluded.search_requests,
                    error_code = excluded.error_code,
                    retry_at = excluded.retry_at,
                    running = excluded.running
                """,
                (
                    owner_id,
                    status.scope.value,
                    _dump_time(status.last_success_at),
                    None if status.duration is None else _duration_us(status.duration),
                    status.fetched,
                    status.progress_total,
                    status.cost,
                    status.search_requests,
                    status.error_code,
                    _dump_time(status.retry_at),
                    1 if status.running else 0,
                ),
            )

    def statuses(self, owner_id: str) -> Sequence[SyncStatus]:
        rows = self._database.connect().execute(
            """
            SELECT scope, last_success_at, duration_us, fetched, progress_total,
                   cost, search_requests, error_code, retry_at, running
            FROM sync_statuses
            WHERE owner_id = ?
            """,
            (owner_id,),
        )
        return tuple(_row_status(row) for row in rows)


def _row_status(row: sqlite3.Row) -> SyncStatus:
    duration = row["duration_us"]
    return SyncStatus(
        scope=ScopeName(str(row["scope"])),
        last_success_at=_parse_time(row["last_success_at"]),
        duration=None if duration is None else timedelta(microseconds=int(duration)),
        fetched=int(row["fetched"]),
        progress_total=None if row["progress_total"] is None else int(row["progress_total"]),
        cost=int(row["cost"]),
        search_requests=int(row["search_requests"]),
        error_code=_parse_text(row["error_code"]),
        retry_at=_parse_time(row["retry_at"]),
        running=bool(int(row["running"])),
    )


def _dump_time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _parse_time(value: object) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(str(value))


def _parse_text(value: object) -> str | None:
    return None if value is None else str(value)


def _duration_us(value: timedelta) -> int:
    return value // timedelta(microseconds=1)
