"""检测并拉起 Cursor 编辑器与 Cursor CLI，二者分开绑定。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from dev_workbench.domain.agent_session import require_session_text
from dev_workbench.domain.ports import AgentEntry
from dev_workbench.domain.shared.errors import InvalidInputError

EDITOR = AgentEntry(id="cursor-editor", can_restore=False, sends_to_external_model=True)
CLI = AgentEntry(id="cursor-cli", can_restore=True, sends_to_external_model=True)
_EDITOR_APP = Path("/Applications/Cursor.app")
_CREATE_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class Launch:
    """一次子进程启动。参数列表固定，不经 shell。"""

    args: tuple[str, ...]
    cwd: str
    stdin: str | None = None
    wait: bool = False


Launcher = Callable[[Launch], object]


@dataclass
class CursorLocalAgent:
    """Cursor 编辑器与 CLI 的本机入口。"""

    chats_root: Path = field(default_factory=lambda: Path.home() / ".cursor" / "chats")
    launch: Launcher = field(default=lambda spec: _launch(spec))
    which: Callable[[str], str | None] = shutil.which
    editor_app: Path = _EDITOR_APP
    _live: dict[tuple[str, str], object] = field(default_factory=dict)

    def installed_entries(self) -> Sequence[AgentEntry]:
        found: list[AgentEntry] = []
        if self._editor_bin() is not None:
            found.append(EDITOR)
        if self._cli_bin() is not None:
            found.append(CLI)
        return tuple(found)

    def create(self, entry: str, work_dir: str, name: str, prompt: str) -> str:
        cwd = _require_work_dir(work_dir)
        require_session_text(name, "session.name")
        if entry == CLI.id:
            session_id = self._create_cli_chat(cwd)
            self._start_cli(session_id, cwd, prompt)
            return session_id
        if entry == EDITOR.id:
            session_id = f"editor:{name}"
            self._start_editor(session_id, cwd)
            return session_id
        raise InvalidInputError(f"unknown entry: {entry}")

    def restore(self, entry: str, session_id: str, work_dir: str, prompt: str) -> None:
        cwd = _require_work_dir(work_dir)
        if entry == EDITOR.id:
            raise InvalidInputError("cursor editor cannot restore by session id")
        if entry != CLI.id:
            raise InvalidInputError(f"unknown entry: {entry}")
        _require_session_id(session_id)
        if not self.session_exists(entry, session_id, cwd):
            raise InvalidInputError("session id is not on this machine")
        self._start_cli(session_id, cwd, prompt)

    def session_exists(self, entry: str, session_id: str, work_dir: str) -> bool:
        del work_dir
        if entry != CLI.id:
            return False
        if not self.chats_root.is_dir():
            return False
        return any((folder / session_id).is_dir() for folder in self.chats_root.iterdir())

    def is_running(self, entry: str, session_id: str) -> bool:
        handle = self._live.get((entry, session_id))
        poll = getattr(handle, "poll", None)
        return bool(handle is not None and callable(poll) and poll() is None)

    def focus(self, entry: str, session_id: str, work_dir: str) -> None:
        cwd = _require_work_dir(work_dir)
        if not self.is_running(entry, session_id):
            raise InvalidInputError("session is not running")
        if entry == EDITOR.id:
            binary = self._require_editor()
            self.launch(Launch(args=(binary, "--reuse-window", "--", cwd), cwd=cwd))
            return
        if entry == CLI.id:
            raise InvalidInputError("cursor cli cannot focus a running session")
        raise InvalidInputError(f"unknown entry: {entry}")

    def session_record_path(self, entry: str, session_id: str, work_dir: str) -> str:
        cwd = _require_work_dir(work_dir)
        if entry == EDITOR.id:
            return cwd
        if entry != CLI.id:
            raise InvalidInputError(f"unknown entry: {entry}")
        session_id = _require_session_id(session_id)
        if self.chats_root.is_dir():
            for folder in self.chats_root.iterdir():
                candidate = folder / session_id
                if candidate.is_dir():
                    return str(candidate)
        return str(self.chats_root / session_id)

    def _create_cli_chat(self, cwd: str) -> str:
        binary = self._require_cli()
        raw = self.launch(Launch(args=(binary, "create-chat"), cwd=cwd, wait=True))
        if not isinstance(raw, str):
            raise InvalidInputError("create-chat did not return a session id")
        output = raw.strip()
        session_id = output.splitlines()[0].strip() if output else ""
        return _require_session_id(session_id)

    def _start_cli(self, session_id: str, cwd: str, prompt: str) -> None:
        binary = self._require_cli()
        args = (binary, "--resume", session_id, "--workspace", cwd, "--", prompt)
        self._live[(CLI.id, session_id)] = self.launch(Launch(args=args, cwd=cwd, stdin=prompt))

    def _start_editor(self, session_id: str, cwd: str) -> None:
        binary = self._require_editor()
        self._live[(EDITOR.id, session_id)] = self.launch(
            Launch(args=(binary, "--new-window", "--", cwd), cwd=cwd)
        )

    def _editor_bin(self) -> str | None:
        found = self.which("cursor")
        if found is not None:
            return found
        if sys.platform == "darwin" and self.editor_app.is_dir():
            nested = self.editor_app / "Contents" / "Resources" / "app" / "bin" / "cursor"
            if nested.is_file():
                return str(nested)
        return None

    def _cli_bin(self) -> str | None:
        return self.which("cursor-agent")

    def _require_editor(self) -> str:
        return _require_bin(self._editor_bin(), "cursor editor is not installed")

    def _require_cli(self) -> str:
        return _require_bin(self._cli_bin(), "cursor cli is not installed")


def _require_bin(binary: str | None, message: str) -> str:
    if binary is None:
        raise InvalidInputError(message)
    return binary


def _require_work_dir(work_dir: str) -> str:
    path = Path(require_session_text(work_dir, "work_dir"))
    if not path.is_absolute() or not path.is_dir():
        raise InvalidInputError("work_dir must be an existing absolute directory")
    return str(path)


def _require_session_id(session_id: str) -> str:
    value = require_session_text(session_id, "session_id")
    if value.startswith("-") or "/" in value or "\\" in value:
        raise InvalidInputError(f"invalid session id: {session_id!r}")
    return value


def _launch(spec: Launch) -> object:
    if spec.wait:
        done = subprocess.run(  # noqa: S603  # 参数列表固定，不经 shell
            list(spec.args),
            cwd=spec.cwd,
            input=spec.stdin,
            capture_output=True,
            text=True,
            timeout=_CREATE_TIMEOUT_SECONDS,
            check=False,
        )
        if done.returncode != 0:
            raise InvalidInputError("local agent command failed")
        return done.stdout
    handle = subprocess.Popen(  # noqa: S603  # 参数列表固定，不经 shell
        list(spec.args),
        cwd=spec.cwd,
        stdin=subprocess.PIPE if spec.stdin is not None else subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        start_new_session=True,
    )
    if spec.stdin is not None and handle.stdin is not None:
        handle.stdin.write(spec.stdin)
        handle.stdin.close()
    return handle
