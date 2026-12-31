from datetime import UTC, datetime, timedelta

from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.review_progress import ReviewProgress
from dev_workbench.domain.shared.enums import (
    ActivityKind,
    ItemKind,
    ItemState,
    ReviewKind,
    ReviewMark,
    ReviewStatus,
    ScopeName,
)
from dev_workbench.domain.shared.parts import (
    Activities,
    Activity,
    ChangedFile,
    Files,
    Review,
    Reviews,
    Summary,
    Thread,
    ThreadComment,
)
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
NOW = WHEN + timedelta(hours=1)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
BOT = Account(forge="github", id="9", login="dependabot", is_bot=True)
VIEWER = Viewer(owner_id="1", me=ME, watched_paths={REPO: ("src",)})
POLICY = RepoPolicy()
HEAD = CommitSha("abcdef1")
NEXT = CommitSha("abcdef2")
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


def _review(
    *,
    kind: ReviewKind = ReviewKind.COMMENTED,
    author: Account = ME,
    sha: CommitSha | None = HEAD,
    at: datetime = WHEN,
    body: str = "",
) -> Review:
    return Review(
        id="r1",
        author=author,
        kind=kind,
        commit_sha=sha,
        submitted_at=at,
        body=body,
    )


def _of(
    pr: PullRequest,
    tracking: UserTracking | None = None,
    *,
    scopes: frozenset[ScopeName] = frozenset({ScopeName.PATH_SCAN}),
) -> ReviewProgress | None:
    return ReviewProgress.of(pr, VIEWER, tracking or _tracking(), POLICY, NOW, scopes=scopes)


def test_unreviewed_when_i_have_no_review_comment_or_mark() -> None:
    progress = _of(_pr())
    assert progress is not None
    assert progress.status is ReviewStatus.UNREVIEWED
    assert progress.my_turn is True


def test_needs_rereview_after_head_changes() -> None:
    progress = _of(
        _pr(
            summary=_summary(head_sha=NEXT, head_committed_at=NOW),
            reviews=Reviews(reviews=(_review(),)),
        )
    )
    assert progress is not None
    assert progress.status is ReviewStatus.NEEDS_REREVIEW
    assert progress.my_turn is True


def test_new_reply_on_my_thread() -> None:
    thread = Thread(
        id="t1",
        path="src/app.py",
        resolved=True,
        comments=(
            ThreadComment(author=ME, at=WHEN, body="nits"),
            ThreadComment(author=OTHER, at=NOW, body="fixed"),
        ),
        url="https://example.com/t1",
    )
    progress = _of(_pr(reviews=Reviews(reviews=(_review(),), threads=(thread,))))
    assert progress is not None
    assert progress.status is ReviewStatus.NEW_REPLY


def test_bot_reply_does_not_count_as_new_reply() -> None:
    thread = Thread(
        id="t1",
        path="src/app.py",
        resolved=True,
        comments=(
            ThreadComment(author=ME, at=WHEN, body="nits"),
            ThreadComment(author=BOT, at=NOW, body="ping"),
        ),
        url="https://example.com/t1",
    )
    progress = _of(_pr(reviews=Reviews(reviews=(_review(),), threads=(thread,))))
    assert progress is not None
    assert progress.status is ReviewStatus.PARTIAL


def test_approved_current_head() -> None:
    progress = _of(_pr(reviews=Reviews(reviews=(_review(kind=ReviewKind.APPROVED),))))
    assert progress is not None
    assert progress.status is ReviewStatus.APPROVED
    assert progress.my_turn is False


def test_waiting_author_when_changes_requested() -> None:
    progress = _of(_pr(reviews=Reviews(reviews=(_review(kind=ReviewKind.CHANGES_REQUESTED),))))
    assert progress is not None
    assert progress.status is ReviewStatus.WAITING_AUTHOR
    assert progress.my_turn is False


def test_waiting_author_when_unresolved_thread() -> None:
    thread = Thread(
        id="t1",
        path="src/app.py",
        resolved=False,
        comments=(ThreadComment(author=ME, at=WHEN, body="nits"),),
        url="https://example.com/t1",
    )
    progress = _of(_pr(reviews=Reviews(reviews=(_review(),), threads=(thread,))))
    assert progress is not None
    assert progress.status is ReviewStatus.WAITING_AUTHOR


def test_done_mark_on_current_head() -> None:
    tracking = _tracking().set_review_mark(ReviewMark.DONE, HEAD, WHEN)
    progress = _of(_pr(reviews=Reviews(reviews=(_review(),))), tracking)
    assert progress is not None
    assert progress.status is ReviewStatus.DONE
    assert progress.my_turn is False


def test_partial_when_i_commented() -> None:
    progress = _of(_pr(reviews=Reviews(reviews=(_review(),))))
    assert progress is not None
    assert progress.status is ReviewStatus.PARTIAL
    assert progress.my_turn is True


def test_path_miss_without_request_or_pin_is_ignored() -> None:
    files = Files(files=(ChangedFile(path="docs/readme.md", additions=1, deletions=0),))
    progress = _of(_pr(files=files))
    assert progress is not None
    assert progress.status is ReviewStatus.IGNORED
    assert progress.my_turn is False


def test_path_miss_keeps_requested_or_pinned() -> None:
    files = Files(files=(ChangedFile(path="docs/readme.md", additions=1, deletions=0),))
    requested = _of(_pr(files=files, reviews=Reviews(reviews=(), requested=(ME,))))
    assert requested is not None
    assert requested.status is ReviewStatus.UNREVIEWED
    pinned = _of(_pr(files=files), _tracking().set_review_pinned(True))
    assert pinned is not None
    assert pinned.status is ReviewStatus.UNREVIEWED


def test_closed_beats_ignored_and_unreviewed() -> None:
    progress = ReviewProgress.of(
        _pr(summary=_summary(state=ItemState.CLOSED, closed_at=NOW)),
        VIEWER,
        _tracking().dismiss_review(WHEN),
        POLICY,
        NOW,
    )
    assert progress is not None
    assert progress.status is ReviewStatus.CLOSED


def test_rereview_beats_approved_old_head() -> None:
    progress = _of(
        _pr(
            summary=_summary(head_sha=NEXT, head_committed_at=NOW),
            reviews=Reviews(reviews=(_review(kind=ReviewKind.APPROVED, sha=HEAD),)),
        )
    )
    assert progress is not None
    assert progress.status is ReviewStatus.NEEDS_REREVIEW


def test_comment_without_sha_rereviews_after_push() -> None:
    progress = _of(
        _pr(
            summary=_summary(head_sha=NEXT, head_committed_at=NOW),
            reviews=Reviews(reviews=()),
            activities=Activities(
                items=(
                    Activity(
                        id="c1",
                        kind=ActivityKind.COMMENT,
                        actor=ME,
                        at=WHEN,
                        body="looks close",
                    ),
                    Activity(
                        id="p1",
                        kind=ActivityKind.PUSH,
                        actor=OTHER,
                        at=NOW,
                        commit_sha=NEXT,
                    ),
                )
            ),
        )
    )
    assert progress is not None
    assert progress.status is ReviewStatus.NEEDS_REREVIEW


def test_done_mark_on_old_head_needs_rereview() -> None:
    tracking = _tracking().set_review_mark(ReviewMark.DONE, HEAD, WHEN)
    progress = _of(_pr(summary=_summary(head_sha=NEXT, head_committed_at=NOW)), tracking)
    assert progress is not None
    assert progress.status is ReviewStatus.NEEDS_REREVIEW


def test_incomplete_files_are_not_ignored() -> None:
    files = Files(
        files=(ChangedFile(path="docs/readme.md", additions=1, deletions=0),),
        complete=False,
    )
    progress = _of(_pr(files=files))
    assert progress is not None
    assert progress.status is not ReviewStatus.IGNORED
    assert progress.possible_match is True
    assert progress.status is ReviewStatus.UNREVIEWED


def test_waiting_author_mark_on_current_head() -> None:
    tracking = _tracking().set_review_mark(ReviewMark.WAITING_AUTHOR, HEAD, WHEN)
    progress = _of(_pr(), tracking)
    assert progress is not None
    assert progress.status is ReviewStatus.WAITING_AUTHOR
    assert progress.my_turn is False


def test_partial_mark_on_current_head() -> None:
    tracking = _tracking().set_review_mark(ReviewMark.PARTIAL, HEAD, WHEN)
    progress = _of(_pr(), tracking)
    assert progress is not None
    assert progress.status is ReviewStatus.PARTIAL
    assert progress.my_turn is True


def test_mention_after_last_look_is_new_reply() -> None:
    progress = _of(
        _pr(
            reviews=Reviews(reviews=(_review(),)),
            activities=Activities(
                items=(
                    Activity(
                        id="m1",
                        kind=ActivityKind.COMMENT,
                        actor=OTHER,
                        at=NOW,
                        body="please look @me",
                    ),
                )
            ),
        )
    )
    assert progress is not None
    assert progress.status is ReviewStatus.NEW_REPLY
    assert progress.my_turn is True
