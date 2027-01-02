"""条目详情：摘要、最近活动、状态依据与关联列表。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from dev_workbench.domain.ports import Clock, ItemFilter, TrackingRepository, WorkItemRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.related import related_of
from dev_workbench.domain.relevance import RelevanceContext, default_relevance_signals
from dev_workbench.domain.repo_policy import RepositoryCatalog
from dev_workbench.domain.review_progress import ReviewProgress
from dev_workbench.domain.shared.enums import ItemState, Part, Turn
from dev_workbench.domain.shared.errors import NotFoundError
from dev_workbench.domain.shared.values import ItemRef, RepoRef
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer
from dev_workbench.domain.work_item import WorkItem

_DETAIL_PARTS = frozenset({Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES, Part.LINKS})
_RECENT = 10


@dataclass(frozen=True)
class ActivityLine:
    at: datetime
    actor: str
    body: str
    url: str | None


@dataclass(frozen=True)
class RelatedLine:
    kind: str
    ref: ItemRef
    title: str | None
    reason: str


@dataclass(frozen=True)
class ItemDetail:
    ref: ItemRef
    title: str
    body: str
    url: str
    state: str
    status: str | None
    turn: str
    reasons: tuple[str, ...]
    activities: tuple[ActivityLine, ...] | None
    seen: bool
    snoozed: bool
    dismissed: bool
    followed: bool


class DetailService(Protocol):
    def detail(self, viewer: Viewer, ref: ItemRef) -> ItemDetail: ...

    def related(self, viewer: Viewer, ref: ItemRef) -> Sequence[RelatedLine]: ...


class LocalDetailService:
    """从本地缓存组装详情。关联列表复用 C4 的 related_of。"""

    def __init__(
        self,
        items: WorkItemRepository,
        tracking: TrackingRepository,
        catalog: RepositoryCatalog,
        clock: Clock,
    ) -> None:
        self._items = items
        self._tracking = tracking
        self._catalog = catalog
        self._clock = clock

    def detail(self, viewer: Viewer, ref: ItemRef) -> ItemDetail:
        item = self._require(ref)
        row = self._tracking.get(viewer.owner_id, ref)
        status, turn, reasons = self._status(item, viewer, row)
        return ItemDetail(
            ref=item.ref,
            title=item.summary.title,
            body=item.summary.body,
            url=item.summary.url,
            state=item.summary.state.value,
            status=status,
            turn=turn,
            reasons=reasons,
            activities=_activities(item),
            seen=row.seen_at is not None,
            snoozed=row.snooze is not None,
            dismissed=row.inbox_dismissed_at is not None,
            followed=row.followed,
        )

    def related(self, viewer: Viewer, ref: ItemRef) -> Sequence[RelatedLine]:
        del viewer
        item = self._require(ref)
        return tuple(
            RelatedLine(
                kind=relation.kind.value,
                ref=relation.ref,
                title=relation.title,
                reason=relation.reason.code,
            )
            for relation in related_of(item, self._items)
        )

    def _require(self, ref: ItemRef) -> WorkItem:
        item = self._items.get(ref, parts=_DETAIL_PARTS)
        if item is None:
            raise NotFoundError(f"item not found: {ref}")
        return item

    def _status(
        self, item: WorkItem, viewer: Viewer, row: UserTracking
    ) -> tuple[str | None, str, tuple[str, ...]]:
        now = self._clock.now()
        policy = self._catalog.policy(item.ref.repo)
        if isinstance(item, PullRequest) and viewer.owns(item.summary.author):
            blockers = item.blockers(viewer, policy, now)
            if blockers:
                return (
                    blockers[0].reason.code,
                    blockers[0].turn.value,
                    tuple(blocker.reason.code for blocker in blockers),
                )
            return item.summary.state.value, Turn.NOBODY.value, ()
        if isinstance(item, PullRequest):
            progress = ReviewProgress.of(item, viewer, row, policy, now)
            if progress is not None:
                turn = Turn.ME.value if progress.my_turn else Turn.NOBODY.value
                return progress.status.value, turn, (progress.status.value,)
        reasons = tuple(
            reason.code
            for signal in default_relevance_signals()
            if (reason := signal.match(item, viewer, self._context(viewer))) is not None
        )
        status = reasons[0] if reasons else item.summary.state.value
        return status, Turn.NOBODY.value, reasons

    def _context(self, viewer: Viewer) -> RelevanceContext:
        mine = self._items.query(
            ItemFilter(states=frozenset({ItemState.OPEN})), parts=_DETAIL_PARTS
        )
        my_items = frozenset(item.ref for item in mine if viewer.owns(item.summary.author))
        my_open_pr_files: dict[ItemRef, frozenset[str]] = {}
        union: dict[RepoRef, frozenset[str]] = {}
        for item in mine:
            if not isinstance(item, PullRequest) or not viewer.owns(item.summary.author):
                continue
            paths = (
                frozenset() if item.files is None else frozenset(f.path for f in item.files.files)
            )
            my_open_pr_files[item.ref] = paths
            union[item.ref.repo] = union.get(item.ref.repo, frozenset()) | paths
        followed = frozenset(
            ref for ref, row in self._tracking.all(viewer.owner_id).items() if row.followed
        )
        return RelevanceContext(
            my_items=my_items,
            my_open_files=union,
            followed=followed,
            catalog=self._catalog,
            my_open_pr_files=my_open_pr_files,
        )


def _activities(item: WorkItem) -> tuple[ActivityLine, ...] | None:
    if item.activities is None:
        return None
    recent = sorted(item.activities.items, key=lambda activity: activity.at, reverse=True)
    return tuple(
        ActivityLine(
            at=activity.at,
            actor="" if activity.actor is None else activity.actor.login,
            body=activity.body,
            url=activity.url,
        )
        for activity in recent[:_RECENT]
    )
