from datetime import UTC, datetime, timedelta

from dev_workbench.domain.issue import Issue
from dev_workbench.domain.memory import MemoryWorkItemRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.related import RelationKind, related_of
from dev_workbench.domain.shared import (
    Account,
    Activities,
    Activity,
    ActivityKind,
    ChangedFile,
    CommitSha,
    Fetched,
    Files,
    ItemKind,
    ItemPatch,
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
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
LATER = WHEN + timedelta(minutes=5)
HEAD = CommitSha("abcdef1")
NEXT = CommitSha("abcdef2")
AUTHOR = Account(forge="github", id="1", login="octo")


def _ref(number: int, kind: ItemKind = ItemKind.PULL_REQUEST, repo: RepoRef = REPO) -> ItemRef:
    return ItemRef(repo=repo, kind=kind, number=number)


def _summary(
    *,
    title: str = "t",
    body: str = "b",
    state: ItemState = ItemState.OPEN,
    head: CommitSha | None = HEAD,
) -> Summary:
    return Summary(
        title=title,
        body=body,
        url="https://example.com/item",
        author=AUTHOR,
        state=state,
        created_at=WHEN,
        updated_at=WHEN,
        head_sha=head,
    )


def _store(
    repo: MemoryWorkItemRepository,
    item: PullRequest | Issue,
    *,
    files: Fetched[Files] | None = None,
    reviews: Fetched[Reviews] | None = None,
    activities: Fetched[Activities] | None = None,
    links: Fetched[Links] | None = None,
) -> None:
    repo.apply(
        (
            ItemPatch(
                ref=item.ref,
                summary=Fetched(item.summary, WHEN, item.summary.head_sha),
                files=files,
                reviews=reviews,
                activities=activities,
                links=links,
            ),
        )
    )


def test_explicit_links_are_bidirectional_and_keep_cached_title() -> None:
    items = MemoryWorkItemRepository()
    issue = Issue(ref=_ref(7, ItemKind.ISSUE), summary=_summary(title="bug", head=None))
    pr = PullRequest(ref=_ref(1), summary=_summary(title="fix"))
    _store(items, issue)
    _store(
        items,
        pr,
        links=Fetched(
            Links(items=(Link(kind=LinkKind.FIXES, source=pr.ref, target=issue.ref),)),
            WHEN,
        ),
    )
    loaded = items.get(pr.ref)
    assert loaded is not None
    found = related_of(loaded, items)
    assert [(row.kind, row.ref, row.title) for row in found] == [
        (RelationKind.EXPLICIT, issue.ref, "bug")
    ]
    loaded_issue = items.get(issue.ref)
    assert loaded_issue is not None
    reverse = related_of(loaded_issue, items)
    assert reverse[0].ref == pr.ref
    assert reverse[0].reason.code == "related.explicit.fixes"


def test_mentions_parse_title_body_comments_and_reviews() -> None:
    items = MemoryWorkItemRepository()
    mentioned = Issue(ref=_ref(9, ItemKind.ISSUE), summary=_summary(title="nine", head=None))
    reviewed = Issue(ref=_ref(8, ItemKind.ISSUE), summary=_summary(title="eight", head=None))
    cross = Issue(
        ref=_ref(3, ItemKind.ISSUE, OTHER_REPO),
        summary=_summary(title="cross", head=None),
    )
    pr = PullRequest(ref=_ref(1), summary=_summary(title="see #9", body="also octo/other#3"))
    _store(items, mentioned)
    _store(items, reviewed)
    _store(items, cross)
    _store(
        items,
        pr,
        activities=Fetched(
            Activities(
                items=(
                    Activity(
                        id="c1",
                        kind=ActivityKind.COMMENT,
                        actor=AUTHOR,
                        at=WHEN,
                        body="dup of #9",
                    ),
                )
            ),
            WHEN,
        ),
        reviews=Fetched(
            Reviews(
                reviews=(
                    Review(
                        id="r1",
                        author=AUTHOR,
                        kind=ReviewKind.COMMENTED,
                        commit_sha=HEAD,
                        submitted_at=WHEN,
                        body="https://github.com/octo/demo/issues/8",
                    ),
                ),
                threads=(
                    Thread(
                        id="t1",
                        path="a.py",
                        resolved=False,
                        comments=(ThreadComment(author=AUTHOR, at=WHEN, body="follow #8"),),
                        url="https://example.com/t1",
                    ),
                ),
            ),
            WHEN,
        ),
    )
    loaded = items.get(pr.ref)
    assert loaded is not None
    found = related_of(loaded, items)
    assert {(row.ref, row.title, row.kind) for row in found} == {
        (mentioned.ref, "nine", RelationKind.MENTION),
        (reviewed.ref, "eight", RelationKind.MENTION),
        (cross.ref, "cross", RelationKind.MENTION),
    }


def test_uncached_unknown_mention_is_not_treated_as_issue() -> None:
    items = MemoryWorkItemRepository()
    pr = PullRequest(ref=_ref(1), summary=_summary(body="needs #42"))
    _store(items, pr)
    loaded = items.get(pr.ref)
    assert loaded is not None
    assert related_of(loaded, items) == ()


def test_cached_pr_resolves_unknown_mention_to_that_pr() -> None:
    items = MemoryWorkItemRepository()
    current = PullRequest(ref=_ref(1), summary=_summary(body="needs #42"))
    mentioned = PullRequest(ref=_ref(42), summary=_summary(title="forty-two"))
    _store(items, current)
    loaded = items.get(current.ref)
    assert loaded is not None
    assert related_of(loaded, items) == ()
    _store(items, mentioned)
    found = related_of(loaded, items)
    assert len(found) == 1
    assert found[0].kind is RelationKind.MENTION
    assert found[0].ref == mentioned.ref
    assert found[0].title == "forty-two"


def test_uncached_pull_url_still_resolves_as_pr() -> None:
    items = MemoryWorkItemRepository()
    pr = PullRequest(
        ref=_ref(1),
        summary=_summary(body="see https://github.com/octo/demo/pull/42"),
    )
    _store(items, pr)
    loaded = items.get(pr.ref)
    assert loaded is not None
    found = related_of(loaded, items)
    assert len(found) == 1
    assert found[0].ref == _ref(42)
    assert found[0].title is None


def test_shared_files_use_index_and_cap_at_five() -> None:
    items = MemoryWorkItemRepository()
    current = PullRequest(ref=_ref(1), summary=_summary())
    _store(
        items,
        current,
        files=Fetched(
            Files(files=(ChangedFile(path="a.py", additions=1, deletions=0),)), WHEN, HEAD
        ),
    )
    for number in range(2, 9):
        other = PullRequest(ref=_ref(number), summary=_summary(title=f"p{number}"))
        _store(
            items,
            other,
            files=Fetched(
                Files(files=(ChangedFile(path="a.py", additions=1, deletions=0),)),
                WHEN,
                HEAD,
            ),
        )
    loaded = items.get(current.ref)
    assert loaded is not None
    found = related_of(loaded, items)
    assert len(found) == 5
    assert all(row.kind is RelationKind.SHARED_FILES for row in found)
    assert all(row.ref != current.ref for row in found)


def test_shared_files_ignore_stale_head_index() -> None:
    items = MemoryWorkItemRepository()
    current = PullRequest(ref=_ref(1), summary=_summary())
    stale = PullRequest(ref=_ref(2), summary=_summary(title="stale"))
    files = Fetched(Files(files=(ChangedFile(path="a.py", additions=1, deletions=0),)), WHEN, HEAD)
    _store(items, current, files=files)
    _store(items, stale, files=files)
    items.apply(
        (
            ItemPatch(
                ref=stale.ref,
                summary=Fetched(_summary(title="stale", head=NEXT), LATER, NEXT),
            ),
        )
    )
    loaded = items.get(current.ref)
    assert loaded is not None
    assert related_of(loaded, items) == ()


def test_duplicate_target_keeps_explicit_over_mention_and_files() -> None:
    items = MemoryWorkItemRepository()
    other = PullRequest(ref=_ref(2), summary=_summary(title="other"))
    current = PullRequest(ref=_ref(1), summary=_summary(body="see #2"))
    files = Fetched(Files(files=(ChangedFile(path="a.py", additions=1, deletions=0),)), WHEN, HEAD)
    _store(items, other, files=files)
    _store(
        items,
        current,
        files=files,
        links=Fetched(
            Links(items=(Link(kind=LinkKind.REFERENCES, source=current.ref, target=other.ref),)),
            WHEN,
        ),
    )
    loaded = items.get(current.ref)
    assert loaded is not None
    found = related_of(loaded, items)
    assert len(found) == 1
    assert found[0].kind is RelationKind.EXPLICIT
    assert found[0].ref == other.ref
