"""条目缓存的文件索引、关联边与来源成员提交。"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import TYPE_CHECKING

from dev_workbench.domain.shared.enums import ItemKind, ItemState, LinkKind, Part, ScopeName
from dev_workbench.domain.shared.parts import Fetched, Files, Link, Links
from dev_workbench.domain.shared.values import ItemRef, RepoRef
from dev_workbench.domain.work_item import WorkItem
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.work_item_query import item_key, row_ref

if TYPE_CHECKING:
    from dev_workbench.infra.db.work_items import SqliteWorkItemRepository


def replace_files(connection: sqlite3.Connection, ref: ItemRef, incoming: Fetched[Files]) -> None:
    connection.execute(
        """
        DELETE FROM item_files
        WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
        """,
        item_key(ref),
    )
    head = None if incoming.head_sha is None else incoming.head_sha.value
    for changed in incoming.data.files:
        connection.execute(
            """
            INSERT INTO item_files (forge, owner, name, kind, number, path, head_sha)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (*item_key(ref), changed.path, head),
        )


def replace_links(connection: sqlite3.Connection, ref: ItemRef, links: Links) -> None:
    connection.execute(
        """
        DELETE FROM item_links
        WHERE source_forge = ? AND source_owner = ? AND source_name = ?
          AND source_kind = ? AND source_number = ?
        """,
        item_key(ref),
    )
    for edge in links.items:
        connection.execute(
            """
            INSERT OR IGNORE INTO item_links (
                kind,
                source_forge, source_owner, source_name, source_kind, source_number,
                target_forge, target_owner, target_name, target_kind, target_number
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (edge.kind.value, *item_key(edge.source), *item_key(edge.target)),
        )


def forget_indexes(connection: sqlite3.Connection, ref: ItemRef) -> None:
    connection.execute(
        """
        DELETE FROM item_links
        WHERE (source_forge = ? AND source_owner = ? AND source_name = ?
               AND source_kind = ? AND source_number = ?)
           OR (target_forge = ? AND target_owner = ? AND target_name = ?
               AND target_kind = ? AND target_number = ?)
        """,
        (*item_key(ref), *item_key(ref)),
    )
    connection.execute(
        """
        DELETE FROM scope_staged
        WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
        """,
        item_key(ref),
    )


def delete_file_index(connection: sqlite3.Connection, ref: ItemRef) -> None:
    connection.execute(
        """
        DELETE FROM item_files
        WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
        """,
        item_key(ref),
    )


def find_open_items(
    repo: SqliteWorkItemRepository,
    target: RepoRef,
    paths: frozenset[str],
    exclude: ItemRef | None,
    limit: int,
) -> Sequence[WorkItem]:
    if not paths:
        return ()
    hits: list[WorkItem] = []
    seen: set[ItemRef] = set()
    rows = repo._database.connect().execute(
        """
        SELECT f.forge, f.owner, f.name, f.kind, f.number, f.path
        FROM item_files AS f
        JOIN items AS i
          ON i.forge = f.forge AND i.owner = f.owner AND i.name = f.name
         AND i.kind = f.kind AND i.number = f.number
        WHERE f.forge = ? AND f.owner = ? AND f.name = ? AND f.kind = ?
          AND f.head_sha IS i.summary_head_sha
        """,
        (target.forge, target.owner, target.name, ItemKind.PULL_REQUEST.value),
    )
    for row in rows:
        ref = row_ref(row)
        if str(row["path"]) not in paths or ref == exclude or ref in seen:
            continue
        item = repo.get(ref, frozenset({Part.FILES}))
        if item is None or item.summary.state != ItemState.OPEN:
            continue
        seen.add(ref)
        hits.append(item)
        if len(hits) >= limit:
            break
    return tuple(hits)


def load_links(database: Database, ref: ItemRef) -> tuple[Link, ...]:
    rows = database.connect().execute(
        """
        SELECT kind,
               source_forge, source_owner, source_name, source_kind, source_number,
               target_forge, target_owner, target_name, target_kind, target_number
        FROM item_links
        WHERE (source_forge = ? AND source_owner = ? AND source_name = ?
               AND source_kind = ? AND source_number = ?)
           OR (target_forge = ? AND target_owner = ? AND target_name = ?
               AND target_kind = ? AND target_number = ?)
        """,
        (*item_key(ref), *item_key(ref)),
    )
    return tuple(_row_link(row) for row in rows)


def stage_scope_members(
    database: Database, scope: ScopeName, run_id: str, refs: frozenset[ItemRef]
) -> None:
    with database.immediate() as connection:
        for ref in refs:
            connection.execute(
                """
                INSERT OR IGNORE INTO scope_staged (
                    scope, run_id, forge, owner, name, kind, number
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (scope.value, run_id, *item_key(ref)),
            )


def commit_scope_members(database: Database, scope: ScopeName, run_id: str) -> frozenset[ItemRef]:
    with database.immediate() as connection:
        previous = {
            row_ref(row)
            for row in connection.execute(
                """
                SELECT forge, owner, name, kind, number FROM scope_members
                WHERE scope = ?
                """,
                (scope.value,),
            )
        }
        current = {
            row_ref(row)
            for row in connection.execute(
                """
                SELECT forge, owner, name, kind, number FROM scope_staged
                WHERE scope = ? AND run_id = ?
                """,
                (scope.value, run_id),
            )
        }
        connection.execute("DELETE FROM scope_members WHERE scope = ?", (scope.value,))
        for ref in current:
            connection.execute(
                """
                INSERT INTO scope_members (scope, forge, owner, name, kind, number)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (scope.value, *item_key(ref)),
            )
        connection.execute("DELETE FROM scope_staged WHERE scope = ?", (scope.value,))
        return frozenset(previous - current)


def _row_link(row: sqlite3.Row) -> Link:
    return Link(
        kind=LinkKind(str(row["kind"])),
        source=_edge_ref(row, "source"),
        target=_edge_ref(row, "target"),
    )


def _edge_ref(row: sqlite3.Row, side: str) -> ItemRef:
    prefix = "source" if side == "source" else "target"
    return ItemRef(
        repo=RepoRef(
            forge=str(row[f"{prefix}_forge"]),
            owner=str(row[f"{prefix}_owner"]),
            name=str(row[f"{prefix}_name"]),
        ),
        kind=ItemKind(str(row[f"{prefix}_kind"])),
        number=int(row[f"{prefix}_number"]),
    )
