from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dev_workbench.domain.agent_session import AgentSession
from dev_workbench.domain.memory import MemoryAgentSessionRepository
from dev_workbench.domain.ports import AgentSessionRepository
from dev_workbench.domain.shared import ItemKind, ItemRef, RepoRef
from dev_workbench.infra.db.agent_sessions import SqliteAgentSessionRepository
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.work_items import SqliteWorkItemRepository

REPO = RepoRef(forge="github", owner="octo", name="demo")
OTHER_REPO = RepoRef(forge="github", owner="octo", name="other")
REF = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
OTHER = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
LATER = WHEN + timedelta(minutes=5)


def _session(
    *,
    ref: ItemRef = REF,
    session_id: str = "sess-1",
    entry: str = "cursor-cli",
    current: bool = True,
    opened: datetime = WHEN,
    owner_id: str = "42",
) -> AgentSession:
    return AgentSession(
        owner_id=owner_id,
        ref=ref,
        entry=entry,
        session_id=session_id,
        name=f"{ref.repo.owner}/{ref.repo.name}#{ref.number}",
        work_dir="/work/demo",
        is_current=current,
        last_opened_at=opened,
    )


def _memory() -> AgentSessionRepository:
    return MemoryAgentSessionRepository()


def _sqlite(tmp_path: Path) -> AgentSessionRepository:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    return SqliteAgentSessionRepository(database)


@pytest.fixture(params=["memory", "sqlite"])
def repo(request: pytest.FixtureRequest, tmp_path: Path) -> AgentSessionRepository:
    factory: dict[str, Callable[[], AgentSessionRepository]] = {
        "memory": _memory,
        "sqlite": lambda: _sqlite(tmp_path),
    }
    return factory[request.param]()


def test_reopen_returns_same_session_id(repo: AgentSessionRepository) -> None:
    repo.save(_session())
    current = repo.current("42", REF)
    assert current is not None
    assert current.session_id == "sess-1"
    assert repo.current("42", REF) == current


def test_sqlite_reopen_after_close_returns_same_session_id(tmp_path: Path) -> None:
    path = tmp_path / "workbench.sqlite"
    database = Database(path)
    apply_migrations(database)
    SqliteAgentSessionRepository(database).save(_session())
    database.close()
    restored = SqliteAgentSessionRepository(Database(path)).current("42", REF)
    assert restored is not None
    assert restored.session_id == "sess-1"


def test_items_do_not_share_sessions(repo: AgentSessionRepository) -> None:
    repo.save(_session())
    repo.save(_session(ref=OTHER, session_id="sess-2"))
    first = repo.current("42", REF)
    second = repo.current("42", OTHER)
    assert first is not None and first.session_id == "sess-1"
    assert second is not None and second.session_id == "sess-2"


def test_saving_current_archives_previous_session(repo: AgentSessionRepository) -> None:
    repo.save(_session())
    repo.save(_session(session_id="sess-2", opened=LATER))
    current = repo.current("42", REF)
    history = repo.history("42", REF)
    assert current is not None and current.session_id == "sess-2"
    assert [item.session_id for item in history] == ["sess-2", "sess-1"]
    assert history[1].is_current is False


def test_prefix_prompt_round_trip(repo: AgentSessionRepository) -> None:
    assert repo.prefix_prompt("42", REPO) == ""
    repo.save_prefix_prompt("42", REPO, "先读测试")
    repo.save_prefix_prompt("42", OTHER_REPO, "另一个仓库")
    repo.save_prefix_prompt("7", REPO, "别人的")
    assert repo.prefix_prompt("42", REPO) == "先读测试"
    assert repo.prefix_prompt("42", OTHER_REPO) == "另一个仓库"
    assert repo.prefix_prompt("7", REPO) == "别人的"


def test_forget_does_not_delete_sessions(tmp_path: Path) -> None:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    sessions = SqliteAgentSessionRepository(database)
    items = SqliteWorkItemRepository(database)
    sessions.save(_session())
    sessions.save_prefix_prompt("42", REPO, "保留")
    items.forget((REF,))
    current = sessions.current("42", REF)
    assert current is not None and current.session_id == "sess-1"
    assert sessions.prefix_prompt("42", REPO) == "保留"
