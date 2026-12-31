"""检视进度。完整状态判定表由 B5 补齐。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import ItemState, ReviewStatus, ScopeName
from dev_workbench.domain.shared.parts import ChangedFile
from dev_workbench.domain.shared.values import CommitSha, require_utc
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer


@dataclass(frozen=True)
class ReviewProgress:
    """一次检视队列展示用的进度。缺块时保持上次状态并标为同步中。"""

    status: ReviewStatus
    my_turn: bool
    since: datetime
    last_reviewed_sha: CommitSha | None = None
    matched_files: tuple[ChangedFile, ...] = ()
    possible_match: bool = False
    syncing: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", require_utc(self.since, "review_progress.since"))
        object.__setattr__(self, "matched_files", tuple(self.matched_files))

    @classmethod
    def of(
        cls,
        pr: PullRequest,
        viewer: Viewer,
        tracking: UserTracking,
        policy: RepoPolicy,
        now: datetime,
        *,
        previous: ReviewProgress | None = None,
        scopes: frozenset[ScopeName] = frozenset(),
    ) -> ReviewProgress | None:
        """不在队列中时返回 None。reviews 或 files 未获取时用 previous 保持上次状态。"""
        _ = policy  # B5 用仓库策略做机器人过滤和大改动判断。
        moment = require_utc(now, "review_progress.now")
        matched, possible = _path_match(pr, viewer)
        last_sha = tracking.marked_sha
        if previous is not None and previous.last_reviewed_sha is not None:
            last_sha = previous.last_reviewed_sha
        if pr.summary.state is not ItemState.OPEN:
            return cls(
                status=ReviewStatus.CLOSED,
                my_turn=False,
                since=pr.summary.closed_at or moment,
                last_reviewed_sha=last_sha,
                matched_files=matched,
                possible_match=possible,
            )
        if tracking.review_dismissed_at is not None:
            return cls(
                status=ReviewStatus.IGNORED,
                my_turn=False,
                since=tracking.review_dismissed_at,
                last_reviewed_sha=last_sha,
                matched_files=matched,
                possible_match=possible,
            )
        missing = pr.reviews is None or pr.files is None
        if missing:
            return _keep_previous(previous, matched, possible, pr, viewer, tracking, scopes, moment)
        if viewer.owns(pr.summary.author) or not _entered(pr, viewer, tracking, scopes, matched):
            return None
        # 完整状态表留给 B5；块齐全时先给出未检视，供队列假实现使用。
        return cls(
            status=ReviewStatus.UNREVIEWED,
            my_turn=True,
            since=pr.summary.updated_at,
            last_reviewed_sha=last_sha,
            matched_files=matched,
            possible_match=possible,
        )


def _path_match(pr: PullRequest, viewer: Viewer) -> tuple[tuple[ChangedFile, ...], bool]:
    if pr.files is None:
        return (), True
    matched = viewer.matched_paths(pr.ref.repo, pr.files)
    possible = (not pr.files.complete) and not matched
    return matched, possible


def _entered(
    pr: PullRequest,
    viewer: Viewer,
    tracking: UserTracking,
    scopes: frozenset[ScopeName],
    matched: tuple[ChangedFile, ...],
) -> bool:
    if tracking.review_pinned or matched:
        return True
    if pr.reviews is not None and any(viewer.owns(account) for account in pr.reviews.requested):
        return True
    return pr.files is None and ScopeName.PATH_SCAN in scopes


def _keep_previous(
    previous: ReviewProgress | None,
    matched: tuple[ChangedFile, ...],
    possible: bool,
    pr: PullRequest,
    viewer: Viewer,
    tracking: UserTracking,
    scopes: frozenset[ScopeName],
    moment: datetime,
) -> ReviewProgress | None:
    if previous is not None:
        return replace(
            previous,
            matched_files=matched or previous.matched_files,
            possible_match=possible or previous.possible_match,
            syncing=True,
        )
    if viewer.owns(pr.summary.author):
        return None
    if not _entered(pr, viewer, tracking, scopes, matched) and not (
        tracking.review_mark is not None or tracking.review_pinned
    ):
        return None
    # 没有上次状态时仍不得把缺块判为未检视。
    status = ReviewStatus.PARTIAL
    my_turn = True
    if tracking.review_mark is not None:
        status = ReviewStatus(tracking.review_mark.value)
        my_turn = tracking.review_mark.value == "partial"
    return ReviewProgress(
        status=status,
        my_turn=my_turn,
        since=tracking.marked_at or moment,
        last_reviewed_sha=tracking.marked_sha,
        matched_files=matched,
        possible_match=possible or pr.files is None,
        syncing=True,
    )
