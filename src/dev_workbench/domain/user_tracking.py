"""个人跟踪状态。收件箱忽略与检视忽略、关注与手动入队彼此独立。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import ReviewMark
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import CommitSha, ItemRef, optional_utc, require_utc
from dev_workbench.domain.viewer import Viewer
from dev_workbench.domain.work_item import WorkItem


@dataclass(frozen=True)
class Snooze:
    """延后。until 为 None 表示等到有新动静。"""

    until: datetime | None
    since: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "until", optional_utc(self.until, "snooze.until"))
        object.__setattr__(self, "since", require_utc(self.since, "snooze.since"))


@dataclass(frozen=True)
class UserTracking:
    """个人状态。时间字段创建时归一为 UTC。"""

    owner_id: str
    ref: ItemRef
    seen_at: datetime | None = None
    snooze: Snooze | None = None
    inbox_dismissed_at: datetime | None = None
    inbox_dismissed_while_draft: bool = False
    review_dismissed_at: datetime | None = None
    followed: bool = False
    review_pinned: bool = False
    review_mark: ReviewMark | None = None
    marked_sha: CommitSha | None = None
    marked_at: datetime | None = None
    false_positives: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.owner_id or self.owner_id.strip() != self.owner_id:
            raise InvalidInputError(f"invalid owner_id: {self.owner_id!r}")
        object.__setattr__(self, "seen_at", optional_utc(self.seen_at, "tracking.seen_at"))
        object.__setattr__(
            self,
            "inbox_dismissed_at",
            optional_utc(self.inbox_dismissed_at, "tracking.inbox_dismissed_at"),
        )
        object.__setattr__(
            self,
            "review_dismissed_at",
            optional_utc(self.review_dismissed_at, "tracking.review_dismissed_at"),
        )
        object.__setattr__(self, "marked_at", optional_utc(self.marked_at, "tracking.marked_at"))
        object.__setattr__(self, "false_positives", tuple(self.false_positives))

    def mark_seen(self, at: datetime) -> UserTracking:
        return replace(self, seen_at=require_utc(at, "tracking.mark_seen"))

    def snooze_until(self, until: datetime | None, since: datetime) -> UserTracking:
        return replace(self, snooze=Snooze(until=until, since=since))

    def dismiss_inbox(
        self,
        at: datetime,
        irrelevant_signals: Sequence[str] = (),
        *,
        while_draft: bool = False,
    ) -> UserTracking:
        moment = require_utc(at, "tracking.dismiss_inbox")
        signals = tuple(dict.fromkeys((*self.false_positives, *irrelevant_signals)))
        return replace(
            self,
            inbox_dismissed_at=moment,
            inbox_dismissed_while_draft=while_draft,
            false_positives=signals,
        )

    def restore_inbox(self) -> UserTracking:
        """手动恢复被隐藏、忽略或延后的条目。"""
        return replace(
            self,
            snooze=None,
            inbox_dismissed_at=None,
            inbox_dismissed_while_draft=False,
        )

    def dismiss_review(self, at: datetime) -> UserTracking:
        return replace(self, review_dismissed_at=require_utc(at, "tracking.dismiss_review"))

    def restore_review(self) -> UserTracking:
        """手动恢复在检视队列中被忽略的条目。"""
        return replace(self, review_dismissed_at=None)

    def set_followed(self, on: bool) -> UserTracking:
        return replace(self, followed=on)

    def set_review_pinned(self, on: bool) -> UserTracking:
        return replace(self, review_pinned=on)

    def set_review_mark(
        self, mark: ReviewMark, head_sha: CommitSha | None, at: datetime
    ) -> UserTracking:
        return replace(
            self,
            review_mark=mark,
            marked_sha=head_sha,
            marked_at=require_utc(at, "tracking.marked_at"),
        )

    def is_visible(self, item: WorkItem, viewer: Viewer, policy: RepoPolicy, now: datetime) -> bool:
        """收件箱是否展示该条目。检视忽略不影响收件箱。"""
        moment = require_utc(now, "tracking.now")
        if self._inbox_hidden(item) and not _mentioned_after(
            item, viewer, policy, self.inbox_dismissed_at
        ):
            return False
        if self.snooze is not None and not _snooze_over(self.snooze, item, viewer, policy, moment):
            return False
        return self.seen_at is None or _has_new_activity(item, viewer, policy, self.seen_at)

    def _inbox_hidden(self, item: WorkItem) -> bool:
        if self.inbox_dismissed_at is None:
            return False
        # 草稿态隐藏在读取时判定：PR 转正后自动恢复，不依赖同步时改写记录。
        return not (
            self.inbox_dismissed_while_draft
            and isinstance(item, PullRequest)
            and not item.summary.is_draft
        )


def _snooze_over(
    snooze: Snooze,
    item: WorkItem,
    viewer: Viewer,
    policy: RepoPolicy,
    now: datetime,
) -> bool:
    if snooze.until is not None and now >= snooze.until:
        return True
    return _has_new_activity(item, viewer, policy, snooze.since)


def _mentioned_after(
    item: WorkItem, viewer: Viewer, policy: RepoPolicy, since: datetime | None
) -> bool:
    if since is None:
        return False
    mention = item.last_mention(viewer, policy)
    return mention is not None and mention.at > since


def _has_new_activity(item: WorkItem, viewer: Viewer, policy: RepoPolicy, since: datetime) -> bool:
    if _mentioned_after(item, viewer, policy, since):
        return True
    activity = item.last_human_activity(policy)
    if activity is not None and activity.at > since:
        return True
    if (
        isinstance(item, PullRequest)
        and item.summary.head_committed_at is not None
        and item.summary.head_committed_at > since
    ):
        return True
    # 活动块未获取不是确认没有新动静。
    return item.activities is None
