from pathlib import Path

import pytest

from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.infra.agents.cursor import CLI, EDITOR, CursorLocalAgent, Launch


class _Handle:
    def __init__(self) -> None:
        self._code: int | None = None

    def poll(self) -> int | None:
        return self._code


def _agent(tmp_path: Path, *, editor: bool, cli: bool) -> tuple[CursorLocalAgent, list[Launch]]:
    launched: list[Launch] = []

    def which(name: str) -> str | None:
        if editor and name == "cursor":
            return "/bin/cursor"
        if cli and name == "cursor-agent":
            return "/bin/cursor-agent"
        return None

    def launch(spec: Launch) -> object:
        launched.append(spec)
        if spec.wait:
            return "chat-1\n"
        return _Handle()

    chats = tmp_path / "chats"
    agent = CursorLocalAgent(
        chats_root=chats,
        launch=launch,
        which=which,
        editor_app=tmp_path / "missing.app",
    )
    return agent, launched


def test_detects_editor_and_cli_separately(tmp_path: Path) -> None:
    both, _ = _agent(tmp_path, editor=True, cli=True)
    only_cli, _ = _agent(tmp_path, editor=False, cli=True)
    none, _ = _agent(tmp_path, editor=False, cli=False)
    assert both.installed_entries() == (EDITOR, CLI)
    assert only_cli.installed_entries() == (CLI,)
    assert none.installed_entries() == ()


def test_cli_create_uses_argument_list_and_workspace(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    work.mkdir()
    agent, launched = _agent(tmp_path, editor=False, cli=True)
    session_id = agent.create("cursor-cli", str(work), "octo/demo#1", "hello")
    assert session_id == "chat-1"
    assert launched[0].args == ("/bin/cursor-agent", "create-chat")
    assert launched[1].args[:4] == ("/bin/cursor-agent", "--resume", "chat-1", "--workspace")
    assert launched[1].args[-2:] == ("--", "hello")
    assert launched[1].cwd == str(work)
    assert launched[1].stdin == "hello"


def test_editor_opens_registered_directory(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    work.mkdir()
    agent, launched = _agent(tmp_path, editor=True, cli=False)
    session_id = agent.create("cursor-editor", str(work), "octo/demo#1", "hello")
    assert session_id == "editor:octo/demo#1"
    assert launched[0].args == ("/bin/cursor", "--new-window", "--", str(work))


def test_cli_restore_requires_local_session(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    work.mkdir()
    agent, _ = _agent(tmp_path, editor=False, cli=True)
    with pytest.raises(InvalidInputError, match="not on this machine"):
        agent.restore("cursor-cli", "chat-1", str(work), "hello")
    chat = tmp_path / "chats" / "hash" / "chat-1"
    chat.mkdir(parents=True)
    agent.restore("cursor-cli", "chat-1", str(work), "hello")
    assert agent.session_exists("cursor-cli", "chat-1", str(work)) is True


def test_editor_restore_is_rejected(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    work.mkdir()
    agent, _ = _agent(tmp_path, editor=True, cli=False)
    with pytest.raises(InvalidInputError, match="cannot restore"):
        agent.restore("cursor-editor", "editor:octo/demo#1", str(work), "hello")


def test_missing_work_dir_is_rejected(tmp_path: Path) -> None:
    agent, _ = _agent(tmp_path, editor=True, cli=True)
    with pytest.raises(InvalidInputError, match="work_dir"):
        agent.create("cursor-cli", str(tmp_path / "missing"), "n", "p")


def test_generic_agent_command_is_not_cursor_cli(tmp_path: Path) -> None:
    def which(name: str) -> str | None:
        if name == "agent":
            return "/bin/agent"
        return None

    agent = CursorLocalAgent(
        chats_root=tmp_path / "chats",
        launch=lambda spec: "chat-1\n" if spec.wait else _Handle(),
        which=which,
        editor_app=tmp_path / "missing.app",
    )
    assert agent.installed_entries() == ()


def test_running_cli_focus_fails_explicitly(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    work.mkdir()
    agent, _ = _agent(tmp_path, editor=False, cli=True)
    session_id = agent.create("cursor-cli", str(work), "octo/demo#1", "hello")
    assert agent.is_running("cursor-cli", session_id) is True
    with pytest.raises(InvalidInputError, match="cannot focus"):
        agent.focus("cursor-cli", session_id, str(work))


def test_running_editor_focus_reuses_window(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    work.mkdir()
    agent, launched = _agent(tmp_path, editor=True, cli=False)
    session_id = agent.create("cursor-editor", str(work), "octo/demo#1", "hello")
    agent.focus("cursor-editor", session_id, str(work))
    assert launched[-1].args == ("/bin/cursor", "--reuse-window", "--", str(work))


def test_cli_session_record_path_uses_local_chat_dir(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    work.mkdir()
    agent, _ = _agent(tmp_path, editor=False, cli=True)
    chat = tmp_path / "chats" / "hash" / "chat-1"
    chat.mkdir(parents=True)
    assert agent.session_record_path("cursor-cli", "chat-1", str(work)) == str(chat)
