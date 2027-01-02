"""我的 PR 列表：按阻塞原因筛选和排序。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from dev_workbench.domain.ports import Clock, ItemFilter, TrackingRepository, WorkItemRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepositoryCatalog
from dev_workbench.domain.shared.enums import ItemKind, ItemState, Part, Turn
from dev_workbench.domain.shared.values import CommitSha, ItemRef, Reason, require_utc
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer

_LIST_PARTS = frozenset({Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES})
_NEEDS_ME = frozenset(
    {
        "conflict",
        "awaiting_reply",
        "ci_failed",
        "needs_update",
        "needs_ci_trigger",
        "manual_check",
    }
)
_WAITING_OTHERS = frozenset({"waiting_review", "waiting_maintainer", "mergeable"})
_CODE_CHANGE = frozenset({"awaiting_reply", "ci_failed", "conflict", "needs_update"})
_PENDING_VERIFY = frozenset({"needs_ci_trigger", "waiting_checks"})
_NEED_REVIEW = frozenset({"waiting_review", "waiting_maintainer"})


class MyPrScope(StrEnum):
    ALL = "all"
    NEEDS_ME = "needs_me"
    WAITING_OTHERS = "waiting_others"


class MyPrActionFilter(StrEnum):
    CODE_CHANGE = "code_change"
    REPLY_COMMENT = "reply_comment"
    CI_FAILED = "ci_failed"
    CONFLICT_OR_BEHIND = "conflict_or_behind"
    PENDING_VERIFY = "pending_verify"
    NEED_REVIEW = "need_review"
    NEED_REVIEW_REMIND = "need_review_remind"
    NEED_MERGE = "need_merge"


@dataclass(frozen=True)
class MyPrQuery:
    scope: MyPrScope = MyPrScope.ALL
    action: MyPrActionFilter | None = None
    include_drafts: bool = True
    only_hidden: bool = False


@dataclass(frozen=True)
class ItemCard:
    ref: ItemRef
    title: str
    url: str
    status: str
    turn: Turn
    reasons: tuple[Reason, ...]
    since: datetime
    updated_at: datetime
    is_draft: bool = False
    head_sha: CommitSha | None = None
    needs_review_remind: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", require_utc(self.since, "card.since"))
        object.__setattr__(self, "updated_at", require_utc(self.updated_at, "card.updated_at"))


class MyPullRequestsService(Protocol):
    def list(self, viewer: Viewer, query: MyPrQuery | None = None) -> Sequence[ItemCard]: ...


class LocalMyPullRequestsService:
    """从缓存读取我创建的开放 PR，并按规格筛选排序。"""

    def __init__(
        self,
        items: WorkItemRepository,
        catalog: RepositoryCatalog,
        clock: Clock,
        tracking: TrackingRepository,
    ) -> None:
        self._items = items
        self._catalog = catalog
        self._clock = clock
        self._tracking = tracking

    def list(self, viewer: Viewer, query: MyPrQuery | None = None) -> Sequence[ItemCard]:
        wanted = query or MyPrQuery()
        now = self._clock.now()
        found = self._items.query(
            ItemFilter(kind=ItemKind.PULL_REQUEST, authors=viewer.all_accounts),
            parts=_LIST_PARTS,
        )
        cards = [
            card
            for item in found
            if isinstance(item, PullRequest)
            and _hidden(self._tracking.get(viewer.owner_id, item.ref), item) is wanted.only_hidden
            and (card := self._card(item, viewer, now)) is not None
            and _matches(card, wanted)
        ]
        cards.sort(key=_sort_key)
        return tuple(cards)

    def _card(self, pr: PullRequest, viewer: Viewer, now: datetime) -> ItemCard | None:
        if pr.summary.state is not ItemState.OPEN:
            return None
        blockers = pr.blockers(viewer, self._catalog.policy(pr.ref.repo), now)
        if not blockers:
            return None
        primary = blockers[0]
        stale_after = self._catalog.policy(pr.ref.repo).stale_review_after
        remind = primary.reason.code in _NEED_REVIEW and now - primary.since >= stale_after
        return ItemCard(
            ref=pr.ref,
            title=pr.summary.title,
            url=pr.summary.url,
            status=primary.reason.code,
            turn=primary.turn,
            reasons=tuple(blocker.reason for blocker in blockers),
            since=primary.since,
            updated_at=pr.summary.updated_at,
            is_draft=pr.summary.is_draft,
            head_sha=pr.summary.head_sha,
            needs_review_remind=remind,
        )


def _hidden(row: UserTracking, item: PullRequest) -> bool:
    if row.inbox_dismissed_at is None:
        return False
    # 草稿态隐藏在读取时判定：PR 转正后自动恢复。
    return not (row.inbox_dismissed_while_draft and not item.summary.is_draft)


def _matches(card: ItemCard, query: MyPrQuery) -> bool:
    if card.is_draft and not query.include_drafts:
        return False
    if query.scope is MyPrScope.NEEDS_ME and card.status not in _NEEDS_ME:
        return False
    if query.scope is MyPrScope.WAITING_OTHERS and card.status not in _WAITING_OTHERS:
        return False
    if query.action is None:
        return True
    return _matches_action(card, query.action)


def _matches_action(card: ItemCard, action: MyPrActionFilter) -> bool:
    codes = {reason.code for reason in card.reasons}
    if action is MyPrActionFilter.CODE_CHANGE:
        return bool(codes & _CODE_CHANGE)
    if action is MyPrActionFilter.REPLY_COMMENT:
        return "awaiting_reply" in codes
    if action is MyPrActionFilter.CI_FAILED:
        return "ci_failed" in codes
    if action is MyPrActionFilter.CONFLICT_OR_BEHIND:
        return bool(codes & {"conflict", "needs_update"})
    if action is MyPrActionFilter.PENDING_VERIFY:
        return card.status in _PENDING_VERIFY or bool(codes & _PENDING_VERIFY)
    if action is MyPrActionFilter.NEED_REVIEW:
        return card.status in _NEED_REVIEW
    if action is MyPrActionFilter.NEED_MERGE:
        return card.status == "mergeable"
    if action is MyPrActionFilter.NEED_REVIEW_REMIND:
        return card.needs_review_remind
    return False


def _sort_key(card: ItemCard) -> tuple[int, datetime]:
    if card.turn is Turn.ME and not card.is_draft:
        group = 0
    elif card.is_draft:
        group = 1
    else:
        group = 2
    return (group, card.since)
