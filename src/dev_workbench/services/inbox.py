"""收件箱来源与聚合。同一条目只出现一次，放在最靠前的分组。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from dev_workbench.domain.ports import Clock, ItemFilter, TrackingRepository, WorkItemRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.relevance import (
    RelevanceContext,
    RelevanceSignal,
    default_relevance_signals,
)
from dev_workbench.domain.repo_policy import RepoPolicy, RepositoryCatalog
from dev_workbench.domain.shared.enums import ActivityKind, ItemState, Part, Turn
from dev_workbench.domain.shared.values import ItemRef, Reason, RepoRef
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer
from dev_workbench.domain.work_item import WorkItem
from dev_workbench.services.my_prs import ItemCard, MyPullRequestsService
from dev_workbench.services.review import ReviewService

_OPEN_PARTS = frozenset({Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES, Part.LINKS})


class InboxGroup(StrEnum):
    REPLY = "reply"
    MY_PRS = "my_prs"
    REVIEW = "review"
    WATCH = "watch"


_GROUP_RANK = {
    InboxGroup.REPLY: 0,
    InboxGroup.MY_PRS: 1,
    InboxGroup.REVIEW: 2,
    InboxGroup.WATCH: 3,
}


@dataclass(frozen=True)
class InboxEntry:
    group: InboxGroup
    card: ItemCard


class InboxSource(Protocol):
    def entries(self, viewer: Viewer, now: datetime) -> Sequence[InboxEntry]: ...


class InboxService(Protocol):
    def inbox(self, viewer: Viewer, only_hidden: bool = False) -> Sequence[InboxEntry]: ...


class LocalInboxService:
    """合并各来源，按分组优先级去重，并按个人跟踪状态过滤。"""

    def __init__(
        self,
        sources: Sequence[InboxSource],
        items: WorkItemRepository,
        tracking: TrackingRepository,
        catalog: RepositoryCatalog,
        clock: Clock,
    ) -> None:
        self._sources = tuple(sources)
        self._items = items
        self._tracking = tracking
        self._catalog = catalog
        self._clock = clock

    def inbox(self, viewer: Viewer, only_hidden: bool = False) -> Sequence[InboxEntry]:
        now = self._clock.now()
        merged = _merge(entry for source in self._sources for entry in source.entries(viewer, now))
        kept = [
            entry
            for entry in merged
            if _keep(entry, viewer, now, only_hidden, self._items, self._tracking, self._catalog)
        ]
        kept.sort(key=_entry_key)
        return tuple(kept)


class ReplyInboxSource:
    """他人 @ 我、回复我参与的线程，或在我创建的条目下评论后我尚未回应。"""

    def __init__(self, items: WorkItemRepository, catalog: RepositoryCatalog) -> None:
        self._items = items
        self._catalog = catalog

    def entries(self, viewer: Viewer, now: datetime) -> Sequence[InboxEntry]:
        del now
        found: list[InboxEntry] = []
        for item in self._items.query(_open_filter(), parts=_OPEN_PARTS):
            reason = _reply_reason(item, viewer, self._catalog.policy(item.ref.repo))
            if reason is not None:
                found.append(InboxEntry(InboxGroup.REPLY, _card(item, reason)))
        return tuple(found)


class MyPrInboxSource:
    """轮到我的开放 PR。"""

    def __init__(self, my_prs: MyPullRequestsService) -> None:
        self._my_prs = my_prs

    def entries(self, viewer: Viewer, now: datetime) -> Sequence[InboxEntry]:
        del now
        return tuple(
            InboxEntry(InboxGroup.MY_PRS, card)
            for card in self._my_prs.list(viewer)
            if card.turn is Turn.ME
        )


class ReviewInboxSource:
    """轮到我检视的开放 PR。"""

    def __init__(self, review: ReviewService) -> None:
        self._review = review

    def entries(self, viewer: Viewer, now: datetime) -> Sequence[InboxEntry]:
        del now
        return tuple(InboxEntry(InboxGroup.REVIEW, row.card) for row in self._review.queue(viewer))


class WatchInboxSource:
    """其他相关条目，以及指派给我的条目。"""

    def __init__(
        self,
        items: WorkItemRepository,
        tracking: TrackingRepository,
        catalog: RepositoryCatalog,
        signals: Sequence[RelevanceSignal] | None = None,
    ) -> None:
        self._items = items
        self._tracking = tracking
        self._catalog = catalog
        self._signals = tuple(signals) if signals is not None else default_relevance_signals()

    def entries(self, viewer: Viewer, now: datetime) -> Sequence[InboxEntry]:
        del now
        ctx = _relevance_context(viewer, self._items, self._tracking, self._catalog)
        found: list[InboxEntry] = []
        for item in self._items.query(_open_filter(), parts=_OPEN_PARTS):
            reasons = [
                reason
                for signal in self._signals
                if (reason := signal.match(item, viewer, ctx)) is not None
            ]
            if any(viewer.owns(account) for account in item.summary.assignees):
                reasons.append(Reason("assigned"))
            if reasons:
                found.append(InboxEntry(InboxGroup.WATCH, _card(item, reasons[0], tuple(reasons))))
        return tuple(found)


def default_inbox_sources(
    items: WorkItemRepository,
    tracking: TrackingRepository,
    catalog: RepositoryCatalog,
    my_prs: MyPullRequestsService,
    review: ReviewService,
) -> tuple[InboxSource, ...]:
    return (
        ReplyInboxSource(items, catalog),
        MyPrInboxSource(my_prs),
        ReviewInboxSource(review),
        WatchInboxSource(items, tracking, catalog),
    )


def _open_filter() -> ItemFilter:
    return ItemFilter(states=frozenset({ItemState.OPEN}))


def _merge(entries: Iterable[InboxEntry]) -> list[InboxEntry]:
    kept: dict[ItemRef, InboxEntry] = {}
    for entry in entries:
        current = kept.get(entry.card.ref)
        kept[entry.card.ref] = entry if current is None else _prefer(current, entry)
    return list(kept.values())


def _prefer(left: InboxEntry, right: InboxEntry) -> InboxEntry:
    first, second = (left, right) if _rank(left) <= _rank(right) else (right, left)
    reasons = _unique_reasons(
        (*first.card.reasons, Reason(second.group.value), *second.card.reasons)
    )
    return InboxEntry(first.group, replace(first.card, reasons=reasons))


def _rank(entry: InboxEntry) -> int:
    return _GROUP_RANK[entry.group]


def _unique_reasons(reasons: tuple[Reason, ...]) -> tuple[Reason, ...]:
    seen: set[str] = set()
    kept: list[Reason] = []
    for reason in reasons:
        if reason.code in seen:
            continue
        seen.add(reason.code)
        kept.append(reason)
    return tuple(kept)


def _keep(
    entry: InboxEntry,
    viewer: Viewer,
    now: datetime,
    only_hidden: bool,
    items: WorkItemRepository,
    tracking: TrackingRepository,
    catalog: RepositoryCatalog,
) -> bool:
    item = items.get(entry.card.ref, parts=_OPEN_PARTS)
    if item is None:
        return False
    row = tracking.get(viewer.owner_id, entry.card.ref)
    policy = catalog.policy(entry.card.ref.repo)
    if only_hidden:
        return _hidden(row, item, viewer, policy, now)
    return row.is_visible(item, viewer, policy, now)


def _hidden(
    row: UserTracking,
    item: WorkItem,
    viewer: Viewer,
    policy: RepoPolicy,
    now: datetime,
) -> bool:
    dismissed = row.inbox_dismissed_at is not None and not (
        row.inbox_dismissed_while_draft
        and isinstance(item, PullRequest)
        and not item.summary.is_draft
    )
    if dismissed and _mentioned_after(item, viewer, policy, row.inbox_dismissed_at):
        dismissed = False
    snoozed = row.snooze is not None and not _snooze_over(row, item, viewer, policy, now)
    return dismissed or snoozed


def _mentioned_after(
    item: WorkItem, viewer: Viewer, policy: RepoPolicy, since: datetime | None
) -> bool:
    if since is None:
        return False
    mention = item.last_mention(viewer, policy)
    return mention is not None and mention.at > since


def _snooze_over(
    row: UserTracking, item: WorkItem, viewer: Viewer, policy: RepoPolicy, now: datetime
) -> bool:
    snooze = row.snooze
    if snooze is None:
        return True
    if snooze.until is not None and now >= snooze.until:
        return True
    if _mentioned_after(item, viewer, policy, snooze.since):
        return True
    activity = item.last_human_activity(policy)
    if activity is not None and activity.at > snooze.since:
        return True
    return (
        isinstance(item, PullRequest)
        and item.summary.head_committed_at is not None
        and item.summary.head_committed_at > snooze.since
    )


def _reply_reason(item: WorkItem, viewer: Viewer, policy: RepoPolicy) -> Reason | None:
    if item.last_mention(viewer, policy) is not None:
        return Reason("mentioned")
    if isinstance(item, PullRequest) and _thread_awaits_me(item, viewer, policy):
        return Reason("thread_reply")
    if viewer.owns(item.summary.author) and _awaits_my_reply(item, viewer, policy):
        return Reason("awaiting_reply")
    return None


def _thread_awaits_me(item: PullRequest, viewer: Viewer, policy: RepoPolicy) -> bool:
    if item.reviews is None:
        return False
    for thread in item.reviews.threads:
        if thread.resolved or not thread.comments:
            continue
        involved = any(viewer.owns(comment.author) for comment in thread.comments)
        last = thread.comments[-1]
        if involved and not policy.is_bot(last.author) and not viewer.owns(last.author):
            return True
    return False


def _awaits_my_reply(item: WorkItem, viewer: Viewer, policy: RepoPolicy) -> bool:
    if item.activities is None:
        return False
    last_mine = None
    last_other = None
    for activity in item.activities.items:
        if activity.kind is not ActivityKind.COMMENT or policy.is_bot(activity.actor):
            continue
        if viewer.owns(activity.actor):
            last_mine = activity.at
        else:
            last_other = activity.at
    return last_other is not None and (last_mine is None or last_other > last_mine)


def _card(item: WorkItem, primary: Reason, reasons: tuple[Reason, ...] | None = None) -> ItemCard:
    return ItemCard(
        ref=item.ref,
        title=item.summary.title,
        url=item.summary.url,
        status=primary.code,
        turn=Turn.NOBODY,
        reasons=reasons or (primary,),
        since=item.summary.updated_at,
        updated_at=item.summary.updated_at,
        is_draft=item.summary.is_draft,
        head_sha=item.summary.head_sha,
    )


def _relevance_context(
    viewer: Viewer,
    items: WorkItemRepository,
    tracking: TrackingRepository,
    catalog: RepositoryCatalog,
) -> RelevanceContext:
    mine = items.query(_open_filter(), parts=_OPEN_PARTS)
    my_items = frozenset(item.ref for item in mine if viewer.owns(item.summary.author))
    my_open_pr_files: dict[ItemRef, frozenset[str]] = {}
    union: dict[RepoRef, frozenset[str]] = {}
    for item in mine:
        if not isinstance(item, PullRequest) or not viewer.owns(item.summary.author):
            continue
        paths = frozenset() if item.files is None else frozenset(f.path for f in item.files.files)
        my_open_pr_files[item.ref] = paths
        union[item.ref.repo] = union.get(item.ref.repo, frozenset()) | paths
    followed = frozenset(ref for ref, row in tracking.all(viewer.owner_id).items() if row.followed)
    return RelevanceContext(
        my_items=my_items,
        my_open_files=union,
        followed=followed,
        catalog=catalog,
        my_open_pr_files=my_open_pr_files,
    )


def _entry_key(entry: InboxEntry) -> tuple[int, int, datetime]:
    draft = 1 if entry.group is InboxGroup.MY_PRS and entry.card.is_draft else 0
    return (_rank(entry), draft, entry.card.since)
