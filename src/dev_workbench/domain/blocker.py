"""阻塞原因与规则接口。具体规则由后续任务实现。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import Turn
from dev_workbench.domain.shared.values import Reason, require_utc
from dev_workbench.domain.viewer import Viewer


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
