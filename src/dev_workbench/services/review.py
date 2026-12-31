"""检视队列用例。完整筛选与页面由 B7 落地。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from dev_workbench.domain.ports import Clock, ItemFilter, TrackingRepository, WorkItemRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepositoryCatalog
from dev_workbench.domain.review_progress import ReviewProgress
from dev_workbench.domain.shared.enums import (
    CheckState,
    ItemKind,
    ItemState,
    Part,
    ReviewMark,
    Turn,
)
from dev_workbench.domain.shared.parts import ChangedFile
from dev_workbench.domain.viewer import Viewer
from dev_workbench.services.my_prs import ItemCard

_QUEUE_PARTS = frozenset({Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES})


@dataclass(frozen=True)
class ReviewRow:
    card: ItemCard
    matched_files: tuple[ChangedFile, ...]
    files_complete: bool
    checks: CheckState | None
    review_mark: ReviewMark | None = None
    large_change: bool = False


class ReviewService(Protocol):
    def queue(
        self, viewer: Viewer, only_mine: bool = True, include_drafts: bool = False
    ) -> Sequence[ReviewRow]: ...


class MemoryReviewService:
    """从缓存组装检视队列。完整状态表由 B5 补进 ReviewProgress。"""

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

    def queue(
        self, viewer: Viewer, only_mine: bool = True, include_drafts: bool = False
    ) -> Sequence[ReviewRow]:
        now = self._clock.now()
        found = self._items.query(
            ItemFilter(kind=ItemKind.PULL_REQUEST, states=frozenset({ItemState.OPEN})),
            parts=_QUEUE_PARTS,
        )
        rows: list[ReviewRow] = []
        for item in found:
            if not isinstance(item, PullRequest):
                continue
            if item.summary.is_draft and not include_drafts:
                continue
            row = self._row(item, viewer, now)
            if row is None:
                continue
            if only_mine and row.card.turn is not Turn.ME:
                continue
            rows.append(row)
        return tuple(rows)

    def _row(self, pr: PullRequest, viewer: Viewer, now: datetime) -> ReviewRow | None:
        tracking = self._tracking.get(viewer.owner_id, pr.ref)
        policy = self._catalog.policy(pr.ref.repo)
        progress = ReviewProgress.of(
            pr,
            viewer,
            tracking,
            policy,
            now,
            scopes=self._items.scopes_of(pr.ref),
        )
        if progress is None:
            return None
        files = pr.files
        file_count = 0 if files is None else len(files.files)
        return ReviewRow(
            card=ItemCard(
                ref=pr.ref,
                title=pr.summary.title,
                url=pr.summary.url,
                status=progress.status.value,
                turn=Turn.ME if progress.my_turn else Turn.NOBODY,
                reasons=(),
                since=progress.since,
                updated_at=pr.summary.updated_at,
                is_draft=pr.summary.is_draft,
                head_sha=pr.summary.head_sha,
            ),
            matched_files=progress.matched_files,
            files_complete=files is not None and files.complete,
            checks=None if pr.checks is None else pr.checks.state,
            review_mark=tracking.review_mark,
            large_change=file_count > policy.large_change_files,
        )
