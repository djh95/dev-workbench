import pytest

from dev_workbench.domain.memory_agents import MemoryLocalAgent
from dev_workbench.domain.ports import AgentEntry
from dev_workbench.domain.shared.errors import InvalidInputError

EDITOR = AgentEntry(id="cursor-editor", can_restore=False, sends_to_external_model=True)
CLI = AgentEntry(id="cursor-cli", can_restore=True, sends_to_external_model=True)


def test_uninstalled_entries_are_omitted() -> None:
    agent = MemoryLocalAgent(entries=(CLI,))
    assert tuple(entry.id for entry in agent.installed_entries()) == ("cursor-cli",)


def test_create_and_restore_cli_session() -> None:
    agent = MemoryLocalAgent(entries=(EDITOR, CLI))
    session_id = agent.create("cursor-cli", "/work/demo", "octo/demo#1", "prompt")
    agent.stop("cursor-cli", session_id)
    agent.restore("cursor-cli", session_id, "/work/demo", "again")
    assert agent.restored == [("cursor-cli", session_id, "/work/demo", "again")]


def test_editor_cannot_restore_by_id() -> None:
    agent = MemoryLocalAgent(entries=(EDITOR,))
    session_id = agent.create("cursor-editor", "/work/demo", "octo/demo#1", "prompt")
    with pytest.raises(InvalidInputError, match="cannot restore"):
        agent.restore("cursor-editor", session_id, "/work/demo", "prompt")


def test_missing_session_is_not_restored() -> None:
    agent = MemoryLocalAgent(entries=(CLI,))
    session_id = agent.create("cursor-cli", "/work/demo", "octo/demo#1", "prompt")
    agent.missing_sessions.add(("cursor-cli", session_id))
    with pytest.raises(InvalidInputError, match="not on this machine"):
        agent.restore("cursor-cli", session_id, "/work/demo", "prompt")


def test_running_session_is_focused() -> None:
    agent = MemoryLocalAgent(entries=(CLI,))
    session_id = agent.create("cursor-cli", "/work/demo", "octo/demo#1", "prompt")
    assert agent.is_running("cursor-cli", session_id) is True
    agent.focus("cursor-cli", session_id, "/work/demo")
    assert agent.focused == [("cursor-cli", session_id, "/work/demo")]


def test_session_record_path_stays_on_local_disk() -> None:
    agent = MemoryLocalAgent(entries=(CLI,))
    session_id = agent.create("cursor-cli", "/work/demo", "octo/demo#1", "prompt")
    path = agent.session_record_path("cursor-cli", session_id, "/work/demo")
    assert path == f"/work/demo/.memory-sessions/cursor-cli/{session_id}"
