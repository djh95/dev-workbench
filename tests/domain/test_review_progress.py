from datetime import UTC, datetime, timedelta

from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.review_progress import ReviewProgress
from dev_workbench.domain.shared.enums import ItemKind, ItemState, ReviewStatus, ScopeName
from dev_workbench.domain.shared.parts import ChangedFile, Files, Reviews, Summary
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
NOW = WHEN + timedelta(hours=1)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME, watched_paths={REPO: ("src",)})
POLICY = RepoPolicy()
HEAD = CommitSha("abcdef1")
REF = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
FILES = Files(files=(ChangedFile(path="src/app.py", additions=1, deletions=0),))
REVIEWS = Reviews(reviews=())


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


def _pr(**overrides: object) -> PullRequest:
    values: dict[str, object] = {
        "ref": REF,
        "summary": _summary(),
        "files": FILES,
        "reviews": REVIEWS,
    }
    values.update(overrides)
    return PullRequest(**values)  # type: ignore[arg-type]


def _tracking() -> UserTracking:
    return UserTracking(owner_id="1", ref=REF)


def test_of_accepts_previous_and_scopes() -> None:
    progress = ReviewProgress.of(
        _pr(),
        VIEWER,
        _tracking(),
        POLICY,
        NOW,
        previous=None,
        scopes=frozenset({ScopeName.PATH_SCAN}),
    )
    assert progress is not None
    assert progress.matched_files[0].path == "src/app.py"


def test_missing_reviews_keeps_previous_and_marks_syncing() -> None:
    previous = ReviewProgress(
        status=ReviewStatus.PARTIAL,
        my_turn=True,
        since=WHEN,
        last_reviewed_sha=HEAD,
    )
    progress = ReviewProgress.of(
        _pr(reviews=None),
        VIEWER,
        _tracking(),
        POLICY,
        NOW,
        previous=previous,
        scopes=frozenset({ScopeName.PATH_SCAN}),
    )
    assert progress is not None
    assert progress.status is ReviewStatus.PARTIAL
    assert progress.my_turn is True
    assert progress.syncing is True
    assert progress.last_reviewed_sha == HEAD


def test_missing_files_does_not_drop_previous_queue_row() -> None:
    previous = ReviewProgress(
        status=ReviewStatus.WAITING_AUTHOR,
        my_turn=False,
        since=WHEN,
        possible_match=True,
    )
    progress = ReviewProgress.of(
        _pr(files=None),
        VIEWER,
        _tracking(),
        POLICY,
        NOW,
        previous=previous,
        scopes=frozenset(),
    )
    assert progress is not None
    assert progress.status is ReviewStatus.WAITING_AUTHOR
    assert progress.syncing is True
    assert progress.possible_match is True


def test_missing_reviews_without_previous_is_not_unreviewed() -> None:
    progress = ReviewProgress.of(
        _pr(reviews=None),
        VIEWER,
        _tracking(),
        POLICY,
        NOW,
        scopes=frozenset({ScopeName.PATH_SCAN}),
    )
    assert progress is not None
    assert progress.status is not ReviewStatus.UNREVIEWED
    assert progress.syncing is True


def test_closed_pr_is_closed() -> None:
    progress = ReviewProgress.of(
        _pr(summary=_summary(state=ItemState.MERGED, closed_at=NOW)),
        VIEWER,
        _tracking(),
        POLICY,
        NOW,
    )
    assert progress is not None
    assert progress.status is ReviewStatus.CLOSED
    assert progress.my_turn is False


def test_review_dismiss_is_ignored() -> None:
    progress = ReviewProgress.of(
        _pr(),
        VIEWER,
        _tracking().dismiss_review(WHEN),
        POLICY,
        NOW,
    )
    assert progress is not None
    assert progress.status is ReviewStatus.IGNORED
