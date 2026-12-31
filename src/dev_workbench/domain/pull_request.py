"""拉取请求实体。文件、检查和评审块为 None 表示尚未获取。"""

from __future__ import annotations

from dataclasses import dataclass

from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.parts import Checks, Files, Reviews
from dev_workbench.domain.work_item import WorkItem


@dataclass(frozen=True)
class PullRequest(WorkItem):
    files: Files | None = None
    checks: Checks | None = None
    reviews: Reviews | None = None

    @property
    def kind(self) -> ItemKind:
        return ItemKind.PULL_REQUEST
