from datetime import UTC, datetime, timedelta
from pathlib import Path

from dev_workbench.domain import ItemFilter, PullRequest
from dev_workbench.domain.shared import (
    UNKNOWN,
    Account,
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
    Link,
    LinkKind,
    Links,
    Mergeable,
    Part,
    RepoRef,
    ScopeName,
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
AUTHOR = Account(forge="github", id="1", login="octo")
REF = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
OTHER = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)
ISSUE = ItemRef(repo=REPO, kind=ItemKind.ISSUE, number=3)


def _summary(**overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": "t",
        "body": "b",
        "url": "https://example.com/1",
        "author": AUTHOR,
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


def test_query_filters_missing_pending_and_unknown(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(), WHEN, HEAD),
                checks=Fetched(Checks(CheckState.PENDING, UNKNOWN), WHEN, HEAD),
            ),
            _patch(OTHER, summary=Fetched(_summary(), WHEN, HEAD)),
        )
    )
    missing = repo.query(ItemFilter(missing_parts=frozenset({Part.REVIEWS})))
    assert {item.ref for item in missing} == {REF, OTHER}
    pending = repo.query(ItemFilter(pending_checks_only=True))
    assert [item.ref for item in pending] == [REF]
    unknown = repo.query(ItemFilter(mergeable_unknown_only=True))
    assert [item.ref for item in unknown] == [REF]


def test_query_filters_scope_stale_and_outdated_parts(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(updated_at=LATER), LATER, HEAD),
                files=Fetched(Files(files=(ChangedFile("a.py", 1, 0),)), WHEN, HEAD),
            ),
            _patch(OTHER, summary=Fetched(_summary(), WHEN, HEAD)),
        )
    )
    repo.add_to_scope(ScopeName.AUTHORED, frozenset({REF}))
    scoped = repo.query(ItemFilter(scope=ScopeName.AUTHORED))
    assert [item.ref for item in scoped] == [REF]
    stale = repo.query(ItemFilter(stale_parts=frozenset({Part.FILES}), stale_before=LATER))
    assert [item.ref for item in stale] == [REF]
    outdated = repo.query(ItemFilter(outdated_parts=frozenset({Part.FILES})))
    assert [item.ref for item in outdated] == [REF]


def test_query_can_load_selected_parts(tmp_path: Path) -> None:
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
    found = repo.query(ItemFilter(), frozenset({Part.FILES}))
    assert len(found) == 1
    item = found[0]
    assert isinstance(item, PullRequest)
    assert item.files is not None
    assert item.checks is None


def test_purge_closed_and_stale_files_respect_keep(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(
                    _summary(state=ItemState.CLOSED, closed_at=WHEN, updated_at=WHEN),
                    WHEN,
                    HEAD,
                ),
                files=Fetched(Files(files=(ChangedFile("a.py", 1, 0),)), WHEN, HEAD),
            ),
            _patch(
                OTHER,
                summary=Fetched(_summary(), WHEN, HEAD),
                files=Fetched(Files(files=(ChangedFile("b.py", 1, 0),)), WHEN, HEAD),
            ),
        )
    )
    assert repo.purge_stale_files(LATER, frozenset({OTHER})) == 1
    kept = repo.get(OTHER)
    assert isinstance(kept, PullRequest)
    assert kept.files is not None
    purged = repo.get(REF)
    assert isinstance(purged, PullRequest)
    assert purged.files is None
    assert repo.purge_closed(LATER, frozenset()) == 1
    assert repo.get(REF) is None
    assert repo.get(OTHER) is not None


def test_commit_scope_run_returns_disappeared_members(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(summary=Fetched(_summary(), WHEN, HEAD)),
            _patch(OTHER, summary=Fetched(_summary(), WHEN, HEAD)),
        )
    )
    repo.stage_scope_members(ScopeName.AUTHORED, "run-1", frozenset({REF, OTHER}))
    assert repo.commit_scope_run(ScopeName.AUTHORED, "run-1") == frozenset()
    repo.stage_scope_members(ScopeName.AUTHORED, "run-2", frozenset({REF}))
    disappeared = repo.commit_scope_run(ScopeName.AUTHORED, "run-2")
    assert disappeared == frozenset({OTHER})
    assert repo.scopes_of(REF) == frozenset({ScopeName.AUTHORED})
    assert repo.scopes_of(OTHER) == frozenset()


def test_find_open_by_files_ignores_stale_head_index(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(), WHEN, HEAD),
                files=Fetched(Files(files=(ChangedFile("a.py", 1, 0),)), WHEN, HEAD),
            ),
        )
    )
    assert [item.ref for item in repo.find_open_by_files(REPO, frozenset({"a.py"}))] == [REF]
    repo.apply((_patch(summary=Fetched(_summary(head_sha=NEXT), LATER, NEXT)),))
    assert repo.find_open_by_files(REPO, frozenset({"a.py"})) == ()


def test_links_of_returns_edges_for_source_or_target(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    edge = Link(kind=LinkKind.FIXES, source=REF, target=ISSUE)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(), WHEN, HEAD),
                links=Fetched(Links(items=(edge,)), WHEN, None),
            ),
        )
    )
    assert repo.links_of(REF) == (edge,)
    assert repo.links_of(ISSUE) == (edge,)


def test_forget_removes_cache_scope_and_links(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    edge = Link(kind=LinkKind.FIXES, source=REF, target=ISSUE)
    repo.apply(
        (
            _patch(
                summary=Fetched(_summary(), WHEN, HEAD),
                links=Fetched(Links(items=(edge,)), WHEN, None),
            ),
        )
    )
    repo.add_to_scope(ScopeName.AUTHORED, frozenset({REF}))
    repo.forget((REF,))
    assert repo.get(REF) is None
    assert repo.scopes_of(REF) == frozenset()
    assert repo.links_of(REF) == ()
    assert repo.links_of(ISSUE) == ()
