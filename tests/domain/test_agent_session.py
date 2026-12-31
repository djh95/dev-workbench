from datetime import UTC, datetime, timedelta, timezone

import pytest

from dev_workbench.domain.agent_session import AgentSession
from dev_workbench.domain.shared import InvalidInputError, ItemKind, ItemRef, RepoRef

REPO = RepoRef(forge="github", owner="octo", name="demo")
REF = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
PLUS8 = timezone(timedelta(hours=8))
NAIVE = datetime(2026, 12, 31, 8, 0)  # noqa: DTZ001 — 用来断言拒绝无时区时间


def _session(**overrides: object) -> AgentSession:
    values: dict[str, object] = {
        "owner_id": "42",
        "ref": REF,
        "entry": "cursor-cli",
        "session_id": "sess-1",
        "name": "octo/demo#1",
        "work_dir": "/work/demo",
        "is_current": True,
        "last_opened_at": WHEN,
    }
    values.update(overrides)
    return AgentSession(**values)  # type: ignore[arg-type]


def test_session_normalizes_time_to_utc() -> None:
    session = _session(last_opened_at=datetime(2026, 12, 31, 16, 0, tzinfo=PLUS8))
    assert session.last_opened_at == WHEN


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("owner_id", ""),
        ("entry", " "),
        ("session_id", ""),
        ("name", ""),
        ("work_dir", ""),
        ("is_current", 1),
        ("last_opened_at", NAIVE),
    ],
)
def test_session_rejects_invalid_fields(field: str, value: object) -> None:
    with pytest.raises(InvalidInputError):
        _session(**{field: value})


def test_bind_archive_and_restore_keep_identity_rules() -> None:
    session = _session()
    rebound = session.bind("cursor-editor", "sess-2")
    assert rebound.entry == "cursor-editor"
    assert rebound.session_id == "sess-2"
    assert rebound.is_current is True
    archived = rebound.archive()
    assert archived.is_current is False
    restored = archived.restore_as_current()
    assert restored.is_current is True
    with pytest.raises(InvalidInputError):
        session.bind("", "sess-3")
