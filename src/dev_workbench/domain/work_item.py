"""条目实体。分块为 None 表示尚未获取。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import Activities, Links, Summary
from dev_workbench.domain.shared.values import ItemRef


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
