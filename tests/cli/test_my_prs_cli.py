import json
from datetime import UTC, datetime
from pathlib import Path

from dev_workbench.app import query_my_prs_json, render_push_handoff
from dev_workbench.domain.memory import FrozenClock
from dev_workbench.domain.shared import (
    Account,
    Activities,
    Checks,
    CheckState,
    CommitSha,
    Fetched,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Mergeable,
    RepoRef,
    Review,
    ReviewKind,
    Reviews,
    Summary,
)
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.catalog import ConfiguredCatalog
from dev_workbench.infra.config import parse_local_config
from dev_workbench.infra.db.connection import Database, DatabaseError, ReadonlyDatabase
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.work_items import SqliteWorkItemRepository
from dev_workbench.services.my_prs import LocalMyPullRequestsService, MyPrQuery, MyPrScope

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME)


def _seed(path: Path) -> None:
    database = Database(path)
    apply_migrations(database)
    repo = SqliteWorkItemRepository(database)
    repo.apply(
        (
            ItemPatch(
                ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
                summary=Fetched(
                    Summary(
                        title="ready",
                        body="b",
                        url="https://example.com/1",
                        author=ME,
                        state=ItemState.OPEN,
                        created_at=WHEN,
                        updated_at=WHEN,
                        head_sha=HEAD,
                        head_committed_at=WHEN,
                    ),
                    WHEN,
                    HEAD,
                ),
                checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN, HEAD),
                reviews=Fetched(
                    Reviews(
                        reviews=(
                            Review(
                                id="ok",
                                author=OTHER,
                                kind=ReviewKind.APPROVED,
                                commit_sha=HEAD,
                                submitted_at=WHEN,
                            ),
                        )
                    ),
                    WHEN,
                ),
                activities=Fetched(Activities(items=()), WHEN),
            ),
            ItemPatch(
                ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2),
                summary=Fetched(
                    Summary(
                        title="waiting",
                        body="b",
                        url="https://example.com/2",
                        author=ME,
                        state=ItemState.OPEN,
                        created_at=WHEN,
                        updated_at=WHEN,
                        head_sha=HEAD,
                        head_committed_at=WHEN,
                    ),
                    WHEN,
                    HEAD,
                ),
                checks=Fetched(Checks(CheckState.PASSED, Mergeable.CLEAN), WHEN, HEAD),
                reviews=Fetched(Reviews(reviews=()), WHEN),
                activities=Fetched(Activities(items=()), WHEN),
            ),
        )
    )
    database.close()


def test_readonly_query_matches_service_filters(tmp_path: Path) -> None:
    db_path = tmp_path / "workbench.sqlite"
    _seed(db_path)
    payload = json.loads(
        query_my_prs_json(
            data_dir=tmp_path,
            database_path=db_path,
            viewer=VIEWER,
            scope=MyPrScope.NEEDS_ME.value,
        )
    )
    database = ReadonlyDatabase(db_path)
    service = LocalMyPullRequestsService(
        SqliteWorkItemRepository(database),
        ConfiguredCatalog(parse_local_config({})),
        FrozenClock(WHEN),
    )
    cards = service.list(VIEWER, MyPrQuery(scope=MyPrScope.NEEDS_ME))
    assert payload["format_version"] == 1
    assert [item["number"] for item in payload["items"]] == [card.ref.number for card in cards]
    assert [item["status"] for item in payload["items"]] == [card.status for card in cards]
    database.close()


def test_missing_database_does_not_create_writable_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite"
    try:
        query_my_prs_json(data_dir=tmp_path, database_path=missing, viewer=VIEWER)
    except FileNotFoundError as err:
        assert "本地数据库不存在" in str(err)
    else:
        raise AssertionError("missing database should fail")
    assert not missing.exists()


def test_readonly_open_cannot_write(tmp_path: Path) -> None:
    db_path = tmp_path / "workbench.sqlite"
    _seed(db_path)
    database = ReadonlyDatabase(db_path)
    try:
        with database.immediate():
            raise AssertionError("readonly write should fail")
    except DatabaseError:
        pass
    database.close()


def test_handoff_cli_reads_local_database(tmp_path: Path) -> None:
    db_path = tmp_path / "workbench.sqlite"
    _seed(db_path)
    text = render_push_handoff(
        data_dir=tmp_path,
        database_path=db_path,
        viewer=VIEWER,
        repo="octo/demo",
        number=1,
    )
    assert "abcdef1" in text
    assert "不可信输入" in text
