"""条目会话绑定。完整对话留在代理工具里。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import ItemRef, require_utc


def require_session_text(value: str, label: str) -> str:
    """会话标识字段必须是非空字符串。"""
    if not isinstance(value, str) or value.strip() == "":
        raise InvalidInputError(f"{label} must be a non-empty string")
    return value


@dataclass(frozen=True)
class AgentSession:
    """一个条目上的一次本机会话绑定。"""

    owner_id: str
    ref: ItemRef
    entry: str
    session_id: str
    name: str
    work_dir: str
    is_current: bool
    last_opened_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "owner_id", require_session_text(self.owner_id, "session.owner_id")
        )
        object.__setattr__(self, "entry", require_session_text(self.entry, "session.entry"))
        object.__setattr__(
            self, "session_id", require_session_text(self.session_id, "session.session_id")
        )
        object.__setattr__(self, "name", require_session_text(self.name, "session.name"))
        object.__setattr__(
            self, "work_dir", require_session_text(self.work_dir, "session.work_dir")
        )
        if not isinstance(self.is_current, bool):
            raise InvalidInputError("session.is_current must be a boolean")
        object.__setattr__(
            self, "last_opened_at", require_utc(self.last_opened_at, "session.last_opened_at")
        )

    def bind(self, entry: str, session_id: str) -> AgentSession:
        """改绑到指定入口和会话 ID。"""
        return replace(self, entry=entry, session_id=session_id)

    def archive(self) -> AgentSession:
        """把本会话移出当前绑定，记录仍保留。"""
        return replace(self, is_current=False)

    def restore_as_current(self) -> AgentSession:
        """把本会话重新设为该条目的当前会话。"""
        return replace(self, is_current=True)
