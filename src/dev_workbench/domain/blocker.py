"""阻塞原因与规则。具体判定见 my-prs 规格的阻塞原因表。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import (
    UNKNOWN,
    ActivityKind,
    CheckState,
    Mergeable,
    ReviewKind,
    Turn,
)
from dev_workbench.domain.shared.parts import Thread, ThreadComment
from dev_workbench.domain.shared.values import Reason, require_utc
from dev_workbench.domain.viewer import Viewer

if TYPE_CHECKING:
    from dev_workbench.domain.pull_request import PullRequest


@dataclass(frozen=True)
class Blocker:
    reason: Reason
    turn: Turn
    since: datetime  # 该原因依据事件的时间，取法见 my-prs 规格的「停留天数」

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", require_utc(self.since, "blocker.since"))


class BlockerRule(Protocol):
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None: ...


def default_blocker_rules() -> tuple[BlockerRule, ...]:
    """按规格表顺序排列。"""
    return (
        DraftRule(),
        SyncingRule(),
        ConflictRule(),
        AwaitingReplyRule(),
        CiFailedRule(),
        NeedsUpdateRule(),
        NeedsCiTriggerRule(),
        WaitingChecksRule(),
        WaitingMaintainerRule(),
        WaitingReviewRule(),
        MergeableRule(),
        ManualCheckRule(),
    )


def parts_missing(pr: PullRequest) -> bool:
    return pr.checks is None or pr.reviews is None or pr.activities is None


def head_time(pr: PullRequest) -> datetime:
    return pr.summary.head_committed_at or pr.summary.updated_at


def _blocker(
    code: str,
    turn: Turn,
    since: datetime,
    *,
    evidence_url: str | None = None,
    params: dict[str, str | int] | None = None,
) -> Blocker:
    return Blocker(
        reason=Reason(code=code, params=params or {}, evidence_url=evidence_url),
        turn=turn,
        since=since,
    )


class DraftRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if not pr.summary.is_draft:
            return None
        return _blocker("draft", Turn.ME, head_time(pr), evidence_url=pr.summary.url)


class SyncingRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        missing = [
            name
            for name, part in (
                ("checks", pr.checks),
                ("reviews", pr.reviews),
                ("activities", pr.activities),
            )
            if part is None
        ]
        if not missing:
            return None
        return _blocker(
            "syncing",
            Turn.NOBODY,
            head_time(pr),
            evidence_url=pr.summary.url,
            params={"missing": ",".join(missing)},
        )


class ConflictRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr) or pr.checks is None:
            return None
        if pr.checks.mergeable != Mergeable.CONFLICT:
            return None
        return _blocker("conflict", Turn.ME, head_time(pr), evidence_url=pr.summary.url)


class AwaitingReplyRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr) or pr.reviews is None or pr.activities is None:
            return None
        event = _awaiting_reply_event(pr, viewer, policy)
        if event is None:
            return None
        at, url = event
        return _blocker("awaiting_reply", Turn.ME, at, evidence_url=url)


class CiFailedRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr) or pr.checks is None:
            return None
        if pr.checks.state != CheckState.FAILED:
            return None
        failed = pr.checks.failed[0] if pr.checks.failed else None
        since = pr.checks.terminal_changed_at or head_time(pr)
        params: dict[str, str | int] = {}
        url = pr.summary.url
        if failed is not None:
            params["check"] = failed.name
            url = failed.url or url
        return _blocker("ci_failed", Turn.ME, since, evidence_url=url, params=params)


class NeedsUpdateRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr) or pr.checks is None or not policy.require_up_to_date:
            return None
        if pr.checks.mergeable != Mergeable.BEHIND:
            return None
        return _blocker("needs_update", Turn.ME, head_time(pr), evidence_url=pr.summary.url)


class NeedsCiTriggerRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        command = policy.ci_trigger_command
        if command is None or pr.activities is None:
            return None
        after = head_time(pr)
        triggered = any(
            not policy.is_bot(activity.actor)
            and activity.kind == ActivityKind.COMMENT
            and command in activity.body
            and activity.at > after
            for activity in pr.activities.items
        )
        if triggered:
            return None
        pattern = policy.ci_prompt_pattern
        prompted = False
        if pattern is not None:
            compiled = re.compile(pattern)
            prompted = any(
                policy.is_bot(activity.actor)
                and compiled.search(activity.body) is not None
                and activity.at > after
                for activity in pr.activities.items
            )
        params: dict[str, str | int] = {"command": command}
        if prompted:
            params["prompted"] = 1
        return _blocker(
            "needs_ci_trigger",
            Turn.ME,
            after,
            evidence_url=pr.summary.url,
            params=params,
        )


class WaitingChecksRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr) or pr.checks is None:
            return None
        pending = pr.checks.state == CheckState.PENDING
        unknown = pr.checks.mergeable == UNKNOWN
        if not pending and not unknown:
            return None
        if pr.checks.state == CheckState.FAILED:
            return None
        return _blocker("waiting_checks", Turn.NOBODY, head_time(pr), evidence_url=pr.summary.url)


class WaitingMaintainerRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if not policy.maintainer_labels:
            return None
        labels = set(pr.summary.labels)
        hit = sorted(labels & set(policy.maintainer_labels))
        if not hit:
            return None
        return _blocker(
            "waiting_maintainer",
            Turn.MAINTAINER,
            head_time(pr),
            evidence_url=pr.summary.url,
            params={"label": hit[0]},
        )


class WaitingReviewRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr) or pr.reviews is None:
            return None
        if _approved_for_head(pr):
            return None
        return _blocker("waiting_review", Turn.REVIEWER, head_time(pr), evidence_url=pr.summary.url)


class MergeableRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr) or pr.checks is None:
            return None
        if pr.checks.mergeable != Mergeable.CLEAN:
            return None
        if pr.checks.state == CheckState.FAILED:
            return None
        return _blocker("mergeable", Turn.MAINTAINER, head_time(pr), evidence_url=pr.summary.url)


class ManualCheckRule:
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None:
        if parts_missing(pr):
            return None
        others = default_blocker_rules()[:-1]
        if any(rule.evaluate(pr, viewer, policy, now) is not None for rule in others):
            return None
        return _blocker("manual_check", Turn.ME, head_time(pr), evidence_url=pr.summary.url)


def _approved_for_head(pr: PullRequest) -> bool:
    reviews = pr.reviews
    if reviews is None:
        return False
    head = pr.summary.head_sha
    for review in reviews.reviews:
        if review.kind != ReviewKind.APPROVED:
            continue
        if head is None or review.commit_sha is None or review.commit_sha == head:
            return True
    return False


def _awaiting_reply_event(
    pr: PullRequest, viewer: Viewer, policy: RepoPolicy
) -> tuple[datetime, str | None] | None:
    if pr.activities is None or pr.reviews is None:
        return None
    last_mine = _last_my_activity(pr, viewer)
    latest = _later_comments(None, pr, viewer, policy, last_mine)
    latest = _later_reviews(latest, pr, viewer, policy, last_mine)
    return _later_threads(latest, pr, viewer, policy, last_mine)


def _later_comments(
    current: tuple[datetime, str | None] | None,
    pr: PullRequest,
    viewer: Viewer,
    policy: RepoPolicy,
    last_mine: datetime,
) -> tuple[datetime, str | None] | None:
    if pr.activities is None:
        return current
    latest = current
    for activity in pr.activities.items:
        if activity.kind != ActivityKind.COMMENT:
            continue
        if policy.is_bot(activity.actor) or viewer.owns(activity.actor):
            continue
        if activity.at > last_mine:
            latest = _later(latest, activity.at, activity.url)
    return latest


def _later_reviews(
    current: tuple[datetime, str | None] | None,
    pr: PullRequest,
    viewer: Viewer,
    policy: RepoPolicy,
    last_mine: datetime,
) -> tuple[datetime, str | None] | None:
    if pr.reviews is None:
        return current
    latest = current
    for review in pr.reviews.reviews:
        if policy.is_bot(review.author) or viewer.owns(review.author):
            continue
        if review.submitted_at > last_mine:
            latest = _later(latest, review.submitted_at, review.url)
    return latest


def _later_threads(
    current: tuple[datetime, str | None] | None,
    pr: PullRequest,
    viewer: Viewer,
    policy: RepoPolicy,
    last_mine: datetime,
) -> tuple[datetime, str | None] | None:
    if pr.reviews is None:
        return current
    latest = current
    for thread in pr.reviews.threads:
        latest = _later_thread(latest, thread, viewer, policy)
        for comment in thread.comments:
            if policy.is_bot(comment.author) or viewer.owns(comment.author):
                continue
            if comment.at > last_mine:
                latest = _later(latest, comment.at, comment.url)
    return latest


def _later_thread(
    current: tuple[datetime, str | None] | None,
    thread: Thread,
    viewer: Viewer,
    policy: RepoPolicy,
) -> tuple[datetime, str | None] | None:
    if thread.resolved or not thread.comments:
        return current
    starter = thread.comments[0]
    if viewer.owns(starter.author):
        return current
    last_human = _last_human_comment(thread.comments, policy)
    if last_human is None or viewer.owns(last_human.author):
        return current
    return _later(current, last_human.at, last_human.url or thread.url)


def _last_human_comment(
    comments: tuple[ThreadComment, ...], policy: RepoPolicy
) -> ThreadComment | None:
    humans = [comment for comment in comments if not policy.is_bot(comment.author)]
    if not humans:
        return None
    return humans[-1]


def _last_my_activity(pr: PullRequest, viewer: Viewer) -> datetime:
    times = [pr.summary.created_at]
    if pr.activities is not None:
        times.extend(activity.at for activity in pr.activities.items if viewer.owns(activity.actor))
    if pr.reviews is not None:
        times.extend(
            review.submitted_at for review in pr.reviews.reviews if viewer.owns(review.author)
        )
        times.extend(
            comment.at
            for thread in pr.reviews.threads
            for comment in thread.comments
            if viewer.owns(comment.author)
        )
    return max(times)


def _later(
    current: tuple[datetime, str | None] | None, at: datetime, url: str | None
) -> tuple[datetime, str | None]:
    if current is None or at >= current[0]:
        return at, url
    return current
