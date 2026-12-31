"""检视进度。状态表从上到下匹配，取第一条。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import (
    ActivityKind,
    ItemState,
    ReviewKind,
    ReviewMark,
    ReviewStatus,
    ScopeName,
)
from dev_workbench.domain.shared.parts import ChangedFile, Review
from dev_workbench.domain.shared.values import Account, CommitSha, require_utc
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
        moment = require_utc(now, "review_progress.now")
        matched, possible = _path_match(pr, viewer)
        last = _last_look(pr, viewer, tracking, policy)
        last_sha = None if last is None else last.sha
        if last_sha is None and previous is not None:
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
        if _paths_no_longer_need_me(pr, viewer, tracking, matched):
            return cls(
                status=ReviewStatus.IGNORED,
                my_turn=False,
                since=pr.summary.updated_at,
                last_reviewed_sha=last_sha,
                matched_files=matched,
                possible_match=possible,
            )
        status, my_turn, since = _status(pr, viewer, tracking, policy, last, moment)
        return cls(
            status=status,
            my_turn=my_turn,
            since=since,
            last_reviewed_sha=last_sha if last_sha is not None else tracking.marked_sha,
            matched_files=matched,
            possible_match=possible,
        )


@dataclass(frozen=True)
class _Look:
    at: datetime
    sha: CommitSha | None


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
    return ScopeName.PATH_SCAN in scopes


def _paths_no_longer_need_me(
    pr: PullRequest,
    viewer: Viewer,
    tracking: UserTracking,
    matched: tuple[ChangedFile, ...],
) -> bool:
    if matched or tracking.review_pinned:
        return False
    files = pr.files
    if files is None or not files.complete:
        return False
    reviews = pr.reviews
    if reviews is None:
        return False
    return not any(viewer.owns(account) for account in reviews.requested)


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
    # 没有上次状态时仍不得把缺块判为未检视或不用我看。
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


def _status(
    pr: PullRequest,
    viewer: Viewer,
    tracking: UserTracking,
    policy: RepoPolicy,
    last: _Look | None,
    moment: datetime,
) -> tuple[ReviewStatus, bool, datetime]:
    if last is None:
        return ReviewStatus.UNREVIEWED, True, pr.summary.updated_at
    if _needs_rereview(pr, last):
        return ReviewStatus.NEEDS_REREVIEW, True, pr.summary.head_committed_at or moment
    reply_at = _new_reply_at(pr, viewer, policy, last.at)
    if reply_at is not None:
        return ReviewStatus.NEW_REPLY, True, reply_at
    latest = _latest_my_review(pr, viewer, policy)
    head = pr.summary.head_sha
    if latest is not None and latest.kind is ReviewKind.APPROVED and _same_head(latest, head):
        return ReviewStatus.APPROVED, False, latest.submitted_at
    if _waiting_author(pr, viewer, policy, tracking, head):
        return ReviewStatus.WAITING_AUTHOR, False, last.at
    if tracking.review_mark is ReviewMark.DONE and tracking.marked_sha == head:
        return ReviewStatus.DONE, False, tracking.marked_at or last.at
    return ReviewStatus.PARTIAL, True, last.at


def _last_look(
    pr: PullRequest, viewer: Viewer, tracking: UserTracking, policy: RepoPolicy
) -> _Look | None:
    found = _looks_from_reviews(pr, viewer, policy)
    found = _later_all(found, _looks_from_activities(pr, viewer, policy))
    if tracking.review_mark is not None and tracking.marked_at is not None:
        found = _later(found, _Look(tracking.marked_at, tracking.marked_sha))
    return found


def _looks_from_reviews(pr: PullRequest, viewer: Viewer, policy: RepoPolicy) -> _Look | None:
    reviews = pr.reviews
    if reviews is None:
        return None
    found: _Look | None = None
    for review in reviews.reviews:
        if _mine(review.author, viewer, policy):
            found = _later(found, _Look(review.submitted_at, review.commit_sha))
    for thread in reviews.threads:
        for comment in thread.comments:
            if _mine(comment.author, viewer, policy):
                found = _later(found, _Look(comment.at, None))
    return found


def _looks_from_activities(pr: PullRequest, viewer: Viewer, policy: RepoPolicy) -> _Look | None:
    if pr.activities is None:
        return None
    found: _Look | None = None
    for activity in pr.activities.items:
        if activity.kind is ActivityKind.COMMENT and _mine(activity.actor, viewer, policy):
            found = _later(found, _Look(activity.at, activity.commit_sha))
    return found


def _later_all(current: _Look | None, candidate: _Look | None) -> _Look | None:
    if candidate is None:
        return current
    return _later(current, candidate)


def _needs_rereview(pr: PullRequest, last: _Look) -> bool:
    head = pr.summary.head_sha
    if last.sha is not None:
        return head is not None and head != last.sha
    if pr.summary.head_committed_at is not None and pr.summary.head_committed_at > last.at:
        return True
    if pr.activities is None:
        return False
    return any(
        activity.kind is ActivityKind.PUSH and activity.at > last.at
        for activity in pr.activities.items
    )


def _new_reply_at(
    pr: PullRequest, viewer: Viewer, policy: RepoPolicy, since: datetime
) -> datetime | None:
    found: datetime | None = None
    reviews = pr.reviews
    if reviews is not None:
        for thread in reviews.threads:
            if not any(_mine(comment.author, viewer, policy) for comment in thread.comments):
                continue
            for comment in thread.comments:
                if comment.at > since and not _mine(comment.author, viewer, policy):
                    if policy.is_bot(comment.author):
                        continue
                    found = comment.at if found is None or comment.at > found else found
        mention = pr.last_mention(viewer, policy)
        if mention is not None and mention.at > since:
            found = mention.at if found is None or mention.at > found else found
    return found


def _latest_my_review(pr: PullRequest, viewer: Viewer, policy: RepoPolicy) -> Review | None:
    reviews = pr.reviews
    if reviews is None:
        return None
    found: Review | None = None
    for review in reviews.reviews:
        if not _mine(review.author, viewer, policy):
            continue
        if found is None or review.submitted_at >= found.submitted_at:
            found = review
    return found


def _waiting_author(
    pr: PullRequest,
    viewer: Viewer,
    policy: RepoPolicy,
    tracking: UserTracking,
    head: CommitSha | None,
) -> bool:
    latest = _latest_my_review(pr, viewer, policy)
    if (
        latest is not None
        and latest.kind is ReviewKind.CHANGES_REQUESTED
        and _same_head(latest, head)
    ):
        return True
    reviews = pr.reviews
    if reviews is not None:
        for thread in reviews.threads:
            if thread.resolved:
                continue
            if any(_mine(comment.author, viewer, policy) for comment in thread.comments):
                return True
    return tracking.review_mark is ReviewMark.WAITING_AUTHOR and tracking.marked_sha == head


def _same_head(review: Review, head: CommitSha | None) -> bool:
    if review.commit_sha is None or head is None:
        return True
    return review.commit_sha == head


def _mine(account: Account | None, viewer: Viewer, policy: RepoPolicy) -> bool:
    return viewer.owns(account) and not policy.is_bot(account)


def _later(current: _Look | None, candidate: _Look) -> _Look:
    if current is None or candidate.at >= current.at:
        return candidate
    return current
