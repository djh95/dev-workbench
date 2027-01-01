import json
from datetime import UTC, datetime
from pathlib import Path

from dev_workbench.app import query_review_queue_json, render_review_handoff
from dev_workbench.domain.shared import (
    Account,
    Activities,
    ChangedFile,
    Checks,
    CheckState,
    CommitSha,
    Fetched,
    Files,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Mergeable,
    RepoRef,
    Reviews,
    Summary,
)
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.catalog import ConfiguredCatalog
from dev_workbench.infra.clock import UtcClock
from dev_workbench.infra.config import parse_local_config
from dev_workbench.infra.db.connection import Database, ReadonlyDatabase
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.tracking import SqliteTrackingRepository
from dev_workbench.infra.db.work_items import SqliteWorkItemRepository
from dev_workbench.services.review import MemoryReviewService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME, watched_paths={REPO: ("src",)})


def _seed(path: Path) -> None:
    database = Database(path)
    apply_migrations(database)
    SqliteWorkItemRepository(database).apply(
        (
            ItemPatch(
                ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
                summary=Fetched(
                    Summary(
                        title="review me",
                        body="b",
                        url="https://example.com/1",
                        author=OTHER,
                        state=ItemState.OPEN,
                        created_at=WHEN,
                        updated_at=WHEN,
                        head_sha=HEAD,
                        head_committed_at=WHEN,
                    ),
                    WHEN,
                    HEAD,
                ),
                files=Fetched(
                    Files(files=(ChangedFile(path="src/a.py", additions=1, deletions=0),)),
                    WHEN,
                    HEAD,
                ),
                checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN, HEAD),
                reviews=Fetched(Reviews(reviews=()), WHEN),
                activities=Fetched(Activities(items=()), WHEN),
            ),
        )
    )
    database.close()


def test_readonly_review_queue_matches_service(tmp_path: Path) -> None:
    db_path = tmp_path / "workbench.sqlite"
    _seed(db_path)
    payload = json.loads(
        query_review_queue_json(data_dir=tmp_path, database_path=db_path, viewer=VIEWER)
    )
    database = ReadonlyDatabase(db_path)
    service = MemoryReviewService(
        SqliteWorkItemRepository(database),
        SqliteTrackingRepository(database),
        ConfiguredCatalog(parse_local_config({})),
        UtcClock(),
    )
    rows = service.queue(VIEWER)
    assert payload["format_version"] == 1
    assert [item["number"] for item in payload["items"]] == [row.card.ref.number for row in rows]
    assert [item["status"] for item in payload["items"]] == [row.card.status for row in rows]
    assert payload["items"][0]["head_sha"] == "abcdef1"
    database.close()


def test_review_handoff_cli_reads_local_database(tmp_path: Path) -> None:
    db_path = tmp_path / "workbench.sqlite"
    _seed(db_path)
    text = render_review_handoff(
        data_dir=tmp_path,
        database_path=db_path,
        viewer=VIEWER,
        repo="octo/demo",
        number=1,
    )
    assert "- 头提交：abcdef1" in text
    assert "src/a.py" in text
    assert "不可信输入" in text


def test_missing_database_does_not_create_writable_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite"
    try:
        query_review_queue_json(data_dir=tmp_path, database_path=missing, viewer=VIEWER)
    except FileNotFoundError as err:
        assert "本地数据库不存在" in str(err)
    else:
        raise AssertionError("missing database should fail")
    assert not missing.exists()
