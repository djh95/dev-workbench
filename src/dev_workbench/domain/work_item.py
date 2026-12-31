"""条目实体。分块为 None 表示尚未获取。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import Activities, Activity, Links, Summary
from dev_workbench.domain.shared.values import ItemRef, Mention
from dev_workbench.domain.viewer import Viewer


@dataclass(frozen=True)
class WorkItem(ABC):
    """条目的公共状态。活动与链接挂在实体上。"""

    ref: ItemRef
    summary: Summary
    activities: Activities | None = None
    links: Links | None = None

    def __post_init__(self) -> None:
        if self.ref.kind != self.kind:
            raise InvalidInputError("work item kind must match its ref")

    @property
    @abstractmethod
    def kind(self) -> ItemKind: ...

    def involves(self, viewer: Viewer) -> bool:
        """已获取证据能判定涉及则返回真。

        相关块为 None 且已获取部分不能判定涉及时，返回 False 不表示确认不涉及；
        调用方须把涉及性视为未知。正文或活动里的 @我计入涉及，包括机器人发出的 @。
        """
        if viewer.owns(self.summary.author) or viewer.mentions(self.summary.body):
            return True
        if any(viewer.owns(account) for account in self.summary.assignees):
            return True
        if self.activities is None:
            return False
        return any(
            viewer.owns(activity.actor) or viewer.mentions(activity.body)
            for activity in self.activities.items
        )

    def last_mention(self, viewer: Viewer, policy: RepoPolicy) -> Mention | None:
        """最近一次人类 @ 我的位置（含正文、评论、评审和线程回复）。

        活动块未获取时返回 None，这不是确认没有 @。
        """
        found: Mention | None = None
        if not policy.is_bot(self.summary.author) and viewer.mentions(self.summary.body):
            found = Mention(at=self.summary.created_at, url=self.summary.url)
        if self.activities is not None:
            for activity in self.activities.items:
                found = _later_mention(found, activity, viewer, policy)
        return found

    def last_human_activity(self, policy: RepoPolicy) -> Activity | None:
        """最近一次人类活动。活动块未获取时返回 None，这不是确认没有活动。"""
        if self.activities is None:
            return None
        humans = [
            activity for activity in self.activities.items if not policy.is_bot(activity.actor)
        ]
        if not humans:
            return None
        return max(humans, key=lambda activity: activity.at)


def _later_mention(
    current: Mention | None, activity: Activity, viewer: Viewer, policy: RepoPolicy
) -> Mention | None:
    if policy.is_bot(activity.actor) or not viewer.mentions(activity.body):
        return current
    candidate = Mention(at=activity.at, url=activity.url)
    if current is None or candidate.at >= current.at:
        return candidate
    return current
