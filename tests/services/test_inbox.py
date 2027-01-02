from datetime import UTC, datetime, timedelta

from dev_workbench.domain.issue import Issue
from dev_workbench.domain.memory import MemoryWorkItemRepository
from dev_workbench.domain.memory_tracking import MemoryTrackingRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared import (
    Account,
    Activities,
    Activity,
    ActivityKind,
    Checks,
    CheckState,
    Fetched,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Mergeable,
    RepoRef,
    Reviews,
    Summary,
    Thread,
    ThreadComment,
    Turn,
)
from dev_workbench.domain.viewer import Viewer
from dev_workbench.services.inbox import (
    InboxEntry,
    InboxGroup,
    LocalInboxService,
    MyPrInboxSource,
    ReplyInboxSource,
    ReviewInboxSource,
    WatchInboxSource,
    default_inbox_sources,
)
from dev_workbench.services.my_prs import ItemCard, LocalMyPullRequestsService
from dev_workbench.services.review import MemoryReviewService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
LATER = WHEN + timedelta(hours=1)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="local", me=ME)


class _Clock:
    def now(self) -> datetime:
        return LATER


class _Catalog:
    def repos(self) -> tuple[RepoRef, ...]:
        return (REPO,)

    def policy(self, repo: RepoRef) -> RepoPolicy:
        del repo
        return RepoPolicy()


def _summary(
    *,
    author: Account = OTHER,
    title: str = "t",
    body: str = "hello",
    assignees: tuple[Account, ...] = (),
    draft: bool = False,
) -> Summary:
    return Summary(
        title=title,
        body=body,
        url="https://example.com/1",
        author=author,
        state=ItemState.OPEN,
        created_at=WHEN,
        updated_at=WHEN,
        assignees=assignees,
        is_draft=draft,
    )


def _store_issue(
    items: MemoryWorkItemRepository,
    number: int,
    *,
    author: Account = OTHER,
    body: str = "hello",
    assignees: tuple[Account, ...] = (),
    activities: Activities | None = None,
) -> Issue:
    ref = ItemRef(repo=REPO, kind=ItemKind.ISSUE, number=number)
    item = Issue(ref=ref, summary=_summary(author=author, body=body, assignees=assignees))
    items.apply(
        (
            ItemPatch(
                ref=ref,
                summary=Fetched(item.summary, WHEN),
                activities=None if activities is None else Fetched(activities, WHEN),
            ),
        )
    )
    loaded = items.get(ref)
    assert isinstance(loaded, Issue)
    return loaded


def _store_pr(
    items: MemoryWorkItemRepository,
    number: int,
    *,
    author: Account = ME,
    body: str = "hello",
    reviews: Reviews | None = None,
    activities: Activities | None = None,
    draft: bool = False,
) -> PullRequest:
    ref = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number)
    item = PullRequest(ref=ref, summary=_summary(author=author, body=body, draft=draft))
    items.apply(
        (
            ItemPatch(
                ref=ref,
                summary=Fetched(item.summary, WHEN, item.summary.head_sha),
                checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN),
                reviews=Fetched(reviews or Reviews(reviews=()), WHEN),
                activities=Fetched(activities or Activities(items=()), WHEN),
            ),
        )
    )
    loaded = items.get(ref)
    assert isinstance(loaded, PullRequest)
    return loaded


def _service(
    items: MemoryWorkItemRepository, tracking: MemoryTrackingRepository
) -> LocalInboxService:
    catalog = _Catalog()
    clock = _Clock()
    my_prs = LocalMyPullRequestsService(items, catalog, clock, tracking)
    review = MemoryReviewService(items, tracking, catalog, clock)
    return LocalInboxService(
        default_inbox_sources(items, tracking, catalog, my_prs, review),
        items,
        tracking,
        catalog,
        clock,
    )


def test_reply_group_covers_mention_thread_and_unanswered_comment() -> None:
    items = MemoryWorkItemRepository()
    mentioned = _store_issue(items, 1, body="please look @me")
    mine = _store_issue(
        items,
        2,
        author=ME,
        activities=Activities(
            items=(
                Activity(
                    id="c1",
                    kind=ActivityKind.COMMENT,
                    actor=OTHER,
                    at=LATER,
                    body="ping",
                ),
            )
        ),
    )
    threaded = _store_pr(
        items,
        3,
        author=OTHER,
        reviews=Reviews(
            reviews=(),
            threads=(
                Thread(
                    id="t1",
                    path="a.py",
                    resolved=False,
                    comments=(
                        ThreadComment(author=ME, at=WHEN, body="nits"),
                        ThreadComment(author=OTHER, at=LATER, body="done?"),
                    ),
                    url="https://example.com/t1",
                ),
            ),
        ),
    )
    found = ReplyInboxSource(items, _Catalog()).entries(VIEWER, LATER)
    assert {entry.card.ref for entry in found} == {mentioned.ref, mine.ref, threaded.ref}
    assert all(entry.group is InboxGroup.REPLY for entry in found)
    assert all(entry.card.reasons for entry in found)


def test_same_item_appears_once_in_highest_group() -> None:
    items = MemoryWorkItemRepository()
    tracking = MemoryTrackingRepository()
    pr = _store_pr(items, 1, author=ME, body="need @me")
    entries = _service(items, tracking).inbox(VIEWER)
    matched = [entry for entry in entries if entry.card.ref == pr.ref]
    assert len(matched) == 1
    assert matched[0].group is InboxGroup.REPLY
    codes = {reason.code for reason in matched[0].card.reasons}
    assert "mentioned" in codes
    assert "my_prs" in codes or "participated" in codes


def test_groups_follow_inbox_priority() -> None:
    items = MemoryWorkItemRepository()
    tracking = MemoryTrackingRepository()
    reply = _store_issue(items, 1, body="@me")
    mine = _store_pr(items, 2, author=ME)
    watch = _store_issue(items, 3, assignees=(ME,))
    entries = _service(items, tracking).inbox(VIEWER)
    groups = [entry.group for entry in entries]
    assert groups == sorted(groups, key=lambda group: list(InboxGroup).index(group))
    refs = {entry.card.ref: entry.group for entry in entries}
    assert refs[reply.ref] is InboxGroup.REPLY
    assert refs[mine.ref] is InboxGroup.MY_PRS
    assert refs[watch.ref] is InboxGroup.WATCH


def test_hidden_items_stay_out_until_only_hidden() -> None:
    items = MemoryWorkItemRepository()
    tracking = MemoryTrackingRepository()
    issue = _store_issue(items, 1, body="@me")
    tracking.save(tracking.get(VIEWER.owner_id, issue.ref).dismiss_inbox(WHEN))
    service = _service(items, tracking)
    assert service.inbox(VIEWER) == ()
    hidden = service.inbox(VIEWER, only_hidden=True)
    assert len(hidden) == 1
    assert hidden[0].card.ref == issue.ref


def test_watch_source_includes_assigned_items() -> None:
    items = MemoryWorkItemRepository()
    tracking = MemoryTrackingRepository()
    assigned = _store_issue(items, 4, assignees=(ME,))
    found = WatchInboxSource(items, tracking, _Catalog()).entries(VIEWER, LATER)
    assert [entry.card.ref for entry in found] == [assigned.ref]
    assert found[0].card.reasons[0].code == "assigned"


def test_sources_can_be_injected() -> None:
    issue = _store_issue(items := MemoryWorkItemRepository(), 9)

    class _Fixed:
        def entries(self, viewer: Viewer, now: datetime) -> tuple[InboxEntry, ...]:
            del viewer, now
            card = ItemCard(
                ref=issue.ref,
                title="x",
                url="https://example.com/9",
                status="watch",
                turn=Turn.ME,
                reasons=(),
                since=WHEN,
                updated_at=WHEN,
            )
            return (InboxEntry(InboxGroup.WATCH, card),)

    tracking = MemoryTrackingRepository()
    service = LocalInboxService((_Fixed(),), items, tracking, _Catalog(), _Clock())
    found = service.inbox(VIEWER)
    assert len(found) == 1
    assert found[0].card.ref == issue.ref
    assert MyPrInboxSource is not None
    assert ReviewInboxSource is not None
