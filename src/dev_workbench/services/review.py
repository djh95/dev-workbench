"""检视队列用例：筛选、大改动标记与本地检视标记。"""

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
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import ChangedFile
from dev_workbench.domain.shared.values import ItemRef, RepoRef
from dev_workbench.domain.viewer import Viewer
from dev_workbench.services.my_prs import ItemCard
from dev_workbench.services.tracking import MemoryTrackingService, TrackingService

_QUEUE_PARTS = frozenset({Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES})
_MARKS = {mark.value: mark for mark in ReviewMark}


@dataclass(frozen=True)
class ReviewRow:
    card: ItemCard
    matched_files: tuple[ChangedFile, ...]
    files_complete: bool
    checks: CheckState | None
    review_mark: ReviewMark | None = None
    large_change: bool = False
    change_lines: int = 0
    syncing: bool = False
    possible_match: bool = False
    review_pinned: bool = False
    last_reviewed_sha: str | None = None


class ReviewService(Protocol):
    def queue(
        self, viewer: Viewer, only_mine: bool = True, include_drafts: bool = False
    ) -> Sequence[ReviewRow]: ...

    def mark_review(
        self,
        viewer: Viewer,
        *,
        forge: str,
        owner: str,
        name: str,
        number: int,
        mark: str,
    ) -> str: ...

    def dismiss_review(
        self, viewer: Viewer, *, forge: str, owner: str, name: str, number: int
    ) -> str: ...

    def restore_review(
        self, viewer: Viewer, *, forge: str, owner: str, name: str, number: int
    ) -> str: ...

    def pin_review(
        self,
        viewer: Viewer,
        *,
        forge: str,
        owner: str,
        name: str,
        number: int,
        on: bool,
    ) -> str: ...


class MemoryReviewService:
    """从缓存组装检视队列，并把本地标记交给 TrackingService。"""

    def __init__(
        self,
        items: WorkItemRepository,
        tracking: TrackingRepository,
        catalog: RepositoryCatalog,
        clock: Clock,
        tracking_service: TrackingService | None = None,
    ) -> None:
        self._items = items
        self._tracking = tracking
        self._catalog = catalog
        self._clock = clock
        self._marks = tracking_service or MemoryTrackingService(tracking, items, clock)
        self._previous: dict[tuple[str, ItemRef], ReviewProgress] = {}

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

    def mark_review(
        self,
        viewer: Viewer,
        *,
        forge: str,
        owner: str,
        name: str,
        number: int,
        mark: str,
    ) -> str:
        chosen = _MARKS.get(mark)
        if chosen is None:
            raise InvalidInputError(f"unknown review mark: {mark}")
        token = self._marks.mark_review(viewer, _item_ref(forge, owner, name, number), chosen)
        return token.value

    def dismiss_review(
        self, viewer: Viewer, *, forge: str, owner: str, name: str, number: int
    ) -> str:
        return self._marks.dismiss_review(viewer, _item_ref(forge, owner, name, number)).value

    def restore_review(
        self, viewer: Viewer, *, forge: str, owner: str, name: str, number: int
    ) -> str:
        return self._marks.restore_review(viewer, _item_ref(forge, owner, name, number)).value

    def pin_review(
        self,
        viewer: Viewer,
        *,
        forge: str,
        owner: str,
        name: str,
        number: int,
        on: bool,
    ) -> str:
        return self._marks.pin_review(viewer, _item_ref(forge, owner, name, number), on).value

    def _row(self, pr: PullRequest, viewer: Viewer, now: datetime) -> ReviewRow | None:
        tracking = self._tracking.get(viewer.owner_id, pr.ref)
        policy = self._catalog.policy(pr.ref.repo)
        key = (viewer.owner_id, pr.ref)
        progress = ReviewProgress.of(
            pr,
            viewer,
            tracking,
            policy,
            now,
            previous=self._previous.get(key),
            scopes=self._items.scopes_of(pr.ref),
        )
        if progress is None:
            self._previous.pop(key, None)
            return None
        self._previous[key] = progress
        files = pr.files
        file_count = 0 if files is None else len(files.files)
        change_lines = 0 if files is None else sum(f.additions + f.deletions for f in files.files)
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
            change_lines=change_lines,
            syncing=progress.syncing,
            possible_match=progress.possible_match,
            review_pinned=tracking.review_pinned,
            last_reviewed_sha=(
                None if progress.last_reviewed_sha is None else progress.last_reviewed_sha.value
            ),
        )


def _item_ref(forge: str, owner: str, name: str, number: int) -> ItemRef:
    return ItemRef(
        repo=RepoRef(forge=forge, owner=owner, name=name),
        kind=ItemKind.PULL_REQUEST,
        number=number,
    )
