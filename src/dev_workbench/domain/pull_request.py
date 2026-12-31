"""拉取请求实体。文件、检查和评审块为 None 表示尚未获取。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from dev_workbench.domain.blocker import Blocker, default_blocker_rules
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.parts import Checks, Files, Reviews
from dev_workbench.domain.shared.values import Account, Mention
from dev_workbench.domain.viewer import Viewer
from dev_workbench.domain.work_item import WorkItem


@dataclass(frozen=True)
class PullRequest(WorkItem):
    files: Files | None = None
    checks: Checks | None = None
    reviews: Reviews | None = None

    @property
    def kind(self) -> ItemKind:
        return ItemKind.PULL_REQUEST

    def involves(self, viewer: Viewer) -> bool:
        """已获取证据能判定涉及则返回真。

        活动或评审块为 None 且已获取部分不能判定涉及时，返回 False 不表示确认不涉及；
        调用方须把涉及性视为未知。评审或线程正文里的 @我计入涉及，包括机器人发出的 @。
        """
        if super().involves(viewer):
            return True
        if self.reviews is None:
            return False
        if any(viewer.owns(account) for account in self.reviews.requested):
            return True
        if any(
            viewer.owns(review.author) or viewer.mentions(review.body)
            for review in self.reviews.reviews
        ):
            return True
        return any(
            viewer.owns(comment.author) or viewer.mentions(comment.body)
            for thread in self.reviews.threads
            for comment in thread.comments
        )

    def last_mention(self, viewer: Viewer, policy: RepoPolicy) -> Mention | None:
        """最近一次人类 @ 我的位置。活动或评审块未获取时，返回值不是确认没有 @。"""
        found = super().last_mention(viewer, policy)
        if self.reviews is None:
            return found
        for review in self.reviews.reviews:
            found = _later_text_mention(
                found,
                review.body,
                review.submitted_at,
                review.url,
                review.author,
                viewer,
                policy,
            )
        for thread in self.reviews.threads:
            for comment in thread.comments:
                found = _later_text_mention(
                    found,
                    comment.body,
                    comment.at,
                    comment.url,
                    comment.author,
                    viewer,
                    policy,
                )
        return found

    def blockers(self, viewer: Viewer, policy: RepoPolicy, now: datetime) -> tuple[Blocker, ...]:
        """按规格表顺序返回当前阻塞原因。"""
        found = [
            blocker
            for rule in default_blocker_rules()
            if (blocker := rule.evaluate(self, viewer, policy, now)) is not None
        ]
        return tuple(found)


def _later_text_mention(
    current: Mention | None,
    body: str,
    at: datetime,
    url: str | None,
    author: Account | None,
    viewer: Viewer,
    policy: RepoPolicy,
) -> Mention | None:
    if policy.is_bot(author) or not viewer.mentions(body):
        return current
    candidate = Mention(at=at, url=url)
    if current is None or candidate.at >= current.at:
        return candidate
    return current
