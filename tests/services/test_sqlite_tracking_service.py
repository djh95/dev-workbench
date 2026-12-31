from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dev_workbench.domain.memory import MemoryWorkItemRepository
from dev_workbench.domain.shared.enums import ItemKind, ItemState, ReviewMark
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import Fetched, ItemPatch, Summary
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef, UndoToken
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.tracking import SqliteTrackingRepository, SqliteUndoStore
from dev_workbench.services.tracking import UNDO_TTL, SqliteTrackingService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME)
OTHER_VIEWER = Viewer(owner_id="2", me=OTHER)


class _Clock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now = self._now + delta


def _ref() -> ItemRef:
    return ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)


def _service(
    tmp_path: Path, *, draft: bool = False, clock: _Clock | None = None
) -> tuple[SqliteTrackingService, SqliteTrackingRepository, _Clock]:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    items = MemoryWorkItemRepository()
    items.apply(
        (
            ItemPatch(
                ref=_ref(),
                summary=Fetched(
                    Summary(
                        title="t",
                        body="body",
                        url="https://example.com/1",
                        author=OTHER,
                        state=ItemState.OPEN,
                        created_at=WHEN,
                        updated_at=WHEN,
                        head_sha=HEAD,
                        head_committed_at=WHEN,
                        is_draft=draft,
                    ),
                    WHEN,
                    HEAD,
                ),
            ),
        )
    )
    timer = clock or _Clock(WHEN)
    tracking = SqliteTrackingRepository(database)
    service = SqliteTrackingService(tracking, items, timer, SqliteUndoStore(database))
    return service, tracking, timer


def test_sqlite_service_undo_is_idempotent(tmp_path: Path) -> None:
    service, repo, _clock = _service(tmp_path)
    token = service.mark_seen(VIEWER, _ref())
    assert repo.get("1", _ref()).seen_at == WHEN
    service.undo(VIEWER, token)
    assert repo.get("1", _ref()).seen_at is None
    service.follow(VIEWER, _ref(), True)
    service.undo(VIEWER, token)
    assert repo.get("1", _ref()).followed is True
    assert repo.get("1", _ref()).seen_at is None


def test_sqlite_undo_rejects_other_viewer_without_consuming(tmp_path: Path) -> None:
    service, repo, _clock = _service(tmp_path)
    token = service.snooze(VIEWER, _ref(), None)
    with pytest.raises(InvalidInputError):
        service.undo(OTHER_VIEWER, token)
    assert repo.get("1", _ref()).snooze is not None
    service.undo(VIEWER, token)
    assert repo.get("1", _ref()).snooze is None


def test_sqlite_undo_expires_after_fifteen_minutes(tmp_path: Path) -> None:
    clock = _Clock(WHEN)
    service, repo, timer = _service(tmp_path, clock=clock)
    token = service.dismiss_inbox(VIEWER, _ref())
    timer.advance(UNDO_TTL)
    with pytest.raises(InvalidInputError):
        service.undo(VIEWER, token)
    assert repo.get("1", _ref()).inbox_dismissed_at == WHEN


def test_sqlite_undo_missing_token(tmp_path: Path) -> None:
    service, _repo, _clock = _service(tmp_path)
    with pytest.raises(InvalidInputError):
        service.undo(VIEWER, UndoToken("missing"))


def test_sqlite_service_restore_and_draft_hide(tmp_path: Path) -> None:
    service, repo, _clock = _service(tmp_path, draft=True)
    service.dismiss_inbox(VIEWER, _ref(), ("mention",))
    saved = repo.get("1", _ref())
    assert saved.inbox_dismissed_while_draft is True
    service.restore_inbox(VIEWER, _ref())
    assert repo.get("1", _ref()).inbox_dismissed_at is None
    service.dismiss_review(VIEWER, _ref())
    service.restore_review(VIEWER, _ref())
    assert repo.get("1", _ref()).review_dismissed_at is None
    service.mark_review(VIEWER, _ref(), ReviewMark.PARTIAL)
    assert repo.get("1", _ref()).review_mark is ReviewMark.PARTIAL
