from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from dev_workbench.domain.ports import ItemFilter, WorkItemRepository
from dev_workbench.domain.shared.enums import ItemKind, Turn
from dev_workbench.domain.shared.values import CommitSha, ItemRef, Reason, require_utc
from dev_workbench.domain.viewer import Viewer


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

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", require_utc(self.since, "card.since"))
        object.__setattr__(self, "updated_at", require_utc(self.updated_at, "card.updated_at"))


class MyPullRequestsService(Protocol):
    def list(self, viewer: Viewer, query: MyPrQuery | None = None) -> Sequence[ItemCard]: ...


class FakeMyPullRequestsService:
    def __init__(self, items: WorkItemRepository) -> None:
        self._items = items

    def list(self, viewer: Viewer, query: MyPrQuery | None = None) -> Sequence[ItemCard]:
        wanted = query or MyPrQuery()
        found = self._items.query(
            ItemFilter(kind=ItemKind.PULL_REQUEST, authors=viewer.all_accounts)
        )
        cards: list[ItemCard] = []
        for item in found:
            if item.summary.is_draft and not wanted.include_drafts:
                continue
            status = "draft" if item.summary.is_draft else "syncing"
            cards.append(
                ItemCard(
                    ref=item.ref,
                    title=item.summary.title,
                    url=item.summary.url,
                    status=status,
                    turn=Turn.ME if item.summary.is_draft else Turn.NOBODY,
                    reasons=(),
                    since=item.summary.updated_at,
                    updated_at=item.summary.updated_at,
                    is_draft=item.summary.is_draft,
                    head_sha=item.summary.head_sha,
                )
            )
        return tuple(cards)
