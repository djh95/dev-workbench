from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain.memory import FrozenClock, MemoryWorkItemRepository
from dev_workbench.domain.memory_tracking import MemoryTrackingRepository
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared import (
    Account,
    Activities,
    ChangedFile,
    CommitSha,
    Fetched,
    Files,
    InvalidInputError,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    NotFoundError,
    RepoRef,
    ReviewMark,
    Reviews,
    Summary,
)
from dev_workbench.domain.viewer import Viewer
from dev_workbench.services.review import MemoryReviewService, ReviewRow, ReviewService
from dev_workbench.services.tracking import MemoryTrackingService, TrackingService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
NOW = WHEN + timedelta(hours=1)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME, watched_paths={REPO: ("src",)})
OTHER_VIEWER = Viewer(owner_id="2", me=OTHER)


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


def _patch(*, draft: bool = False) -> ItemPatch:
    return ItemPatch(
        ref=_ref(),
        summary=Fetched(_summary(is_draft=draft), WHEN, HEAD),
        files=Fetched(
            Files(files=(ChangedFile(path="src/app.py", additions=1, deletions=0),)),
            WHEN,
            HEAD,
        ),
        reviews=Fetched(Reviews(reviews=()), WHEN),
        activities=Fetched(Activities(items=()), WHEN),
    )


class _Catalog:
    def repos(self) -> Sequence[RepoRef]:
        return (REPO,)

    def policy(self, repo: RepoRef) -> RepoPolicy:
        return RepoPolicy()


def _tracking_service(
    *, draft: bool = False
) -> tuple[MemoryTrackingService, MemoryTrackingRepository]:
    items = MemoryWorkItemRepository()
    items.apply((_patch(draft=draft),))
    tracking = MemoryTrackingRepository()
    return MemoryTrackingService(tracking, items, FrozenClock(NOW)), tracking


def test_protocols_are_importable() -> None:
    assert TrackingService.__name__ == "TrackingService"
    assert ReviewService.__name__ == "ReviewService"
    assert ReviewRow.__name__ == "ReviewRow"


def test_tracking_service_round_trip_and_undo() -> None:
    service, repo = _tracking_service()
    token = service.mark_seen(VIEWER, _ref())
    assert repo.get("1", _ref()).seen_at == NOW
    service.undo(VIEWER, token)
    assert repo.get("1", _ref()).seen_at is None


def test_dismiss_inbox_records_draft_hide() -> None:
    service, repo = _tracking_service(draft=True)
    service.dismiss_inbox(VIEWER, _ref(), ("mention",))
    saved = repo.get("1", _ref())
    assert saved.inbox_dismissed_while_draft is True
    assert saved.false_positives == ("mention",)


def test_follow_pin_and_mark_review() -> None:
    service, repo = _tracking_service()
    service.follow(VIEWER, _ref(), True)
    service.pin_review(VIEWER, _ref(), True)
    service.mark_review(VIEWER, _ref(), ReviewMark.DONE)
    saved = repo.get("1", _ref())
    assert saved.followed is True
    assert saved.review_pinned is True
    assert saved.review_mark is ReviewMark.DONE
    assert saved.marked_sha == HEAD


def test_undo_rejects_other_viewer() -> None:
    service, repo = _tracking_service()
    token = service.snooze(VIEWER, _ref(), None)
    with pytest.raises(InvalidInputError):
        service.undo(OTHER_VIEWER, token)
    assert repo.get("1", _ref()).snooze is not None
    service.undo(VIEWER, token)
    assert repo.get("1", _ref()).snooze is None


def test_missing_item_raises_not_found() -> None:
    service, _repo = _tracking_service()
    with pytest.raises(NotFoundError):
        service.dismiss_inbox(VIEWER, _ref(9))


def test_review_queue_lists_path_match() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_patch(),))
    service = MemoryReviewService(items, MemoryTrackingRepository(), _Catalog(), FrozenClock(NOW))
    rows = service.queue(VIEWER)
    assert len(rows) == 1
    assert rows[0].matched_files[0].path == "src/app.py"
    assert rows[0].card.ref == _ref()


def test_review_queue_hides_drafts_by_default() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_patch(draft=True),))
    service = MemoryReviewService(items, MemoryTrackingRepository(), _Catalog(), FrozenClock(NOW))
    assert service.queue(VIEWER) == ()
    assert len(service.queue(VIEWER, include_drafts=True)) == 1
