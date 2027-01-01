from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from dev_workbench.domain.memory import FrozenClock, MemoryWorkItemRepository
from dev_workbench.domain.memory_tracking import MemoryTrackingRepository
from dev_workbench.domain.repo_policy import RepoPolicy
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
    ReviewMark,
    Reviews,
    ScopeName,
    Summary,
)
from dev_workbench.domain.viewer import Viewer
from dev_workbench.services.review import MemoryReviewService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
NOW = WHEN + timedelta(hours=1)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME, watched_paths={REPO: ("src",)})


def _ref(number: int = 1) -> ItemRef:
    return ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number)


def _summary(**overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": "t",
        "body": "body",
        "url": "https://example.com/1",
        "author": OTHER,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
        "head_sha": HEAD,
        "head_committed_at": WHEN,
    }
    values.update(overrides)
    return Summary(**values)  # type: ignore[arg-type]


def _files(count: int = 1) -> Files:
    return Files(
        files=tuple(
            ChangedFile(path=f"src/f{index}.py", additions=2, deletions=1) for index in range(count)
        )
    )


def _patch(*, number: int = 1, draft: bool = False, files: int = 1) -> ItemPatch:
    return ItemPatch(
        ref=_ref(number),
        summary=Fetched(_summary(is_draft=draft), WHEN, HEAD),
        files=Fetched(_files(files), WHEN, HEAD),
        checks=Fetched(Checks(state=CheckState.PASSED, mergeable=Mergeable.CLEAN), WHEN, HEAD),
        reviews=Fetched(Reviews(reviews=()), WHEN),
        activities=Fetched(Activities(items=()), WHEN),
    )


class _Catalog:
    def __init__(self, large_change_files: int = 50) -> None:
        self._large = large_change_files

    def repos(self) -> Sequence[RepoRef]:
        return (REPO,)

    def policy(self, repo: RepoRef) -> RepoPolicy:
        return RepoPolicy(large_change_files=self._large)


def _service(
    *patches: ItemPatch, large_change_files: int = 50, path_scan: bool = False
) -> tuple[MemoryReviewService, MemoryTrackingRepository]:
    items = MemoryWorkItemRepository()
    items.apply(patches)
    if path_scan:
        items.add_to_scope(ScopeName.PATH_SCAN, frozenset(patch.ref for patch in patches))
    tracking = MemoryTrackingRepository()
    service = MemoryReviewService(items, tracking, _Catalog(large_change_files), FrozenClock(NOW))
    return service, tracking


def test_queue_defaults_to_my_turn_and_hides_drafts() -> None:
    service, _tracking = _service(_patch(), _patch(number=2, draft=True))
    rows = service.queue(VIEWER)
    assert [row.card.ref.number for row in rows] == [1]
    assert len(service.queue(VIEWER, include_drafts=True)) == 2


def test_queue_all_includes_items_not_my_turn() -> None:
    service, tracking = _service(_patch())
    service.mark_review(VIEWER, forge="github", owner="octo", name="demo", number=1, mark="done")
    assert service.queue(VIEWER) == ()
    rows = service.queue(VIEWER, only_mine=False)
    assert len(rows) == 1
    assert rows[0].card.status == "done"
    assert tracking.get("1", _ref()).review_mark is ReviewMark.DONE


def test_large_change_is_flagged() -> None:
    service, _tracking = _service(_patch(files=3), large_change_files=2)
    rows = service.queue(VIEWER)
    assert rows[0].large_change is True
    assert rows[0].change_lines == 9
    assert rows[0].checks is CheckState.PASSED


def test_dismiss_hides_from_default_queue() -> None:
    service, tracking = _service(_patch())
    service.dismiss_review(VIEWER, forge="github", owner="octo", name="demo", number=1)
    assert service.queue(VIEWER) == ()
    shown = service.queue(VIEWER, only_mine=False)
    assert shown[0].card.status == "ignored"
    service.restore_review(VIEWER, forge="github", owner="octo", name="demo", number=1)
    assert len(service.queue(VIEWER)) == 1
    assert tracking.get("1", _ref()).review_dismissed_at is None


def test_pin_adds_item_outside_watched_paths() -> None:
    other_paths = Viewer(owner_id="1", me=ME, watched_paths={REPO: ("docs",)})
    service, tracking = _service(_patch())
    assert service.queue(other_paths) == ()
    service.pin_review(other_paths, forge="github", owner="octo", name="demo", number=1, on=True)
    rows = service.queue(other_paths)
    assert len(rows) == 1
    assert rows[0].review_pinned is True
    assert tracking.get("1", _ref()).review_pinned is True


def test_missing_files_stays_possible_match() -> None:
    patch = ItemPatch(
        ref=_ref(),
        summary=Fetched(_summary(), WHEN, HEAD),
        reviews=Fetched(Reviews(reviews=()), WHEN),
        activities=Fetched(Activities(items=()), WHEN),
    )
    service, _tracking = _service(patch, path_scan=True)
    rows = service.queue(VIEWER)
    assert len(rows) == 1
    assert rows[0].possible_match is True
    assert rows[0].card.status != "ignored"
    assert rows[0].syncing is True


def test_missing_reviews_does_not_count_as_unreviewed() -> None:
    patch = ItemPatch(
        ref=_ref(),
        summary=Fetched(_summary(), WHEN, HEAD),
        files=Fetched(_files(), WHEN, HEAD),
        activities=Fetched(Activities(items=()), WHEN),
    )
    service, _tracking = _service(patch)
    rows = service.queue(VIEWER)
    assert len(rows) == 1
    assert rows[0].syncing is True
    assert rows[0].card.status != "unreviewed"
