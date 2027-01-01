"""按条目打开或恢复本机会话。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from dev_workbench.domain.agent_session import AgentSession
from dev_workbench.domain.ports import (
    AgentSessionRepository,
    Clock,
    LocalAgent,
    WorkItemRepository,
)
from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.errors import InvalidInputError, NotFoundError
from dev_workbench.domain.shared.values import ItemRef as ItemRef
from dev_workbench.domain.shared.values import RepoRef
from dev_workbench.domain.viewer import Viewer
from dev_workbench.services.item_session_support import (
    choose,
    denied,
    others,
    preferred,
    prompt,
    session,
    shared,
    with_previous,
)
from dev_workbench.services.item_session_support import decision as parse_decision


class OpenStatus(StrEnum):
    OPENED = "opened"
    RESTORED = "restored"
    ALREADY_RUNNING = "already_running"
    NEEDS_ENTRY = "needs_entry"
    NEEDS_WORK_DIR = "needs_work_dir"
    ENTRY_MISSING = "entry_missing"
    RESTORE_FAILED = "restore_failed"
    EXTERNAL_MODEL_DENIED = "external_model_denied"
    NEEDS_SWITCH_CONFIRM = "needs_switch_confirm"
    NEEDS_CLOSE_OLD = "needs_close_old"
    CANCELLED = "cancelled"
    HISTORY = "history"


class SwitchDecision(StrEnum):
    KEEP = "keep"
    SWITCH = "switch"
    CANCEL = "cancel"


@dataclass(frozen=True)
class RepoSessionConfig:
    """一个仓库的本机目录、入口覆盖和外部模型允许。"""

    local_dir: str = ""
    agent_entry: str = ""
    allow_external_model: bool = False


@dataclass(frozen=True)
class OpenResult:
    """打开会话的稳定结果。显示文案由入口层翻译。"""

    status: OpenStatus
    session: AgentSession | None = None
    prompt: str = ""
    shared_work_dir: bool = False
    installed: tuple[str, ...] = ()
    preferred_entry: str = ""
    previous_path: str = ""
    history: tuple[AgentSession, ...] = ()


class ItemSessionService(Protocol):
    def installed_entries(self) -> Sequence[str]: ...
    def other_entries(self, viewer: Viewer, ref: ItemRef) -> Sequence[str]: ...
    def open(
        self,
        viewer: Viewer,
        ref: ItemRef,
        entry: str | None = None,
        decision: str | None = None,
        *,
        close_old: bool = False,
    ) -> OpenResult: ...
    def create_new(
        self, viewer: Viewer, ref: ItemRef, entry: str | None = None, *, close_old: bool = False
    ) -> OpenResult: ...
    def continue_with(
        self, viewer: Viewer, ref: ItemRef, entry: str, *, close_old: bool = False
    ) -> OpenResult: ...
    def history(self, viewer: Viewer, ref: ItemRef) -> OpenResult: ...
    def restore_history(
        self, viewer: Viewer, ref: ItemRef, entry: str, session_id: str, *, close_old: bool = False
    ) -> OpenResult: ...
    def register_work_dir(self, ref: ItemRef, work_dir: str) -> None: ...
    def pull_request_ref(self, repo: str, number: int) -> ItemRef: ...


class LocalItemSessionService:
    """选用入口、检查允许，并创建或恢复条目会话。"""

    def __init__(
        self,
        items: WorkItemRepository,
        sessions: AgentSessionRepository,
        agents: LocalAgent,
        clock: Clock,
        repos: Mapping[RepoRef, RepoSessionConfig],
        default_entry: str = "",
    ) -> None:
        self._items = items
        self._sessions = sessions
        self._agents = agents
        self._clock = clock
        self._repos = dict(repos)
        self._default_entry = default_entry

    def installed_entries(self) -> Sequence[str]:
        return tuple(entry.id for entry in self._agents.installed_entries())

    def other_entries(self, viewer: Viewer, ref: ItemRef) -> Sequence[str]:
        ids = tuple(self.installed_entries())
        current = self._sessions.current(viewer.owner_id, ref)
        config = self._repos.get(ref.repo, RepoSessionConfig())
        return others(ids, choose(current, config.agent_entry, self._default_entry, ids, None))

    def pull_request_ref(self, repo: str, number: int) -> ItemRef:
        owner, name = repo.split("/", 1)
        ref = ItemRef(RepoRef("github", owner, name), ItemKind.PULL_REQUEST, number)
        return ref

    def register_work_dir(self, ref: ItemRef, work_dir: str) -> None:
        path = Path(work_dir)
        if not path.is_absolute() or not path.is_dir():
            raise InvalidInputError("work_dir must be an existing absolute directory")
        current = self._repos.get(ref.repo, RepoSessionConfig())
        self._repos[ref.repo] = replace(current, local_dir=str(path))

    def open(
        self,
        viewer: Viewer,
        ref: ItemRef,
        entry: str | None = None,
        decision: str | None = None,
        *,
        close_old: bool = False,
    ) -> OpenResult:
        ready = self._ready(viewer, ref)
        if isinstance(ready, OpenResult):
            return ready
        current, config, ids, prompt_text, shared_dir = ready
        if current is not None and current.entry not in ids:
            return OpenResult(OpenStatus.ENTRY_MISSING, current, prompt_text, shared_dir, ids)
        preferred_entry = preferred(config.agent_entry, self._default_entry, ids)
        switched = current is not None and preferred_entry and preferred_entry != current.entry
        if entry is None and switched and preferred_entry in ids:
            decided = parse_decision(decision)
            if decided is None:
                status = OpenStatus.NEEDS_SWITCH_CONFIRM
                return OpenResult(status, current, prompt_text, shared_dir, ids, preferred_entry)
            if decided == SwitchDecision.CANCEL:
                return OpenResult(OpenStatus.CANCELLED, current, prompt_text, shared_dir, ids)
            if decided == SwitchDecision.KEEP:
                if current is None:
                    raise InvalidInputError("current session is required to keep the old tool")
                return self._resume_or_choose(
                    viewer,
                    ref,
                    current,
                    current.entry,
                    prompt_text,
                    shared_dir,
                    ids,
                    close_old=close_old,
                )
            return self.continue_with(viewer, ref, preferred_entry, close_old=close_old)
        chosen = choose(current, config.agent_entry, self._default_entry, ids, entry)
        return self._resume_or_choose(
            viewer, ref, current, chosen, prompt_text, shared_dir, ids, close_old=close_old
        )

    def create_new(
        self, viewer: Viewer, ref: ItemRef, entry: str | None = None, *, close_old: bool = False
    ) -> OpenResult:
        ready = self._ready(viewer, ref)
        if isinstance(ready, OpenResult):
            return ready
        current, config, ids, prompt_text, shared_dir = ready
        chosen = entry or (current.entry if current is not None else None)
        chosen = choose(current, config.agent_entry, self._default_entry, ids, chosen)
        blocked = self._before_new(current, chosen, ids, prompt_text, shared_dir, close_old)
        if blocked is not None:
            return blocked
        return self._start(
            viewer, ref, chosen, prompt_text, shared_dir, ids, current, new_session=True
        )

    def continue_with(
        self, viewer: Viewer, ref: ItemRef, entry: str, *, close_old: bool = False
    ) -> OpenResult:
        ready = self._ready(viewer, ref)
        if isinstance(ready, OpenResult):
            return ready
        current, _config, ids, prompt_text, shared_dir = ready
        blocked = self._before_new(current, entry, ids, prompt_text, shared_dir, close_old)
        if blocked is not None:
            return blocked
        return self._start(
            viewer, ref, entry, prompt_text, shared_dir, ids, current, new_session=False
        )

    def history(self, viewer: Viewer, ref: ItemRef) -> OpenResult:
        item = self._items.get(ref)
        if item is None:
            raise NotFoundError(f"item not found: {ref.number}")
        records = tuple(self._sessions.history(viewer.owner_id, ref))
        installed = tuple(self.installed_entries())
        return OpenResult(OpenStatus.HISTORY, history=records, installed=installed)

    def restore_history(
        self,
        viewer: Viewer,
        ref: ItemRef,
        entry: str,
        session_id: str,
        *,
        close_old: bool = False,
    ) -> OpenResult:
        records = self._sessions.history(viewer.owner_id, ref)
        found = next((s for s in records if s.entry == entry and s.session_id == session_id), None)
        if found is None:
            raise NotFoundError(f"session not found: {session_id}")
        ready = self._ready(viewer, ref)
        if isinstance(ready, OpenResult):
            return ready
        current, _config, ids, prompt_text, shared_dir = ready
        restoring_other = current is not None and (
            current.entry != entry or current.session_id != session_id
        )
        if restoring_other:
            blocked = self._before_new(current, entry, ids, prompt_text, shared_dir, close_old)
            if blocked is not None:
                return blocked
        self._sessions.save(found.restore_as_current())
        return self.open(viewer, ref, entry=entry)

    def _ready(
        self, viewer: Viewer, ref: ItemRef
    ) -> tuple[AgentSession | None, RepoSessionConfig, tuple[str, ...], str, bool] | OpenResult:
        item = self._items.get(ref)
        if item is None:
            raise NotFoundError(f"item not found: {ref.number}")
        installed = self._agents.installed_entries()
        ids = tuple(found.id for found in installed)
        config = self._repos.get(ref.repo, RepoSessionConfig())
        prompt_text = prompt(
            self._sessions.prefix_prompt(viewer.owner_id, ref.repo),
            item.summary.url,
            None if item.summary.head_sha is None else str(item.summary.head_sha),
            item.summary.title,
        )
        if denied(item.summary.is_private, config.allow_external_model, installed):
            return OpenResult(OpenStatus.EXTERNAL_MODEL_DENIED, prompt=prompt_text, installed=ids)
        work_dir = config.local_dir
        if work_dir == "" or not Path(work_dir).is_dir():
            return OpenResult(OpenStatus.NEEDS_WORK_DIR, prompt=prompt_text, installed=ids)
        shared_dir = shared(self._repos, ref.repo, work_dir)
        current = self._sessions.current(viewer.owner_id, ref)
        return current, config, ids, prompt_text, shared_dir

    def _resume_or_choose(
        self,
        viewer: Viewer,
        ref: ItemRef,
        current: AgentSession | None,
        chosen: str | None,
        prompt_text: str,
        shared_dir: bool,
        ids: tuple[str, ...],
        *,
        close_old: bool = False,
    ) -> OpenResult:
        if chosen is None:
            status = OpenStatus.NEEDS_ENTRY if ids else OpenStatus.ENTRY_MISSING
            return OpenResult(status, prompt=prompt_text, shared_work_dir=shared_dir, installed=ids)
        if chosen not in ids:
            return OpenResult(OpenStatus.ENTRY_MISSING, current, prompt_text, shared_dir, ids)
        if current is not None and current.entry == chosen:
            work_dir = self._repos.get(ref.repo, RepoSessionConfig()).local_dir
            return self._resume(current, chosen, work_dir, prompt_text, shared_dir, ids)
        blocked = self._before_new(current, chosen, ids, prompt_text, shared_dir, close_old)
        if blocked is not None:
            return blocked
        return self._start(
            viewer, ref, chosen, prompt_text, shared_dir, ids, current, new_session=False
        )

    def _before_new(
        self,
        current: AgentSession | None,
        chosen: str | None,
        ids: tuple[str, ...],
        prompt_text: str,
        shared_dir: bool,
        close_old: bool,
    ) -> OpenResult | None:
        if chosen is None or chosen not in ids:
            status = OpenStatus.NEEDS_ENTRY if ids else OpenStatus.ENTRY_MISSING
            return OpenResult(status, current, prompt_text, shared_dir, ids)
        if (
            current is not None
            and not close_old
            and self._agents.is_running(current.entry, current.session_id)
        ):
            path = self._agents.session_record_path(
                current.entry, current.session_id, current.work_dir
            )
            return OpenResult(
                OpenStatus.NEEDS_CLOSE_OLD,
                current,
                prompt_text,
                shared_dir,
                ids,
                previous_path=path,
            )
        return None

    def _start(
        self,
        viewer: Viewer,
        ref: ItemRef,
        chosen: str | None,
        prompt_text: str,
        shared_dir: bool,
        ids: tuple[str, ...],
        current: AgentSession | None,
        *,
        new_session: bool,
    ) -> OpenResult:
        if chosen is None:
            raise InvalidInputError("entry is required")
        work_dir = self._repos.get(ref.repo, RepoSessionConfig()).local_dir
        previous = ""
        text = prompt_text
        if current is not None:
            previous = self._agents.session_record_path(
                current.entry, current.session_id, current.work_dir
            )
            text = with_previous(prompt_text, previous, new_session=new_session)
        name = f"{ref.repo.owner}/{ref.repo.name}#{ref.number}"
        session_id = self._agents.create(chosen, work_dir, name, text)
        saved = session(viewer.owner_id, ref, chosen, session_id, name, work_dir, self._clock)
        self._sessions.save(saved)
        return OpenResult(OpenStatus.OPENED, saved, text, shared_dir, ids, previous_path=previous)

    def _resume(
        self,
        current: AgentSession,
        entry: str,
        work_dir: str,
        prompt_text: str,
        shared_dir: bool,
        ids: tuple[str, ...],
    ) -> OpenResult:
        if self._agents.is_running(entry, current.session_id):
            try:
                self._agents.focus(entry, current.session_id, work_dir)
            except InvalidInputError:
                if not self._agents.is_running(entry, current.session_id):
                    raise
            return OpenResult(OpenStatus.ALREADY_RUNNING, current, prompt_text, shared_dir, ids)
        try:
            if not self._agents.session_exists(entry, current.session_id, work_dir):
                raise InvalidInputError("session id is not on this machine")
            self._agents.restore(entry, current.session_id, work_dir, prompt_text)
        except InvalidInputError:
            return OpenResult(OpenStatus.RESTORE_FAILED, current, prompt_text, shared_dir, ids)
        saved = session(
            current.owner_id,
            current.ref,
            current.entry,
            current.session_id,
            current.name,
            work_dir,
            self._clock,
        )
        self._sessions.save(saved)
        return OpenResult(OpenStatus.RESTORED, saved, prompt_text, shared_dir, ids)
