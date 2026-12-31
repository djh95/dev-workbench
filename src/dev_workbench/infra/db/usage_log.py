"""UsageLog 的 SQLite 实现。数据只留本机。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from dev_workbench.domain.ports import Clock, SyncStatus
from dev_workbench.domain.shared.enums import ScopeName
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import ItemRef, require_utc
from dev_workbench.domain.usage_log import format_export, item_key, require_surface
from dev_workbench.infra.db.connection import Database


class SqliteUsageLog:
    """把访问、同步、展示、无关和处理等待写入本机库。"""

    def __init__(self, database: Database, clock: Clock) -> None:
        self._database = database
        self._clock = clock

    def record_visit(self, at: datetime) -> None:
        day = require_utc(at, "usage.visit.at").date().isoformat()
        with self._database.immediate() as connection:
            connection.execute("INSERT OR IGNORE INTO usage_visits (day) VALUES (?)", (day,))

    def record_sync(self, status: SyncStatus) -> None:
        recorded = require_utc(self._clock.now(), "usage.sync.recorded_at").isoformat()
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO usage_syncs (
                    scope, last_success_at, duration_us, fetched, progress_total,
                    cost, search_requests, error_code, retry_at, running, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    status.scope.value,
                    _dump_time(status.last_success_at),
                    None if status.duration is None else _micros(status.duration),
                    status.fetched,
                    status.progress_total,
                    status.cost,
                    status.search_requests,
                    status.error_code,
                    _dump_time(status.retry_at),
                    1 if status.running else 0,
                    recorded,
                ),
            )

    def record_lag(self, scope: ScopeName, lag: timedelta) -> None:
        if lag < timedelta(0):
            raise InvalidInputError("usage.lag must be >= 0")
        with self._database.immediate() as connection:
            connection.execute(
                "INSERT INTO usage_lags (scope, lag_us) VALUES (?, ?)",
                (scope.value, _micros(lag)),
            )

    def record_shown(self, ref: ItemRef, surface: str, at: datetime) -> None:
        stamp = require_utc(at, "usage.shown.at").isoformat()
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO usage_shown (surface, item_key, shown_at) VALUES (?, ?, ?)
                ON CONFLICT(surface, item_key) DO UPDATE SET shown_at = excluded.shown_at
                """,
                (require_surface(surface), item_key(ref), stamp),
            )

    def record_irrelevant(
        self,
        ref: ItemRef,
        surface: str,
        signal_codes: Sequence[str],
        at: datetime,
    ) -> None:
        stamp = require_utc(at, "usage.irrelevant.at").isoformat()
        codes = json.dumps(list(signal_codes), ensure_ascii=False)
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO usage_irrelevant (surface, item_key, signal_codes, marked_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(surface, item_key) DO UPDATE SET
                    signal_codes = excluded.signal_codes,
                    marked_at = excluded.marked_at
                """,
                (require_surface(surface), item_key(ref), codes, stamp),
            )

    def record_acted(self, ref: ItemRef, surface: str, wait: timedelta, at: datetime) -> None:
        if wait < timedelta(0):
            raise InvalidInputError("usage.acted.wait must be >= 0")
        stamp = require_utc(at, "usage.acted.at").isoformat()
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO usage_acted (item_key, surface, wait_us, acted_at)
                VALUES (?, ?, ?, ?)
                """,
                (item_key(ref), require_surface(surface), _micros(wait), stamp),
            )

    def export(self) -> str:
        connection = self._database.connect()
        days = tuple(
            str(row["day"])
            for row in connection.execute("SELECT day FROM usage_visits ORDER BY day")
        )
        lags = tuple(
            (str(row["scope"]), int(row["lag_us"]) / 1_000_000)
            for row in connection.execute("SELECT scope, lag_us FROM usage_lags ORDER BY id")
        )
        shown = _group(connection.execute("SELECT surface, item_key FROM usage_shown"))
        irrelevant = _group(connection.execute("SELECT surface, item_key FROM usage_irrelevant"))
        waits = tuple(
            int(row["wait_us"]) / 1_000_000
            for row in connection.execute("SELECT wait_us FROM usage_acted ORDER BY id")
        )
        return format_export(days, lags, shown, irrelevant, waits)


def _group(rows: Iterable[sqlite3.Row]) -> dict[str, frozenset[str]]:
    grouped: dict[str, set[str]] = {}
    for row in rows:
        grouped.setdefault(str(row["surface"]), set()).add(str(row["item_key"]))
    return {surface: frozenset(items) for surface, items in grouped.items()}


def _dump_time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _micros(value: timedelta) -> int:
    return value // timedelta(microseconds=1)
