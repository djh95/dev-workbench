"""条目缓存的查询、来源筛选与清理。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from dev_workbench.domain.ports import ItemFilter
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared.enums import (
    UNKNOWN,
    CheckState,
    ItemKind,
    ItemState,
    Part,
    ScopeName,
)
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import Fetched, PartStamp, Summary
from dev_workbench.domain.shared.values import CommitSha, ItemRef, RepoRef, require_utc
from dev_workbench.domain.work_item import WorkItem
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.part_codec import load_part

if TYPE_CHECKING:
    from dev_workbench.infra.db.work_items import SqliteWorkItemRepository


def item_key(ref: ItemRef) -> tuple[str, str, str, str, int]:
    return (ref.repo.forge, ref.repo.owner, ref.repo.name, ref.kind.value, ref.number)


def row_ref(row: sqlite3.Row) -> ItemRef:
    return ItemRef(
        repo=RepoRef(forge=str(row["forge"]), owner=str(row["owner"]), name=str(row["name"])),
        kind=ItemKind(str(row["kind"])),
        number=int(row["number"]),
    )


def stored_summary(row: sqlite3.Row) -> Fetched[Summary]:
    data = load_part("summary", str(row["summary_json"]))
    if not isinstance(data, Summary):
        raise InvalidInputError("stored summary has the wrong type")
    return Fetched(
        data,
        datetime.fromisoformat(str(row["summary_fetched_at"])),
        None if row["summary_head_sha"] is None else CommitSha(str(row["summary_head_sha"])),
    )


def query_items(
    repo: SqliteWorkItemRepository, flt: ItemFilter, parts: frozenset[Part] | None
) -> Sequence[WorkItem]:
    found: list[WorkItem] = []
    for row in repo._database.connect().execute("SELECT * FROM items"):
        item = repo.get(row_ref(row))
        if item is None or not _matches(repo, item, flt):
            continue
        loaded = item if parts is None else repo.get(item.ref, parts)
        if loaded is not None:
            found.append(loaded)
    return tuple(found)


def add_scope_members(database: Database, scope: ScopeName, refs: frozenset[ItemRef]) -> None:
    with database.immediate() as connection:
        for ref in refs:
            connection.execute(
                """
                INSERT OR IGNORE INTO scope_members (
                    scope, forge, owner, name, kind, number
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (scope.value, *item_key(ref)),
            )


def load_scopes(database: Database, ref: ItemRef) -> frozenset[ScopeName]:
    return frozenset(
        ScopeName(str(row["scope"]))
        for row in database.connect().execute(
            """
            SELECT scope FROM scope_members
            WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
            """,
            item_key(ref),
        )
    )


def forget_scope_members(connection: sqlite3.Connection, ref: ItemRef) -> None:
    connection.execute(
        """
        DELETE FROM scope_members
        WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
        """,
        item_key(ref),
    )


def purge_closed_items(
    repo: SqliteWorkItemRepository, before: datetime, keep: frozenset[ItemRef]
) -> int:
    cutoff = require_utc(before, "purge_closed.before")
    doomed = [
        row_ref(row)
        for row in repo._database.connect().execute("SELECT * FROM items")
        if row_ref(row) not in keep
        and stored_summary(row).data.state != ItemState.OPEN
        and stored_summary(row).data.updated_at < cutoff
    ]
    repo.forget(doomed)
    return len(doomed)


def purge_stale_file_parts(database: Database, before: datetime, keep: frozenset[ItemRef]) -> int:
    cutoff = require_utc(before, "purge_stale_files.before")
    removed = 0
    with database.immediate() as connection:
        rows = connection.execute(
            """
            SELECT forge, owner, name, kind, number, fetched_at FROM item_parts
            WHERE part = ?
            """,
            (Part.FILES.value,),
        ).fetchall()
        for row in rows:
            ref = row_ref(row)
            if ref in keep or datetime.fromisoformat(str(row["fetched_at"])) >= cutoff:
                continue
            connection.execute(
                """
                DELETE FROM item_parts
                WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
                  AND part = ?
                """,
                (*item_key(ref), Part.FILES.value),
            )
            connection.execute(
                """
                DELETE FROM item_files
                WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
                """,
                item_key(ref),
            )
            removed += 1
    return removed


def _matches(repo: SqliteWorkItemRepository, item: WorkItem, flt: ItemFilter) -> bool:
    return (
        _matches_identity(repo, item, flt)
        and _matches_checks(item, flt)
        and _matches_parts(repo, item, flt)
    )


def _matches_identity(repo: SqliteWorkItemRepository, item: WorkItem, flt: ItemFilter) -> bool:
    summary = item.summary
    if flt.repos and item.ref.repo not in flt.repos:
        return False
    if flt.kind is not None and item.ref.kind != flt.kind:
        return False
    if summary.state not in flt.states:
        return False
    if flt.scope is not None and flt.scope not in repo.scopes_of(item.ref):
        return False
    if flt.authors and summary.author not in flt.authors:
        return False
    return not (
        flt.closed_since is not None
        and (summary.closed_at is None or summary.closed_at < flt.closed_since)
    )


def _matches_checks(item: WorkItem, flt: ItemFilter) -> bool:
    checks = item.checks if isinstance(item, PullRequest) else None
    if flt.mergeable_unknown_only and (checks is None or checks.mergeable != UNKNOWN):
        return False
    return not (flt.pending_checks_only and (checks is None or checks.state != CheckState.PENDING))


def _matches_parts(repo: SqliteWorkItemRepository, item: WorkItem, flt: ItemFilter) -> bool:
    checks = item.checks if isinstance(item, PullRequest) else None
    visible = {
        Part.FILES: None if not isinstance(item, PullRequest) else item.files,
        Part.CHECKS: checks,
        Part.REVIEWS: None if not isinstance(item, PullRequest) else item.reviews,
        Part.ACTIVITIES: item.activities,
        Part.LINKS: item.links,
    }
    if flt.missing_parts and not any(visible.get(part) is None for part in flt.missing_parts):
        return False
    stamps = repo.stamps((item.ref,)).get(item.ref, {})
    if (
        flt.stale_parts
        and flt.stale_before is not None
        and not any(_stamp_before(stamps, part, flt.stale_before) for part in flt.stale_parts)
    ):
        return False
    return not (
        flt.outdated_parts
        and not any(_stamp_outdated(stamps, part, item) for part in flt.outdated_parts)
    )


def _stamp_before(stamps: Mapping[Part, PartStamp], part: Part, before: datetime) -> bool:
    stamp = stamps.get(part)
    return stamp is not None and stamp.fetched_at < before


def _stamp_outdated(stamps: Mapping[Part, PartStamp], part: Part, item: WorkItem) -> bool:
    stamp = stamps.get(part)
    return stamp is not None and item.summary.updated_at > stamp.fetched_at
