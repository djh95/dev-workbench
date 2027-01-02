"""WorkItemRepository 的 SQLite 实现。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime
from types import MappingProxyType

from dev_workbench.domain.issue import Issue
from dev_workbench.domain.ports import ItemFilter
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared.enums import ItemKind, Part, ScopeName
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import (
    Activities,
    Checks,
    Fetched,
    Files,
    ItemPatch,
    Link,
    Links,
    PartData,
    PartStamp,
    Reviews,
    Summary,
)
from dev_workbench.domain.shared.values import CommitSha, ItemRef, RepoRef
from dev_workbench.domain.work_item import WorkItem
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.part_codec import dump_part, load_part
from dev_workbench.infra.db.work_item_index import (
    commit_scope_members,
    find_open_items,
    forget_indexes,
    load_links,
    replace_files,
    replace_links,
    stage_scope_members,
)
from dev_workbench.infra.db.work_item_query import (
    add_scope_members,
    forget_scope_members,
    load_scopes,
    purge_closed_items,
    purge_stale_file_parts,
    query_items,
)

_HEAD_PARTS = frozenset({Part.FILES, Part.CHECKS})
_DETAIL_PARTS = (Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES, Part.LINKS)
_SELECT_ITEM = """
SELECT * FROM items
WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
"""
_SELECT_SUMMARY_STAMP = """
SELECT summary_fetched_at, summary_head_sha FROM items
WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
"""
_SELECT_PART_STAMPS = """
SELECT part, fetched_at, head_sha FROM item_parts
WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
"""
_SELECT_PART = """
SELECT payload_json, fetched_at, head_sha FROM item_parts
WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ? AND part = ?
"""
_DELETE_ITEM = """
DELETE FROM items
WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
"""
_UPDATE_SUMMARY = """
UPDATE items
SET summary_json = ?, summary_fetched_at = ?, summary_head_sha = ?
WHERE forge = ? AND owner = ? AND name = ? AND kind = ? AND number = ?
"""


class SqliteWorkItemRepository:
    """条目缓存、索引与来源成员。"""

    def __init__(self, database: Database) -> None:
        self._database = database

    def apply(self, patches: Sequence[ItemPatch]) -> None:
        with self._database.immediate() as connection:
            for patch in patches:
                self._apply_one(connection, patch)

    def get(self, ref: ItemRef, parts: frozenset[Part] | None = None) -> WorkItem | None:
        connection = self._database.connect()
        row = connection.execute(_SELECT_ITEM, _key(ref)).fetchone()
        if row is None:
            return None
        return _materialize(connection, ref, row, parts)

    def stamps(self, refs: Sequence[ItemRef]) -> Mapping[ItemRef, Mapping[Part, PartStamp]]:
        connection = self._database.connect()
        result: dict[ItemRef, Mapping[Part, PartStamp]] = {}
        for ref in refs:
            row = connection.execute(_SELECT_SUMMARY_STAMP, _key(ref)).fetchone()
            if row is None:
                continue
            found: dict[Part, PartStamp] = {
                Part.SUMMARY: PartStamp(
                    datetime.fromisoformat(str(row["summary_fetched_at"])),
                    _parse_sha(row["summary_head_sha"]),
                )
            }
            for part_row in connection.execute(_SELECT_PART_STAMPS, _key(ref)):
                found[Part(str(part_row["part"]))] = PartStamp(
                    datetime.fromisoformat(str(part_row["fetched_at"])),
                    _parse_sha(part_row["head_sha"]),
                )
            result[ref] = MappingProxyType(found)
        return MappingProxyType(result)

    def forget(self, refs: Sequence[ItemRef]) -> None:
        with self._database.immediate() as connection:
            for ref in refs:
                connection.execute(_DELETE_ITEM, _key(ref))
                forget_scope_members(connection, ref)
                forget_indexes(connection, ref)

    def query(self, flt: ItemFilter, parts: frozenset[Part] | None = None) -> Sequence[WorkItem]:
        return query_items(self, flt, parts)

    def add_to_scope(self, scope: ScopeName, refs: frozenset[ItemRef]) -> None:
        add_scope_members(self._database, scope, refs)

    def scopes_of(self, ref: ItemRef) -> frozenset[ScopeName]:
        return load_scopes(self._database, ref)

    def purge_closed(self, before: datetime, keep: frozenset[ItemRef]) -> int:
        return purge_closed_items(self, before, keep)

    def purge_stale_files(self, before: datetime, keep: frozenset[ItemRef]) -> int:
        return purge_stale_file_parts(self._database, before, keep)

    def find_open_by_files(
        self,
        repo: RepoRef,
        paths: frozenset[str],
        exclude: ItemRef | None = None,
        limit: int = 5,
    ) -> Sequence[WorkItem]:
        return find_open_items(self, repo, paths, exclude, limit)

    def links_of(self, ref: ItemRef) -> tuple[Link, ...]:
        return load_links(self._database, ref)

    def stage_scope_members(self, scope: ScopeName, run_id: str, refs: frozenset[ItemRef]) -> None:
        stage_scope_members(self._database, scope, run_id, refs)

    def commit_scope_run(self, scope: ScopeName, run_id: str) -> frozenset[ItemRef]:
        return commit_scope_members(self._database, scope, run_id)

    def _apply_one(self, connection: sqlite3.Connection, patch: ItemPatch) -> None:
        row = connection.execute(_SELECT_ITEM, _key(patch.ref)).fetchone()
        if row is None:
            if patch.summary is None:
                raise InvalidInputError("new item requires SUMMARY")
            _write_summary(connection, patch.ref, patch.summary, insert=True)
            summary = patch.summary
        else:
            summary = _stored_summary(row)
            if patch.summary is not None and patch.summary.fetched_at >= summary.fetched_at:
                _write_summary(connection, patch.ref, patch.summary, insert=False)
                summary = patch.summary
        incoming = {
            Part.FILES: patch.files,
            Part.CHECKS: patch.checks,
            Part.REVIEWS: patch.reviews,
            Part.ACTIVITIES: patch.activities,
            Part.LINKS: patch.links,
        }
        for part in _DETAIL_PARTS:
            _merge_part(
                connection,
                patch.ref,
                part,
                incoming[part],
                summary.data.head_sha,
            )


def _write_summary(
    connection: sqlite3.Connection,
    ref: ItemRef,
    summary: Fetched[Summary],
    *,
    insert: bool,
) -> None:
    values = (
        dump_part(summary.data),
        summary.fetched_at.isoformat(),
        None if summary.head_sha is None else summary.head_sha.value,
    )
    if insert:
        connection.execute(
            """
            INSERT INTO items (
                forge, owner, name, kind, number,
                summary_json, summary_fetched_at, summary_head_sha
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*_key(ref), *values),
        )
        return
    connection.execute(_UPDATE_SUMMARY, (*values, *_key(ref)))


def _merge_part(
    connection: sqlite3.Connection,
    ref: ItemRef,
    part: Part,
    incoming: Fetched[PartData] | None,
    current_head: CommitSha | None,
) -> None:
    if incoming is None:
        return
    current = _load_fetched(connection, ref, part)
    if current is not None and incoming.fetched_at < current.fetched_at:
        return
    if (
        part in _HEAD_PARTS
        and current is not None
        and current.head_sha == current_head
        and incoming.head_sha != current_head
    ):
        return
    connection.execute(
        """
        INSERT INTO item_parts (
            forge, owner, name, kind, number, part, payload_json, fetched_at, head_sha
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(forge, owner, name, kind, number, part) DO UPDATE SET
            payload_json = excluded.payload_json,
            fetched_at = excluded.fetched_at,
            head_sha = excluded.head_sha
        """,
        (
            *_key(ref),
            part.value,
            dump_part(incoming.data),
            incoming.fetched_at.isoformat(),
            None if incoming.head_sha is None else incoming.head_sha.value,
        ),
    )
    if part is Part.FILES and isinstance(incoming.data, Files):
        replace_files(
            connection,
            ref,
            Fetched(incoming.data, incoming.fetched_at, incoming.head_sha),
        )
    if part is Part.LINKS and isinstance(incoming.data, Links):
        replace_links(connection, ref, incoming.data)


def _load_fetched(
    connection: sqlite3.Connection, ref: ItemRef, part: Part
) -> Fetched[PartData] | None:
    row = connection.execute(_SELECT_PART, (*_key(ref), part.value)).fetchone()
    if row is None:
        return None
    data = load_part(part.value, str(row["payload_json"]))
    return Fetched(
        data, datetime.fromisoformat(str(row["fetched_at"])), _parse_sha(row["head_sha"])
    )


def _materialize(
    connection: sqlite3.Connection,
    ref: ItemRef,
    row: sqlite3.Row,
    parts: frozenset[Part] | None,
) -> WorkItem:
    wanted = None if parts is None else parts | {Part.SUMMARY}
    summary = _stored_summary(row)
    loaded = {
        part: _visible(_load_fetched(connection, ref, part), summary.data.head_sha, part, wanted)
        for part in _DETAIL_PARTS
    }
    activities = loaded[Part.ACTIVITIES]
    links = loaded[Part.LINKS]
    if ref.kind == ItemKind.ISSUE:
        return Issue(
            ref=ref,
            summary=summary.data,
            activities=None if activities is None else _expect(activities.data, Activities),
            links=None if links is None else _expect(links.data, Links),
        )
    if ref.kind != ItemKind.PULL_REQUEST:
        raise InvalidInputError(f"unsupported item kind: {ref.kind}")
    files = loaded[Part.FILES]
    checks = loaded[Part.CHECKS]
    reviews = loaded[Part.REVIEWS]
    return PullRequest(
        ref=ref,
        summary=summary.data,
        files=None if files is None else _expect(files.data, Files),
        checks=None if checks is None else _expect(checks.data, Checks),
        reviews=None if reviews is None else _expect(reviews.data, Reviews),
        activities=None if activities is None else _expect(activities.data, Activities),
        links=None if links is None else _expect(links.data, Links),
    )


def _visible(
    fetched: Fetched[PartData] | None,
    head: CommitSha | None,
    part: Part,
    wanted: frozenset[Part] | None,
) -> Fetched[PartData] | None:
    if fetched is None or (wanted is not None and part not in wanted):
        return None
    if part in _HEAD_PARTS and fetched.head_sha != head:
        return None
    return fetched


def _stored_summary(row: sqlite3.Row) -> Fetched[Summary]:
    data = load_part("summary", str(row["summary_json"]))
    if not isinstance(data, Summary):
        raise InvalidInputError("stored summary has the wrong type")
    return Fetched(
        data,
        datetime.fromisoformat(str(row["summary_fetched_at"])),
        _parse_sha(row["summary_head_sha"]),
    )


def _expect[T: PartData](data: PartData, cls: type[T]) -> T:
    if not isinstance(data, cls):
        raise InvalidInputError(f"stored part is not {cls.__name__}")
    return data


def _key(ref: ItemRef) -> tuple[str, str, str, str, int]:
    return (ref.repo.forge, ref.repo.owner, ref.repo.name, ref.kind.value, ref.number)


def _parse_sha(value: object) -> CommitSha | None:
    if value is None:
        return None
    return CommitSha(str(value))
