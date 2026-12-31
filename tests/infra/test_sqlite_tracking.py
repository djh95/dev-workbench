from datetime import UTC, datetime, timedelta
from pathlib import Path

from dev_workbench.domain.shared.enums import ItemKind, ItemState, ReviewMark
from dev_workbench.domain.shared.parts import Fetched, ItemPatch, Summary
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.tracking import SqliteTrackingRepository
from dev_workbench.infra.db.work_items import SqliteWorkItemRepository

WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
REPO = RepoRef("github", "octo", "demo")
REF = ItemRef(REPO, ItemKind.PULL_REQUEST, 1)
HEAD = CommitSha("abcdef1")
AUTHOR = Account("github", "2", "other")


def _repo(tmp_path: Path) -> SqliteTrackingRepository:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    return SqliteTrackingRepository(database)


def test_sqlite_tracking_returns_default_and_round_trips(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert repo.get("1", REF) == UserTracking(owner_id="1", ref=REF)
    saved = (
        UserTracking(owner_id="1", ref=REF)
        .mark_seen(WHEN)
        .dismiss_inbox(WHEN, ("mention",), while_draft=True)
        .set_followed(True)
        .set_review_mark(ReviewMark.DONE, HEAD, WHEN)
    )
    repo.save(saved)
    loaded = repo.get("1", REF)
    assert loaded.seen_at == WHEN
    assert loaded.inbox_dismissed_while_draft is True
    assert loaded.false_positives == ("mention",)
    assert loaded.followed is True
    assert loaded.review_mark is ReviewMark.DONE
    restored = loaded.restore_inbox()
    repo.save(restored)
    assert repo.get("1", REF).inbox_dismissed_at is None
    assert repo.all("1")[REF].followed is True
    assert repo.all("2") == {}


def test_forget_does_not_delete_tracking(tmp_path: Path) -> None:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    tracking = SqliteTrackingRepository(database)
    items = SqliteWorkItemRepository(database)
    tracking.save(UserTracking(owner_id="1", ref=REF).set_followed(True))
    items.apply(
        (
            ItemPatch(
                ref=REF,
                summary=Fetched(
                    Summary(
                        title="t",
                        body="b",
                        url="https://example.com/1",
                        author=AUTHOR,
                        state=ItemState.OPEN,
                        created_at=WHEN,
                        updated_at=WHEN,
                        head_sha=HEAD,
                        head_committed_at=WHEN,
                    ),
                    WHEN,
                    HEAD,
                ),
            ),
        )
    )
    items.forget((REF,))
    assert items.get(REF) is None
    assert tracking.get("1", REF).followed is True


def test_sqlite_tracking_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "workbench.sqlite"
    database = Database(path)
    apply_migrations(database)
    SqliteTrackingRepository(database).save(
        UserTracking(owner_id="1", ref=REF).snooze_until(WHEN + timedelta(hours=2), WHEN)
    )
    reopened = SqliteTrackingRepository(Database(path))
    snooze = reopened.get("1", REF).snooze
    assert snooze is not None
    assert snooze.until == WHEN + timedelta(hours=2)
