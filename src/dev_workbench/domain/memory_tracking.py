"""TrackingRepository 的内存假实现。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from dev_workbench.domain.shared.values import ItemRef
from dev_workbench.domain.user_tracking import UserTracking


@dataclass
class MemoryTrackingRepository:
    """按归属键和条目保存个人跟踪状态。没有记录时返回默认值。"""

    _rows: dict[tuple[str, ItemRef], UserTracking] = field(default_factory=dict)

    def get(self, owner_id: str, ref: ItemRef) -> UserTracking:
        found = self._rows.get((owner_id, ref))
        if found is not None:
            return found
        return UserTracking(owner_id=owner_id, ref=ref)

    def all(self, owner_id: str) -> Mapping[ItemRef, UserTracking]:
        return MappingProxyType(
            {ref: row for (owner, ref), row in self._rows.items() if owner == owner_id}
        )

    def save(self, tracking: UserTracking) -> None:
        self._rows[(tracking.owner_id, tracking.ref)] = tracking
