from datetime import UTC, datetime, timedelta

from dev_workbench.domain import (
    FrozenClock,
    ItemFilter,
    MemorySyncStateRepository,
    MemoryWorkItemRepository,
    PullRequest,
    SyncState,
    SyncStatus,
)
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
    Mergeable,
    Part,
    RepoRef,
    ScopeName,
    Summary,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 5, 0, tzinfo=UTC)
LATER = WHEN + timedelta(minutes=10)
HEAD = CommitSha("abcdef1")
NEXT = CommitSha("abcdef2")
AUTHOR = Account(forge="github", id="1", login="octo")
REF = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
OTHER = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)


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


def test_frozen_clock_returns_given_utc() -> None:
    now = FrozenClock(WHEN).now()
    assert now == WHEN
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


def test_sync_state_is_separated_by_owner() -> None:
    repo = MemorySyncStateRepository()
    repo.save("a", ScopeName.AUTHORED, SyncState(resume_cursor="a1"))
    repo.save("b", ScopeName.AUTHORED, SyncState(resume_cursor="b1"))
    repo.record("a", SyncStatus(scope=ScopeName.AUTHORED, last_success_at=WHEN, fetched=1))
    repo.record("b", SyncStatus(scope=ScopeName.AUTHORED, last_success_at=WHEN, fetched=2))
    assert repo.load("a", ScopeName.AUTHORED).resume_cursor == "a1"
    assert repo.load("b", ScopeName.AUTHORED).resume_cursor == "b1"
    assert repo.load("c", ScopeName.AUTHORED) == SyncState()
    assert [status.fetched for status in repo.statuses("a")] == [1]
    assert [status.fetched for status in repo.statuses("b")] == [2]


def test_apply_is_atomic_when_later_patch_fails() -> None:
    repo = MemoryWorkItemRepository()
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


def test_new_item_requires_summary() -> None:
    repo = MemoryWorkItemRepository()
    try:
        repo.apply((_patch(files=Fetched(Files(files=()), WHEN, HEAD)),))
    except InvalidInputError as err:
        assert "SUMMARY" in str(err)
    else:
        raise AssertionError("expected InvalidInputError")


def test_stale_patch_does_not_overwrite_newer_summary() -> None:
    repo = MemoryWorkItemRepository()
    repo.apply((_patch(summary=Fetched(_summary(title="new"), LATER, HEAD)),))
    repo.apply((_patch(summary=Fetched(_summary(title="old"), WHEN, HEAD)),))
    item = repo.get(REF)
    assert item is not None
    assert item.summary.title == "new"


def test_head_change_hides_old_files_and_checks() -> None:
    repo = MemoryWorkItemRepository()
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


def test_stale_head_patch_does_not_overwrite_current_head_files() -> None:
    repo = MemoryWorkItemRepository()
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


def test_commit_scope_run_returns_disappeared_members() -> None:
    repo = MemoryWorkItemRepository()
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


def test_find_open_by_files_ignores_stale_head_index() -> None:
    repo = MemoryWorkItemRepository()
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


def test_query_filters_missing_pending_and_unknown() -> None:
    repo = MemoryWorkItemRepository()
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


def test_forget_removes_cache_and_scope_membership() -> None:
    repo = MemoryWorkItemRepository()
    repo.apply((_patch(summary=Fetched(_summary(), WHEN, HEAD)),))
    repo.add_to_scope(ScopeName.AUTHORED, frozenset({REF}))
    repo.forget((REF,))
    assert repo.get(REF) is None
    assert repo.scopes_of(REF) == frozenset()
