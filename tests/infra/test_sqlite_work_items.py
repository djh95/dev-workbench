from datetime import UTC, datetime, timedelta
from pathlib import Path

from dev_workbench.domain import PullRequest
from dev_workbench.domain.shared import (
    ChangedFile,
    Checks,
    CheckState,
    CommitSha,
    Fetched,
    Files,
    InvalidInputError,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Mergeable,
    Part,
    RepoRef,
    Summary,
)
from dev_workbench.infra.db.connection import Database
from dev_workbench.infra.db.migrate import apply_migrations
from dev_workbench.infra.db.work_items import SqliteWorkItemRepository

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 5, 0, tzinfo=UTC)
LATER = WHEN + timedelta(minutes=10)
HEAD = CommitSha("abcdef1")
NEXT = CommitSha("abcdef2")
REF = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
OTHER = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)


def _summary(**overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": "t",
        "body": "b",
        "url": "https://example.com/1",
        "author": None,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
        "head_sha": HEAD,
        "head_committed_at": WHEN,
    }
    values.update(overrides)
    return Summary(**values)  # type: ignore[arg-type]


def _patch(ref: ItemRef = REF, **parts: object) -> ItemPatch:
    return ItemPatch(ref=ref, **parts)  # type: ignore[arg-type]


def _repo(tmp_path: Path) -> SqliteWorkItemRepository:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    return SqliteWorkItemRepository(database)


def test_apply_is_atomic_when_later_patch_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    try:
        repo.apply(
            (
                _patch(summary=Fetched(_summary(), WHEN, HEAD)),
                _patch(OTHER, files=Fetched(Files(files=()), WHEN, HEAD)),
            )
        )
    except InvalidInputError as err:
        assert "SUMMARY" in str(err)
    else:
        raise AssertionError("expected InvalidInputError")
    assert repo.get(REF) is None
    assert repo.get(OTHER) is None


def test_shallow_patch_does_not_overwrite_details(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(), WHEN, HEAD),
                files=Fetched(Files(files=(ChangedFile("a.py", 1, 0),)), WHEN, HEAD),
            ),
        )
    )
    repo.apply((_patch(summary=Fetched(_summary(title="later"), LATER, HEAD)),))
    item = repo.get(REF)
    assert isinstance(item, PullRequest)
    assert item.summary.title == "later"
    assert item.files is not None
    assert item.files.files[0].path == "a.py"


def test_stale_patch_does_not_overwrite_newer_summary(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply((_patch(summary=Fetched(_summary(title="new"), LATER, HEAD)),))
    repo.apply((_patch(summary=Fetched(_summary(title="old"), WHEN, HEAD)),))
    item = repo.get(REF)
    assert item is not None
    assert item.summary.title == "new"


def test_head_change_hides_old_files_and_checks(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(), WHEN, HEAD),
                files=Fetched(Files(files=(ChangedFile("a.py", 1, 0),)), WHEN, HEAD),
                checks=Fetched(Checks(CheckState.PASSED, Mergeable.CLEAN), WHEN, HEAD),
            ),
        )
    )
    repo.apply((_patch(summary=Fetched(_summary(head_sha=NEXT), LATER, NEXT)),))
    item = repo.get(REF)
    assert isinstance(item, PullRequest)
    assert item.files is None
    assert item.checks is None
    stamps = repo.stamps((REF,))[REF]
    assert stamps[Part.FILES].head_sha == HEAD
    assert stamps[Part.CHECKS].head_sha == HEAD


def test_stale_head_patch_does_not_overwrite_current_head_files(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(head_sha=NEXT), LATER, NEXT),
                files=Fetched(Files(files=(ChangedFile("new.py", 1, 0),)), LATER, NEXT),
            ),
        )
    )
    repo.apply((_patch(files=Fetched(Files(files=(ChangedFile("old.py", 1, 0),)), LATER, HEAD)),))
    item = repo.get(REF)
    assert isinstance(item, PullRequest)
    assert item.files is not None
    assert item.files.files[0].path == "new.py"


def test_forget_removes_cached_item(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply((_patch(summary=Fetched(_summary(), WHEN, HEAD)),))
    repo.forget((REF,))
    assert repo.get(REF) is None
    assert repo.stamps((REF,)) == {}


def test_get_can_load_selected_parts(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(), WHEN, HEAD),
                files=Fetched(Files(files=(ChangedFile("a.py", 1, 0),)), WHEN, HEAD),
                checks=Fetched(Checks(CheckState.PASSED, Mergeable.CLEAN), WHEN, HEAD),
            ),
        )
    )
    item = repo.get(REF, frozenset({Part.FILES}))
    assert isinstance(item, PullRequest)
    assert item.files is not None
    assert item.checks is None
