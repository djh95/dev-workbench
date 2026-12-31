"""TrackingRepository 与撤销令牌的 SQLite 实现。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from dev_workbench.domain.shared.enums import ItemKind, ReviewMark
from dev_workbench.domain.shared.values import CommitSha, ItemRef, RepoRef, UndoToken
from dev_workbench.domain.user_tracking import Snooze, UserTracking
from dev_workbench.infra.db.connection import Database


@dataclass(frozen=True)
class StoredUndo:
    """已保存的撤销令牌。"""

    owner_id: str
    snapshot: UserTracking
    expires_at: datetime
    used: bool


class SqliteTrackingRepository:
    """按归属键和条目保存个人跟踪状态。没有记录时返回默认值。"""

    def __init__(self, database: Database) -> None:
        self._database = database

    def get(self, owner_id: str, ref: ItemRef) -> UserTracking:
        row = (
            self._database.connect()
            .execute(
                """
                SELECT * FROM user_tracking
                WHERE owner_id = ? AND forge = ? AND owner = ? AND name = ?
                  AND kind = ? AND number = ?
                """,
                (owner_id, *_item_key(ref)),
            )
            .fetchone()
        )
        if row is None:
            return UserTracking(owner_id=owner_id, ref=ref)
        return _row_tracking(row)

    def all(self, owner_id: str) -> Mapping[ItemRef, UserTracking]:
        rows = self._database.connect().execute(
            "SELECT * FROM user_tracking WHERE owner_id = ?",
            (owner_id,),
        )
        return MappingProxyType({_row_ref(row): _row_tracking(row) for row in rows})

    def save(self, tracking: UserTracking) -> None:
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO user_tracking (
                    owner_id, forge, owner, name, kind, number, seen_at, snooze_until,
                    snooze_since, inbox_dismissed_at, inbox_dismissed_while_draft,
                    review_dismissed_at, followed, review_pinned, review_mark, marked_sha,
                    marked_at, false_positives
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, forge, owner, name, kind, number) DO UPDATE SET
                    seen_at = excluded.seen_at,
                    snooze_until = excluded.snooze_until,
                    snooze_since = excluded.snooze_since,
                    inbox_dismissed_at = excluded.inbox_dismissed_at,
                    inbox_dismissed_while_draft = excluded.inbox_dismissed_while_draft,
                    review_dismissed_at = excluded.review_dismissed_at,
                    followed = excluded.followed,
                    review_pinned = excluded.review_pinned,
                    review_mark = excluded.review_mark,
                    marked_sha = excluded.marked_sha,
                    marked_at = excluded.marked_at,
                    false_positives = excluded.false_positives
                """,
                _tracking_values(tracking),
            )


class SqliteUndoStore:
    """持久化服务端撤销令牌。"""

    def __init__(self, database: Database) -> None:
        self._database = database

    def put(
        self,
        token: UndoToken,
        owner_id: str,
        snapshot: UserTracking,
        expires_at: datetime,
    ) -> None:
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO undo_tokens (token, owner_id, expires_at, used, snapshot)
                VALUES (?, ?, ?, 0, ?)
                """,
                (token.value, owner_id, expires_at.isoformat(), _dump_tracking(snapshot)),
            )

    def get(self, token: UndoToken) -> StoredUndo | None:
        row = (
            self._database.connect()
            .execute("SELECT * FROM undo_tokens WHERE token = ?", (token.value,))
            .fetchone()
        )
        if row is None:
            return None
        return StoredUndo(
            owner_id=str(row["owner_id"]),
            snapshot=_load_tracking(str(row["snapshot"])),
            expires_at=datetime.fromisoformat(str(row["expires_at"])),
            used=bool(int(row["used"])),
        )

    def mark_used(self, token: UndoToken) -> None:
        with self._database.immediate() as connection:
            connection.execute(
                "UPDATE undo_tokens SET used = 1 WHERE token = ?",
                (token.value,),
            )


def _item_key(ref: ItemRef) -> tuple[str, str, str, str, int]:
    return (ref.repo.forge, ref.repo.owner, ref.repo.name, ref.kind.value, ref.number)


def _row_ref(row: sqlite3.Row) -> ItemRef:
    return ItemRef(
        repo=RepoRef(forge=str(row["forge"]), owner=str(row["owner"]), name=str(row["name"])),
        kind=ItemKind(str(row["kind"])),
        number=int(row["number"]),
    )


def _row_tracking(row: sqlite3.Row) -> UserTracking:
    snooze = None
    if row["snooze_since"] is not None:
        until = row["snooze_until"]
        snooze = Snooze(
            until=None if until is None else datetime.fromisoformat(str(until)),
            since=datetime.fromisoformat(str(row["snooze_since"])),
        )
    mark = row["review_mark"]
    sha = row["marked_sha"]
    return UserTracking(
        owner_id=str(row["owner_id"]),
        ref=_row_ref(row),
        seen_at=_load_time(row["seen_at"]),
        snooze=snooze,
        inbox_dismissed_at=_load_time(row["inbox_dismissed_at"]),
        inbox_dismissed_while_draft=bool(int(row["inbox_dismissed_while_draft"])),
        review_dismissed_at=_load_time(row["review_dismissed_at"]),
        followed=bool(int(row["followed"])),
        review_pinned=bool(int(row["review_pinned"])),
        review_mark=None if mark is None else ReviewMark(str(mark)),
        marked_sha=None if sha is None else CommitSha(str(sha)),
        marked_at=_load_time(row["marked_at"]),
        false_positives=tuple(json.loads(str(row["false_positives"]))),
    )


def _tracking_values(tracking: UserTracking) -> tuple[object, ...]:
    snooze = tracking.snooze
    return (
        tracking.owner_id,
        *_item_key(tracking.ref),
        _dump_time(tracking.seen_at),
        None if snooze is None else _dump_time(snooze.until),
        None if snooze is None else snooze.since.isoformat(),
        _dump_time(tracking.inbox_dismissed_at),
        1 if tracking.inbox_dismissed_while_draft else 0,
        _dump_time(tracking.review_dismissed_at),
        1 if tracking.followed else 0,
        1 if tracking.review_pinned else 0,
        None if tracking.review_mark is None else tracking.review_mark.value,
        None if tracking.marked_sha is None else tracking.marked_sha.value,
        _dump_time(tracking.marked_at),
        json.dumps(list(tracking.false_positives)),
    )


def _dump_tracking(tracking: UserTracking) -> str:
    payload = {
        "owner_id": tracking.owner_id,
        "forge": tracking.ref.repo.forge,
        "owner": tracking.ref.repo.owner,
        "name": tracking.ref.repo.name,
        "kind": tracking.ref.kind.value,
        "number": tracking.ref.number,
        "seen_at": _dump_time(tracking.seen_at),
        "snooze_until": None if tracking.snooze is None else _dump_time(tracking.snooze.until),
        "snooze_since": None if tracking.snooze is None else tracking.snooze.since.isoformat(),
        "inbox_dismissed_at": _dump_time(tracking.inbox_dismissed_at),
        "inbox_dismissed_while_draft": tracking.inbox_dismissed_while_draft,
        "review_dismissed_at": _dump_time(tracking.review_dismissed_at),
        "followed": tracking.followed,
        "review_pinned": tracking.review_pinned,
        "review_mark": None if tracking.review_mark is None else tracking.review_mark.value,
        "marked_sha": None if tracking.marked_sha is None else tracking.marked_sha.value,
        "marked_at": _dump_time(tracking.marked_at),
        "false_positives": list(tracking.false_positives),
    }
    return json.dumps(payload)


def _load_tracking(raw: str) -> UserTracking:
    data = json.loads(raw)
    snooze = None
    if data["snooze_since"] is not None:
        until = data["snooze_until"]
        snooze = Snooze(
            until=None if until is None else datetime.fromisoformat(until),
            since=datetime.fromisoformat(data["snooze_since"]),
        )
    mark = data["review_mark"]
    sha = data["marked_sha"]
    return UserTracking(
        owner_id=data["owner_id"],
        ref=ItemRef(
            repo=RepoRef(forge=data["forge"], owner=data["owner"], name=data["name"]),
            kind=ItemKind(data["kind"]),
            number=int(data["number"]),
        ),
        seen_at=_load_iso(data["seen_at"]),
        snooze=snooze,
        inbox_dismissed_at=_load_iso(data["inbox_dismissed_at"]),
        inbox_dismissed_while_draft=bool(data["inbox_dismissed_while_draft"]),
        review_dismissed_at=_load_iso(data["review_dismissed_at"]),
        followed=bool(data["followed"]),
        review_pinned=bool(data["review_pinned"]),
        review_mark=None if mark is None else ReviewMark(mark),
        marked_sha=None if sha is None else CommitSha(sha),
        marked_at=_load_iso(data["marked_at"]),
        false_positives=tuple(data["false_positives"]),
    )


def _dump_time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _load_time(value: object) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))


def _load_iso(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)
