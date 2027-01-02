"""仓储与固定时钟的内存假实现，供契约测试和并行开发使用。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import copy
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType

from dev_workbench.domain.agent_session import AgentSession, require_session_text
from dev_workbench.domain.issue import Issue
from dev_workbench.domain.ports import ItemFilter, SyncState, SyncStatus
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
from dev_workbench.domain.shared.values import ItemRef, RepoRef, require_utc
from dev_workbench.domain.work_item import WorkItem

_HEAD_PARTS = frozenset({Part.FILES, Part.CHECKS})


class FrozenClock:
    """返回固定的 UTC 时间。"""

    def __init__(self, now: datetime) -> None:
        self._now = require_utc(now, "clock.now")

    def now(self) -> datetime:
        return self._now


@dataclass
class _Stored:
    summary: Fetched[Summary]
    files: Fetched[Files] | None = None
    checks: Fetched[Checks] | None = None
    reviews: Fetched[Reviews] | None = None
    activities: Fetched[Activities] | None = None
    links: Fetched[Links] | None = None


@dataclass
class MemoryWorkItemRepository:
    """内存条目缓存。forget 只清缓存与索引。"""

    _items: dict[ItemRef, _Stored] = field(default_factory=dict)
    _edges: set[Link] = field(default_factory=set)
    _scopes: dict[ScopeName, set[ItemRef]] = field(default_factory=dict)
    _staged: dict[tuple[ScopeName, str], set[ItemRef]] = field(default_factory=dict)

    def apply(self, patches: Sequence[ItemPatch]) -> None:
        items = {ref: copy(stored) for ref, stored in self._items.items()}
        edges = set(self._edges)
        try:
            for patch in patches:
                self._apply_one(patch)
        except Exception:
            self._items = items
            self._edges = edges
            raise

    def get(self, ref: ItemRef, parts: frozenset[Part] | None = None) -> WorkItem | None:
        stored = self._items.get(ref)
        if stored is None:
            return None
        return self._materialize(ref, stored, parts)

    def stamps(self, refs: Sequence[ItemRef]) -> Mapping[ItemRef, Mapping[Part, PartStamp]]:
        result: dict[ItemRef, Mapping[Part, PartStamp]] = {}
        for ref in refs:
            stored = self._items.get(ref)
            if stored is None:
                continue
            found: dict[Part, PartStamp] = {
                Part.SUMMARY: PartStamp(stored.summary.fetched_at, stored.summary.head_sha)
            }
            for part, fetched in self._parts(stored).items():
                if fetched is not None:
                    found[part] = PartStamp(fetched.fetched_at, fetched.head_sha)
            result[ref] = MappingProxyType(found)
        return MappingProxyType(result)

    def forget(self, refs: Sequence[ItemRef]) -> None:
        gone = set(refs)
        for ref in gone:
            self._items.pop(ref, None)
        self._edges = {
            edge for edge in self._edges if edge.source not in gone and edge.target not in gone
        }
        for members in self._scopes.values():
            members.difference_update(gone)
        for members in self._staged.values():
            members.difference_update(gone)

    def query(self, flt: ItemFilter, parts: frozenset[Part] | None = None) -> Sequence[WorkItem]:
        found: list[WorkItem] = []
        for ref, stored in self._items.items():
            item = self._materialize(ref, stored, parts)
            if self._matches(item, flt):
                found.append(item)
        return tuple(found)

    def find_open_by_files(
        self,
        repo: RepoRef,
        paths: frozenset[str],
        exclude: ItemRef | None = None,
        limit: int = 5,
    ) -> Sequence[WorkItem]:
        hits: list[WorkItem] = []
        for ref, stored in self._items.items():
            if ref.repo != repo or ref == exclude or ref.kind != ItemKind.PULL_REQUEST:
                continue
            item = self._materialize(ref, stored, frozenset({Part.FILES}))
            if item.summary.state != ItemState.OPEN or not isinstance(item, PullRequest):
                continue
            if item.files is None:
                continue
            if any(changed.path in paths for changed in item.files.files):
                hits.append(item)
            if len(hits) >= limit:
                break
        return tuple(hits)

    def links_of(self, ref: ItemRef) -> tuple[Link, ...]:
        return tuple(edge for edge in self._edges if edge.source == ref or edge.target == ref)

    def add_to_scope(self, scope: ScopeName, refs: frozenset[ItemRef]) -> None:
        self._scopes.setdefault(scope, set()).update(refs)

    def stage_scope_members(self, scope: ScopeName, run_id: str, refs: frozenset[ItemRef]) -> None:
        self._staged.setdefault((scope, run_id), set()).update(refs)

    def commit_scope_run(self, scope: ScopeName, run_id: str) -> frozenset[ItemRef]:
        previous = set(self._scopes.get(scope, set()))
        current = set(self._staged.pop((scope, run_id), set()))
        self._scopes[scope] = current
        stale_keys = [key for key in self._staged if key[0] == scope]
        for key in stale_keys:
            del self._staged[key]
        return frozenset(previous - current)

    def scopes_of(self, ref: ItemRef) -> frozenset[ScopeName]:
        return frozenset(scope for scope, members in self._scopes.items() if ref in members)

    def purge_closed(self, before: datetime, keep: frozenset[ItemRef]) -> int:
        cutoff = require_utc(before, "purge_closed.before")
        doomed = [
            ref
            for ref, stored in self._items.items()
            if ref not in keep
            and stored.summary.data.state != ItemState.OPEN
            and stored.summary.data.updated_at < cutoff
        ]
        self.forget(doomed)
        return len(doomed)

    def purge_stale_files(self, before: datetime, keep: frozenset[ItemRef]) -> int:
        cutoff = require_utc(before, "purge_stale_files.before")
        removed = 0
        for ref, stored in self._items.items():
            if ref in keep or stored.files is None:
                continue
            if stored.files.fetched_at < cutoff:
                stored.files = None
                removed += 1
        return removed

    def _apply_one(self, patch: ItemPatch) -> None:
        stored = self._items.get(patch.ref)
        if stored is None:
            if patch.summary is None:
                raise InvalidInputError("new item requires SUMMARY")
            stored = _Stored(summary=patch.summary)
            self._items[patch.ref] = stored
        elif patch.summary is not None and patch.summary.fetched_at >= stored.summary.fetched_at:
            stored.summary = patch.summary
        current_head = stored.summary.data.head_sha
        stored.files = _merge_head(stored.files, patch.files, current_head)
        stored.checks = _merge_head(stored.checks, patch.checks, current_head)
        stored.reviews = _merge_part(stored.reviews, patch.reviews)
        stored.activities = _merge_part(stored.activities, patch.activities)
        stored.links = self._merge_links(patch, stored.links)

    def _merge_links(
        self, patch: ItemPatch, current: Fetched[Links] | None
    ) -> Fetched[Links] | None:
        incoming = patch.links
        if incoming is None:
            return current
        if current is not None and incoming.fetched_at < current.fetched_at:
            return current
        self._edges = {edge for edge in self._edges if edge.source != patch.ref}
        self._edges.update(incoming.data.items)
        return incoming

    def _materialize(
        self, ref: ItemRef, stored: _Stored, parts: frozenset[Part] | None
    ) -> WorkItem:
        wanted = None if parts is None else parts | {Part.SUMMARY}
        head = stored.summary.data.head_sha
        activities = _visible(stored.activities, head, Part.ACTIVITIES, wanted)
        links = _visible(stored.links, head, Part.LINKS, wanted)
        if ref.kind == ItemKind.ISSUE:
            return Issue(
                ref=ref,
                summary=stored.summary.data,
                activities=None if activities is None else activities.data,
                links=None if links is None else links.data,
            )
        if ref.kind != ItemKind.PULL_REQUEST:
            raise InvalidInputError(f"unsupported item kind: {ref.kind}")
        files = _visible(stored.files, head, Part.FILES, wanted)
        checks = _visible(stored.checks, head, Part.CHECKS, wanted)
        reviews = _visible(stored.reviews, head, Part.REVIEWS, wanted)
        return PullRequest(
            ref=ref,
            summary=stored.summary.data,
            files=None if files is None else files.data,
            checks=None if checks is None else checks.data,
            reviews=None if reviews is None else reviews.data,
            activities=None if activities is None else activities.data,
            links=None if links is None else links.data,
        )

    def _matches(self, item: WorkItem, flt: ItemFilter) -> bool:
        return (
            _matches_identity(item, flt, self._scopes)
            and _matches_checks(item, flt)
            and self._matches_parts(item, flt)
        )

    def _matches_parts(self, item: WorkItem, flt: ItemFilter) -> bool:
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
        stamps = self.stamps((item.ref,)).get(item.ref, {})
        if (
            flt.stale_parts
            and flt.stale_before is not None
            and not any(
                part in stamps and stamps[part].fetched_at < flt.stale_before
                for part in flt.stale_parts
            )
        ):
            return False
        return not (
            flt.outdated_parts
            and not any(
                part in stamps and item.summary.updated_at > stamps[part].fetched_at
                for part in flt.outdated_parts
            )
        )

    def _parts(self, stored: _Stored) -> dict[Part, Fetched[PartData] | None]:
        return {
            Part.FILES: stored.files,
            Part.CHECKS: stored.checks,
            Part.REVIEWS: stored.reviews,
            Part.ACTIVITIES: stored.activities,
            Part.LINKS: stored.links,
        }


@dataclass
class MemorySyncStateRepository:
    """按 owner_id 分开保存同步水位和状态。"""

    _states: dict[tuple[str, ScopeName], SyncState] = field(default_factory=dict)
    _statuses: dict[tuple[str, ScopeName], SyncStatus] = field(default_factory=dict)

    def load(self, owner_id: str, scope: ScopeName) -> SyncState:
        return self._states.get((owner_id, scope), SyncState())

    def save(self, owner_id: str, scope: ScopeName, state: SyncState) -> None:
        self._states[(owner_id, scope)] = state

    def record(self, owner_id: str, status: SyncStatus) -> None:
        self._statuses[(owner_id, status.scope)] = status

    def statuses(self, owner_id: str) -> Sequence[SyncStatus]:
        return tuple(
            status for (owner, _scope), status in self._statuses.items() if owner == owner_id
        )


_SessionKey = tuple[str, ItemRef, str, str]


@dataclass
class MemoryAgentSessionRepository:
    """内存会话绑定与前缀 prompt。"""

    _sessions: dict[_SessionKey, AgentSession] = field(default_factory=dict)
    _prompts: dict[tuple[str, RepoRef], str] = field(default_factory=dict)

    def current(self, owner_id: str, ref: ItemRef) -> AgentSession | None:
        for session in self.history(owner_id, ref):
            if session.is_current:
                return session
        return None

    def history(self, owner_id: str, ref: ItemRef) -> Sequence[AgentSession]:
        found = [
            session
            for session in self._sessions.values()
            if session.owner_id == owner_id and session.ref == ref
        ]
        found.sort(key=lambda session: session.last_opened_at, reverse=True)
        return tuple(found)

    def save(self, session: AgentSession) -> None:
        if session.is_current:
            for key, stored in list(self._sessions.items()):
                if stored.owner_id == session.owner_id and stored.ref == session.ref:
                    self._sessions[key] = stored.archive()
        key = (session.owner_id, session.ref, session.entry, session.session_id)
        self._sessions[key] = session

    def prefix_prompt(self, owner_id: str, repo: RepoRef) -> str:
        return self._prompts.get((owner_id, repo), "")

    def save_prefix_prompt(self, owner_id: str, repo: RepoRef, prompt: str) -> None:
        if not isinstance(prompt, str):
            raise InvalidInputError("prefix prompt must be a string")
        require_session_text(owner_id, "prompt.owner_id")
        self._prompts[(owner_id, repo)] = prompt


def _matches_identity(
    item: WorkItem, flt: ItemFilter, scopes: dict[ScopeName, set[ItemRef]]
) -> bool:
    summary = item.summary
    if flt.repos and item.ref.repo not in flt.repos:
        return False
    if flt.kind is not None and item.ref.kind != flt.kind:
        return False
    if summary.state not in flt.states:
        return False
    if flt.scope is not None and item.ref not in scopes.get(flt.scope, set()):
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


def _merge_part[T: PartData](
    current: Fetched[T] | None, incoming: Fetched[T] | None
) -> Fetched[T] | None:
    if incoming is None:
        return current
    if current is not None and incoming.fetched_at < current.fetched_at:
        return current
    return incoming


def _merge_head[T: PartData](
    current: Fetched[T] | None, incoming: Fetched[T] | None, current_head: object
) -> Fetched[T] | None:
    if incoming is None:
        return current
    if (
        current is not None
        and current.head_sha == current_head
        and incoming.head_sha != current_head
    ):
        return current
    return _merge_part(current, incoming)


def _visible[T: PartData](
    fetched: Fetched[T] | None,
    head: object,
    part: Part,
    wanted: frozenset[Part] | None,
) -> Fetched[T] | None:
    if fetched is None or (wanted is not None and part not in wanted):
        return None
    if part in _HEAD_PARTS and fetched.head_sha != head:
        return None
    return fetched
