"""LocalAgent 的内存假实现，供契约测试和并行开发使用。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from dev_workbench.domain.agent_session import require_session_text
from dev_workbench.domain.ports import AgentEntry
from dev_workbench.domain.shared.errors import InvalidInputError


@dataclass
class MemoryLocalAgent:
    """按预设入口模拟检测、创建与恢复。"""

    entries: tuple[AgentEntry, ...] = ()
    missing_sessions: set[tuple[str, str]] = field(default_factory=set)
    restore_error: bool = False
    created: list[tuple[str, str, str, str]] = field(default_factory=list)
    restored: list[tuple[str, str, str, str]] = field(default_factory=list)
    focused: list[tuple[str, str, str]] = field(default_factory=list)
    _next_id: int = 1
    _live: set[tuple[str, str]] = field(default_factory=set)
    _known: set[tuple[str, str]] = field(default_factory=set)

    def installed_entries(self) -> Sequence[AgentEntry]:
        return self.entries

    def create(self, entry: str, work_dir: str, name: str, prompt: str) -> str:
        self._require_installed(entry)
        require_session_text(work_dir, "work_dir")
        require_session_text(name, "name")
        session_id = f"mem-{self._next_id}"
        self._next_id += 1
        self.created.append((entry, work_dir, name, prompt))
        self._known.add((entry, session_id))
        self._live.add((entry, session_id))
        return session_id

    def restore(self, entry: str, session_id: str, work_dir: str, prompt: str) -> None:
        self._require_installed(entry)
        found = next(item for item in self.entries if item.id == entry)
        if self.restore_error or not found.can_restore:
            raise InvalidInputError("entry cannot restore by session id")
        if not self.session_exists(entry, session_id, work_dir):
            raise InvalidInputError("session id is not on this machine")
        self.restored.append((entry, session_id, work_dir, prompt))
        self._live.add((entry, session_id))

    def session_exists(self, entry: str, session_id: str, work_dir: str) -> bool:
        del work_dir
        key = (entry, session_id)
        return key in self._known and key not in self.missing_sessions

    def is_running(self, entry: str, session_id: str) -> bool:
        return (entry, session_id) in self._live

    def focus(self, entry: str, session_id: str, work_dir: str) -> None:
        if not self.is_running(entry, session_id):
            raise InvalidInputError("session is not running")
        self.focused.append((entry, session_id, work_dir))

    def session_record_path(self, entry: str, session_id: str, work_dir: str) -> str:
        require_session_text(entry, "entry")
        require_session_text(session_id, "session_id")
        require_session_text(work_dir, "work_dir")
        return f"{work_dir}/.memory-sessions/{entry}/{session_id}"

    def stop(self, entry: str, session_id: str) -> None:
        self._live.discard((entry, session_id))

    def _require_installed(self, entry: str) -> None:
        if entry not in {item.id for item in self.entries}:
            raise InvalidInputError(f"entry is not installed: {entry}")
