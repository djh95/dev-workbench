from datetime import UTC, datetime

import pytest

from dev_workbench.domain import Issue, PullRequest, RepoPolicy, Viewer
from dev_workbench.domain.relevance import (
    FollowedSignal,
    KeywordSignal,
    MentionedSignal,
    ParticipatedSignal,
    ReferencedSignal,
    RelevanceContext,
    SameFileSignal,
    WatchedPathSignal,
    default_relevance_signals,
)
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
    Link,
    LinkKind,
    Links,
    RepoRef,
    Review,
    ReviewKind,
    Reviews,
    Summary,
    Thread,
    ThreadComment,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
OTHER_REPO = RepoRef(forge="github", owner="octo", name="other")
WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="3", login="other")
BOT = Account(forge="github", id="4", login="dependabot", is_bot=True)
VIEWER = Viewer(owner_id="local", me=ME)
MY_PR = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
THEIR_PR = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)
THEIR_ISSUE = ItemRef(repo=REPO, kind=ItemKind.ISSUE, number=3)


class _Catalog:
    def __init__(self, policies: dict[RepoRef, RepoPolicy] | None = None) -> None:
        self._policies = policies or {}

    def repos(self) -> tuple[RepoRef, ...]:
        return tuple(self._policies)

    def policy(self, repo: RepoRef) -> RepoPolicy:
        return self._policies.get(repo, RepoPolicy())


def _summary(*, author: Account | None = OTHER, title: str = "t", body: str = "hello") -> Summary:
    return Summary(
        title=title,
        body=body,
        url="https://example.com/1",
        author=author,
        state=ItemState.OPEN,
        created_at=WHEN,
        updated_at=WHEN,
    )


def _pr(
    ref: ItemRef = THEIR_PR,
    *,
    author: Account | None = OTHER,
    title: str = "t",
    body: str = "hello",
    files: Files | None = None,
    reviews: Reviews | None = None,
    activities: Activities | None = None,
    links: Links | None = None,
) -> PullRequest:
    return PullRequest(
        ref=ref,
        summary=_summary(author=author, title=title, body=body),
        files=files,
        reviews=reviews,
        activities=activities,
        links=links,
    )


def _issue(
    *,
    author: Account | None = OTHER,
    body: str = "hello",
    activities: Activities | None = None,
    links: Links | None = None,
) -> Issue:
    return Issue(
        ref=THEIR_ISSUE,
        summary=_summary(author=author, body=body),
        activities=activities,
        links=links,
    )


def _ctx(
    *,
    my_items: frozenset[ItemRef] | None = None,
    my_open_files: dict[RepoRef, frozenset[str]] | None = None,
    followed: frozenset[ItemRef] | None = None,
    catalog: _Catalog | None = None,
) -> RelevanceContext:
    return RelevanceContext(
        my_items=my_items or frozenset({MY_PR}),
        my_open_files=my_open_files or {},
        followed=followed or frozenset(),
        catalog=catalog or _Catalog(),
    )


def test_default_signals_cover_seven_kinds() -> None:
    assert len(default_relevance_signals()) == 7


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (_pr(author=ME), "participated"),
        (
            _pr(
                activities=Activities(
                    items=(
                        Activity(
                            id="a1",
                            kind=ActivityKind.COMMENT,
                            actor=ME,
                            at=WHEN,
                            body="ok",
                        ),
                    )
                )
            ),
            "participated",
        ),
        (
            _pr(
                reviews=Reviews(
                    reviews=(
                        Review(
                            id="r1",
                            author=ME,
                            kind=ReviewKind.COMMENTED,
                            commit_sha=None,
                            submitted_at=WHEN,
                        ),
                    )
                )
            ),
            "participated",
        ),
        (
            _pr(
                reviews=Reviews(
                    reviews=(),
                    threads=(
                        Thread(
                            id="t1",
                            path="src/app.py",
                            resolved=False,
                            comments=(ThreadComment(author=ME, at=WHEN, body="nits"),),
                            url="https://example.com/t1",
                        ),
                    ),
                )
            ),
            "participated",
        ),
        (
            _pr(
                activities=Activities(
                    items=(
                        Activity(
                            id="a1",
                            kind=ActivityKind.PUSH,
                            actor=ME,
                            at=WHEN,
                        ),
                    )
                )
            ),
            None,
        ),
        (
            _pr(
                activities=Activities(
                    items=(
                        Activity(
                            id="a2",
                            kind=ActivityKind.STATE_CHANGED,
                            actor=ME,
                            at=WHEN,
                        ),
                    )
                )
            ),
            None,
        ),
        (_pr(), None),
    ],
)
def test_participated_signal(item: PullRequest, expected: str | None) -> None:
    reason = ParticipatedSignal().match(item, VIEWER, _ctx())
    assert (None if reason is None else reason.code) == expected


@pytest.mark.parametrize(
    ("item", "policy", "expected"),
    [
        (_pr(body="please look @me"), RepoPolicy(), "mentioned"),
        (
            _pr(
                activities=Activities(
                    items=(
                        Activity(
                            id="a1",
                            kind=ActivityKind.COMMENT,
                            actor=OTHER,
                            at=WHEN,
                            body="@me ping",
                        ),
                    )
                )
            ),
            RepoPolicy(),
            "mentioned",
        ),
        (_pr(body="@me from bot", author=BOT), RepoPolicy(), None),
        (
            _pr(body="@me from listed", author=Account(forge="github", id="5", login="ci-bot")),
            RepoPolicy(bot_logins=frozenset({"ci-bot"})),
            None,
        ),
        (
            _pr(
                reviews=Reviews(
                    reviews=(
                        Review(
                            id="r1",
                            author=OTHER,
                            kind=ReviewKind.COMMENTED,
                            commit_sha=None,
                            submitted_at=WHEN,
                            body="please @me",
                        ),
                    )
                )
            ),
            RepoPolicy(),
            "mentioned",
        ),
        (_pr(body="no mention"), RepoPolicy(), None),
    ],
)
def test_mentioned_signal_skips_bots(
    item: PullRequest, policy: RepoPolicy, expected: str | None
) -> None:
    catalog = _Catalog({REPO: policy})
    reason = MentionedSignal().match(item, VIEWER, _ctx(catalog=catalog))
    assert (None if reason is None else reason.code) == expected


def test_mentioned_signal_uses_repo_policy() -> None:
    listed = Account(forge="github", id="5", login="ci-bot")
    item = _pr(body="@me", author=listed)
    catalog = _Catalog(
        {
            REPO: RepoPolicy(bot_logins=frozenset({"ci-bot"})),
            OTHER_REPO: RepoPolicy(),
        }
    )
    other = PullRequest(
        ref=ItemRef(repo=OTHER_REPO, kind=ItemKind.PULL_REQUEST, number=9),
        summary=_summary(author=listed, body="@me"),
    )
    assert MentionedSignal().match(item, VIEWER, _ctx(catalog=catalog)) is None
    reason = MentionedSignal().match(other, VIEWER, _ctx(catalog=catalog))
    assert reason is not None and reason.code == "mentioned"


def test_referenced_signal_matches_link_to_my_item() -> None:
    item = _pr(
        links=Links(
            items=(Link(kind=LinkKind.REFERENCES, source=THEIR_PR, target=MY_PR),),
        )
    )
    reason = ReferencedSignal().match(item, VIEWER, _ctx())
    assert reason is not None and reason.code == "referenced"


def test_referenced_signal_ignores_my_own_item() -> None:
    item = _pr(
        ref=MY_PR,
        author=ME,
        links=Links(
            items=(Link(kind=LinkKind.REFERENCES, source=MY_PR, target=MY_PR),),
        ),
    )
    assert ReferencedSignal().match(item, VIEWER, _ctx()) is None


def test_referenced_signal_requires_links_part() -> None:
    assert ReferencedSignal().match(_pr(), VIEWER, _ctx()) is None


def test_watched_path_signal() -> None:
    viewer = Viewer(owner_id="local", me=ME, watched_paths={REPO: ("src",)})
    item = _pr(files=Files(files=(ChangedFile(path="src/app.py", additions=1, deletions=0),)))
    reason = WatchedPathSignal().match(item, viewer, _ctx())
    assert reason is not None and reason.code == "watched_path"
    miss = _pr(files=Files(files=(ChangedFile(path="docs/a.md", additions=1, deletions=0),)))
    assert WatchedPathSignal().match(miss, viewer, _ctx()) is None
    assert WatchedPathSignal().match(_issue(), viewer, _ctx()) is None


@pytest.mark.parametrize(
    ("path", "mine", "ignored", "expected"),
    [
        ("src/app.py", frozenset({"src/app.py"}), (), "same_file"),
        ("package.json", frozenset({"package.json"}), (), None),
        ("vendor/lib.py", frozenset({"vendor/lib.py"}), ("vendor",), None),
        ("docs/a.md", frozenset({"src/app.py"}), (), None),
    ],
)
def test_same_file_signal_excludes_public_files(
    path: str, mine: frozenset[str], ignored: tuple[str, ...], expected: str | None
) -> None:
    item = _pr(files=Files(files=(ChangedFile(path=path, additions=1, deletions=0),)))
    catalog = _Catalog({REPO: RepoPolicy(ignored_paths=ignored)})
    ctx = _ctx(my_open_files={REPO: mine}, catalog=catalog)
    reason = SameFileSignal().match(item, VIEWER, ctx)
    assert (None if reason is None else reason.code) == expected


def test_same_file_signal_ignores_my_own_open_pr() -> None:
    item = _pr(
        ref=MY_PR,
        author=ME,
        files=Files(files=(ChangedFile(path="src/app.py", additions=1, deletions=0),)),
    )
    ctx = RelevanceContext(
        my_items=frozenset({MY_PR}),
        my_open_files={REPO: frozenset({"src/app.py"})},
        followed=frozenset(),
        catalog=_Catalog(),
        my_open_pr_files={MY_PR: frozenset({"src/app.py"})},
    )
    assert SameFileSignal().match(item, VIEWER, ctx) is None


def test_same_file_signal_requires_per_pr_files_for_my_open_pr() -> None:
    item = _pr(
        ref=MY_PR,
        author=ME,
        files=Files(files=(ChangedFile(path="src/app.py", additions=1, deletions=0),)),
    )
    ctx = _ctx(my_open_files={REPO: frozenset({"src/app.py"})})
    with pytest.raises(InvalidInputError, match="my_open_pr_files"):
        SameFileSignal().match(item, VIEWER, ctx)


def test_same_file_signal_matches_another_of_my_open_prs() -> None:
    other_mine = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=8)
    item = _pr(
        ref=MY_PR,
        author=ME,
        files=Files(files=(ChangedFile(path="src/app.py", additions=1, deletions=0),)),
    )
    ctx = RelevanceContext(
        my_items=frozenset({MY_PR, other_mine}),
        my_open_files={REPO: frozenset({"src/app.py"})},
        followed=frozenset(),
        catalog=_Catalog(),
        my_open_pr_files={
            MY_PR: frozenset({"src/app.py"}),
            other_mine: frozenset({"src/app.py"}),
        },
    )
    reason = SameFileSignal().match(item, VIEWER, ctx)
    assert reason is not None and reason.code == "same_file"


@pytest.mark.parametrize(
    ("title", "body", "word", "expected"),
    [
        ("Fix login", "hello", "fix", "keyword"),
        ("prefix", "hello", "fix", None),
        ("缺陷报告", "hello", "缺陷", "keyword"),
        ("hello", "这是缺陷", "缺陷", "keyword"),
        ("hello", "world", "fix", None),
    ],
)
def test_keyword_signal_english_boundary_and_cjk_substring(
    title: str, body: str, word: str, expected: str | None
) -> None:
    viewer = Viewer(owner_id="local", me=ME, keywords={REPO: (word,)})
    reason = KeywordSignal().match(_pr(title=title, body=body), viewer, _ctx())
    assert (None if reason is None else reason.code) == expected


def test_followed_signal() -> None:
    item = _pr()
    reason = FollowedSignal().match(item, VIEWER, _ctx(followed=frozenset({THEIR_PR})))
    assert reason is not None and reason.code == "followed"
    assert FollowedSignal().match(item, VIEWER, _ctx()) is None
