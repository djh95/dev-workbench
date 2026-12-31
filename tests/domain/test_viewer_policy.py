from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain import Blocker, PullRequest, RepoPolicy, Viewer
from dev_workbench.domain.shared import (
    Account,
    Activities,
    Activity,
    ActivityKind,
    ChangedFile,
    Files,
    InvalidInputError,
    ItemKind,
    ItemRef,
    ItemState,
    Reason,
    RepoRef,
    Review,
    ReviewKind,
    Reviews,
    Summary,
    Thread,
    ThreadComment,
    Turn,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
ME = Account(forge="github", id="1", login="me")
ALIAS = Account(forge="github", id="2", login="alias")
OTHER = Account(forge="github", id="3", login="other")
BOT = Account(forge="github", id="4", login="dependabot", is_bot=True)
LISTED_BOT = Account(forge="github", id="5", login="ci-bot")
VIEWER = Viewer(owner_id="local", me=ME, aliases=(ALIAS,))
POLICY = RepoPolicy(bot_logins=frozenset({"ci-bot"}))


def _summary(
    *,
    author: Account | None = OTHER,
    body: str = "hello",
    assignees: tuple[Account, ...] = (),
) -> Summary:
    return Summary(
        title="t",
        body=body,
        url="https://example.com/1",
        author=author,
        state=ItemState.OPEN,
        created_at=WHEN,
        updated_at=WHEN,
        assignees=assignees,
    )


def _pr(**kwargs: object) -> PullRequest:
    return PullRequest(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
        summary=_summary(),
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.mark.parametrize(
    ("account", "expected"),
    [(ME, True), (ALIAS, True), (OTHER, False), (None, False)],
)
def test_viewer_owns_me_and_aliases(account: Account | None, expected: bool) -> None:
    assert VIEWER.owns(account) is expected


@pytest.mark.parametrize(
    ("patterns", "path", "matched"),
    [
        (("src",), "src/app.py", True),
        (("src/",), "src", True),
        (("src",), "src2/app.py", False),
        (("docs/*.md",), "docs/readme.md", True),
        (("docs/*.md",), "docs/guide/readme.md", False),
        (("src",), "lib/app.py", False),
    ],
)
def test_matched_paths_prefix_or_glob(patterns: tuple[str, ...], path: str, matched: bool) -> None:
    viewer = Viewer(
        owner_id="local",
        me=ME,
        watched_paths={REPO: patterns},
    )
    files = Files(files=(ChangedFile(path=path, additions=1, deletions=0),))
    result = viewer.matched_paths(REPO, files)
    assert bool(result) is matched


def test_matched_paths_ignores_other_repo() -> None:
    other = RepoRef(forge="github", owner="octo", name="other")
    viewer = Viewer(owner_id="local", me=ME, watched_paths={REPO: ("src",)})
    files = Files(files=(ChangedFile(path="src/app.py", additions=1, deletions=0),))
    assert viewer.matched_paths(other, files) == ()


@pytest.mark.parametrize(
    ("account", "expected"),
    [
        (BOT, True),
        (Account(forge="github", id="5", login="ci-bot"), True),
        (OTHER, False),
        (None, False),
    ],
)
def test_repo_policy_is_bot(account: Account | None, expected: bool) -> None:
    assert POLICY.is_bot(account) is expected


def test_blocker_requires_utc() -> None:
    with pytest.raises(InvalidInputError, match="UTC"):
        Blocker(
            reason=Reason(code="draft"),
            turn=Turn.ME,
            since=datetime(2026, 12, 30, 12, 0),  # noqa: DTZ001  # 覆盖拒绝 naive 时间
        )


def test_involves_author_assignee_activity_and_mention() -> None:
    authored = PullRequest(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
        summary=_summary(author=ALIAS),
    )
    assigned = PullRequest(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2),
        summary=_summary(assignees=(ME,)),
    )
    commented = PullRequest(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=3),
        summary=_summary(),
        activities=Activities(
            items=(Activity(id="a1", kind=ActivityKind.COMMENT, actor=ME, at=WHEN, body="ok"),)
        ),
    )
    mentioned = PullRequest(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=4),
        summary=_summary(body="please look @me"),
    )
    unrelated = _pr()
    assert authored.involves(VIEWER)
    assert assigned.involves(VIEWER)
    assert commented.involves(VIEWER)
    assert mentioned.involves(VIEWER)
    assert not unrelated.involves(VIEWER)


def test_involves_review_request() -> None:
    pr = _pr(reviews=Reviews(reviews=(), requested=(ME,)))
    assert pr.involves(VIEWER)


@pytest.mark.parametrize(
    ("author", "body", "involves", "human_mention"),
    [
        (OTHER, "please look @me", True, True),
        (OTHER, "please look @alias", True, True),
        (BOT, "please look @me", True, False),
        (LISTED_BOT, "please look @me", True, False),
        (OTHER, "no mention", False, False),
    ],
)
def test_involves_review_body_mention(
    author: Account, body: str, involves: bool, human_mention: bool
) -> None:
    pr = _pr(
        reviews=Reviews(
            reviews=(
                Review(
                    id="r1",
                    author=author,
                    kind=ReviewKind.COMMENTED,
                    commit_sha=None,
                    submitted_at=WHEN,
                    body=body,
                ),
            )
        )
    )
    assert pr.involves(VIEWER) is involves
    mention = pr.last_mention(VIEWER, POLICY)
    assert (mention is not None) is human_mention


@pytest.mark.parametrize(
    ("author", "body", "involves", "human_mention"),
    [
        (OTHER, "thread @me", True, True),
        (BOT, "thread @me", True, False),
        (LISTED_BOT, "thread @me", True, False),
    ],
)
def test_involves_thread_body_mention(
    author: Account, body: str, involves: bool, human_mention: bool
) -> None:
    pr = _pr(
        reviews=Reviews(
            reviews=(),
            threads=(
                Thread(
                    id="t1",
                    path="a.py",
                    resolved=False,
                    comments=(ThreadComment(author=author, at=WHEN, body=body),),
                    url="https://example.com/t",
                ),
            ),
        )
    )
    assert pr.involves(VIEWER) is involves
    mention = pr.last_mention(VIEWER, POLICY)
    assert (mention is not None) is human_mention


def test_bot_activity_mention_involves_but_is_not_last_mention() -> None:
    pr = _pr(
        activities=Activities(
            items=(
                Activity(
                    id="bot",
                    kind=ActivityKind.COMMENT,
                    actor=BOT,
                    at=WHEN,
                    body="@me from bot",
                ),
            )
        )
    )
    assert pr.involves(VIEWER)
    assert pr.last_mention(VIEWER, POLICY) is None


def test_last_mention_skips_bots_and_takes_latest() -> None:
    later = WHEN + timedelta(hours=1)
    latest = WHEN + timedelta(hours=2)
    pr = PullRequest(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
        summary=_summary(body="hi @me"),
        activities=Activities(
            items=(
                Activity(
                    id="bot",
                    kind=ActivityKind.COMMENT,
                    actor=BOT,
                    at=later,
                    body="@me from bot",
                    url="https://example.com/bot",
                ),
                Activity(
                    id="human",
                    kind=ActivityKind.COMMENT,
                    actor=OTHER,
                    at=later,
                    body="ping @alias",
                    url="https://example.com/c",
                ),
            )
        ),
        reviews=Reviews(
            reviews=(
                Review(
                    id="r1",
                    author=OTHER,
                    kind=ReviewKind.COMMENTED,
                    commit_sha=None,
                    submitted_at=latest,
                    body="see @me",
                    url="https://example.com/r",
                ),
            ),
            threads=(
                Thread(
                    id="t1",
                    path="a.py",
                    resolved=False,
                    comments=(
                        ThreadComment(
                            author=OTHER,
                            at=WHEN + timedelta(minutes=30),
                            body="@me thread",
                            url="https://example.com/t",
                        ),
                    ),
                    url="https://example.com/t",
                ),
            ),
        ),
    )
    mention = pr.last_mention(VIEWER, POLICY)
    assert mention is not None
    assert mention.at == latest
    assert mention.url == "https://example.com/r"


def test_last_human_activity_skips_bots() -> None:
    later = WHEN + timedelta(hours=1)
    pr = _pr(
        activities=Activities(
            items=(
                Activity(id="h", kind=ActivityKind.COMMENT, actor=OTHER, at=WHEN),
                Activity(id="b", kind=ActivityKind.COMMENT, actor=BOT, at=later),
            )
        )
    )
    activity = pr.last_human_activity(POLICY)
    assert activity is not None
    assert activity.id == "h"


def test_unfetched_parts_are_distinct_from_empty() -> None:
    unfetched = _pr()
    empty = _pr(activities=Activities(items=()), reviews=Reviews(reviews=()))
    assert unfetched.activities is None
    assert unfetched.reviews is None
    assert empty.activities is not None
    assert empty.activities.items == ()
    assert empty.reviews is not None
    assert empty.reviews.reviews == ()
    assert unfetched.last_human_activity(POLICY) is None
    assert empty.last_human_activity(POLICY) is None
    assert unfetched.last_mention(VIEWER, POLICY) is None
    assert empty.last_mention(VIEWER, POLICY) is None
    assert not unfetched.involves(VIEWER)
    assert not empty.involves(VIEWER)
