from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain.memory import (
    FrozenClock,
    MemorySyncStateRepository,
    MemoryWorkItemRepository,
)
from dev_workbench.domain.ports import Batch, FetchResult, ForgeGateway
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared.enums import (
    UNKNOWN,
    CheckState,
    ItemKind,
    ItemState,
    Mergeable,
    Part,
    ScopeName,
)
from dev_workbench.domain.shared.parts import (
    Activities,
    Checks,
    Fetched,
    Files,
    ItemPatch,
    Links,
    Reviews,
    Summary,
)
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.memory_forge import MemoryForgeGateway
from dev_workbench.services.detail_refresh import DetailRefreshScope
from dev_workbench.services.sync import ScopeBatch, SyncService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
SOON = WHEN + timedelta(minutes=10)
LATE = WHEN + timedelta(minutes=20)
ME = Account(forge="github", id="1", login="me")
ALIAS = Account(forge="github", id="3", login="alias")
OTHER = Account(forge="github", id="2", login="other")
HEAD = CommitSha("abcdef1")
NEW_HEAD = CommitSha("abcdef2")
FIRST = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
SECOND = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)
VIEWER = Viewer(owner_id="owner", me=ME, aliases=(ALIAS,))
_ALL_PARTS = frozenset({Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES, Part.LINKS})


def _summary(ref: ItemRef, **overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": f"pr-{ref.number}",
        "body": "body",
        "url": f"https://example.com/{ref.number}",
        "author": ME,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
        "head_sha": HEAD,
    }
    values.update(overrides)
    return Summary(**values)  # type: ignore[arg-type]


def _full_patch(
    ref: ItemRef,
    *,
    fetched_at: datetime = WHEN,
    head: CommitSha = HEAD,
    author: Account = ME,
    **summary: object,
) -> ItemPatch:
    summary.setdefault("author", author)
    summary.setdefault("head_sha", head)
    return ItemPatch(
        ref=ref,
        summary=Fetched(_summary(ref, **summary), fetched_at, head),
        files=Fetched(Files(()), fetched_at, head),
        checks=Fetched(Checks(CheckState.PASSED, Mergeable.CLEAN), fetched_at, head),
        reviews=Fetched(Reviews(()), fetched_at),
        activities=Fetched(Activities(()), fetched_at),
        links=Fetched(Links(()), fetched_at),
    )


class RecordingForge(MemoryForgeGateway):
    def __init__(self, *, cost: int = 1) -> None:
        super().__init__(me=ME)
        self.fetch_cost = cost
        self.fetches: list[tuple[tuple[ItemRef, ...], frozenset[Part]]] = []

    def fetch(self, refs: Sequence[ItemRef], parts: frozenset[Part]) -> FetchResult:
        self.fetches.append((tuple(refs), parts))
        result = super().fetch(refs, parts)
        return FetchResult(result.patches, result.gone, result.inaccessible, self.fetch_cost)


def _ready(
    patches: tuple[ItemPatch, ...],
    *,
    members: frozenset[ItemRef] | None = None,
    now: datetime = SOON,
    cost: int = 1,
) -> tuple[DetailRefreshScope, MemoryWorkItemRepository, RecordingForge]:
    items = MemoryWorkItemRepository()
    items.apply(patches)
    kept = members if members is not None else frozenset(patch.ref for patch in patches)
    if kept:
        items.add_to_scope(ScopeName.AUTHORED, kept)
    gateway = RecordingForge(cost=cost)
    for patch in patches:
        gateway.put_item(patch)
    clock = FrozenClock(now)
    scope = DetailRefreshScope(VIEWER, items, clock)
    return scope, items, gateway


def test_missing_parts_are_fetched_for_authored_open_pull_requests() -> None:
    shallow = ItemPatch(ref=FIRST, summary=Fetched(_summary(FIRST), WHEN, HEAD))
    scope, _items, gateway = _ready((shallow,))
    gateway.put_item(_full_patch(FIRST, fetched_at=SOON))
    batch = scope.next_batch(gateway, None, None)
    assert gateway.fetches == [((FIRST,), _ALL_PARTS)]
    found = batch.batch.items[0]
    assert found.files is not None
    assert found.checks is not None
    assert found.reviews is not None


def test_fresh_complete_parts_are_not_refetched() -> None:
    scope, _items, gateway = _ready((_full_patch(FIRST),), now=SOON)
    batch = scope.next_batch(gateway, None, None)
    assert gateway.fetches == []
    assert batch.batch.items == ()


def test_missing_links_are_fetched_when_other_parts_are_fresh() -> None:
    patch = _full_patch(FIRST)
    without_links = ItemPatch(
        ref=FIRST,
        summary=patch.summary,
        files=patch.files,
        checks=patch.checks,
        reviews=patch.reviews,
        activities=patch.activities,
    )
    scope, items, gateway = _ready((without_links,), now=SOON)
    found = items.get(FIRST)
    assert isinstance(found, PullRequest)
    assert found.links is None
    scope.next_batch(gateway, None, None)
    assert gateway.fetches == [((FIRST,), frozenset({Part.LINKS}))]


@pytest.mark.parametrize(
    ("now", "expect_fetch"),
    [(SOON, False), (LATE, True)],
)
def test_authored_checks_and_reviews_refresh_after_ttl(now: datetime, expect_fetch: bool) -> None:
    scope, _items, gateway = _ready((_full_patch(FIRST),), now=now)
    scope.next_batch(gateway, None, None)
    if expect_fetch:
        assert gateway.fetches == [((FIRST,), frozenset({Part.CHECKS, Part.REVIEWS}))]
    else:
        assert gateway.fetches == []


@pytest.mark.parametrize(
    ("checks", "parts"),
    [
        (Checks(CheckState.PENDING, Mergeable.CLEAN), frozenset({Part.CHECKS})),
        (Checks(CheckState.PASSED, UNKNOWN), frozenset({Part.CHECKS})),
    ],
)
def test_pending_or_unknown_checks_are_refetched(checks: Checks, parts: frozenset[Part]) -> None:
    patch = _full_patch(FIRST)
    stale = ItemPatch(
        ref=FIRST,
        summary=patch.summary,
        files=patch.files,
        checks=Fetched(checks, WHEN, HEAD),
        reviews=patch.reviews,
        activities=patch.activities,
        links=patch.links,
    )
    scope, _items, gateway = _ready((stale,))
    scope.next_batch(gateway, None, None)
    assert gateway.fetches == [((FIRST,), parts)]


def test_outdated_reviews_are_refetched_when_summary_is_newer() -> None:
    patch = _full_patch(FIRST)
    items = MemoryWorkItemRepository()
    items.apply((patch,))
    items.add_to_scope(ScopeName.AUTHORED, frozenset({FIRST}))
    newer = ItemPatch(
        ref=FIRST,
        summary=Fetched(_summary(FIRST, updated_at=SOON), SOON, HEAD),
    )
    items.apply((newer,))
    gateway = RecordingForge()
    gateway.put_item(patch)
    scope = DetailRefreshScope(VIEWER, items, FrozenClock(SOON))
    scope.next_batch(gateway, None, None)
    assert gateway.fetches == [
        ((FIRST,), frozenset({Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES, Part.LINKS}))
    ]


def test_head_change_refetches_files_and_checks() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_full_patch(FIRST),))
    items.add_to_scope(ScopeName.AUTHORED, frozenset({FIRST}))
    items.apply(
        (
            ItemPatch(
                ref=FIRST,
                summary=Fetched(
                    _summary(FIRST, head_sha=NEW_HEAD, updated_at=SOON), SOON, NEW_HEAD
                ),
            ),
        )
    )
    gateway = RecordingForge()
    gateway.put_item(_full_patch(FIRST, fetched_at=SOON, head=NEW_HEAD, updated_at=SOON))
    scope = DetailRefreshScope(VIEWER, items, FrozenClock(SOON))
    scope.next_batch(gateway, None, None)
    fetched_parts = gateway.fetches[0][1]
    assert Part.FILES in fetched_parts
    assert Part.CHECKS in fetched_parts


def test_other_authors_are_not_refreshed() -> None:
    other = ItemPatch(ref=FIRST, summary=Fetched(_summary(FIRST, author=OTHER), WHEN, HEAD))
    scope, _items, gateway = _ready((other,), members=frozenset({FIRST}))
    scope.next_batch(gateway, None, None)
    assert gateway.fetches == []


def test_alias_authored_pull_requests_are_refreshed() -> None:
    shallow = ItemPatch(ref=FIRST, summary=Fetched(_summary(FIRST, author=ALIAS), WHEN, HEAD))
    scope, _items, gateway = _ready((shallow,))
    gateway.put_item(_full_patch(FIRST, fetched_at=SOON, author=ALIAS))
    scope.next_batch(gateway, None, None)
    assert gateway.fetches[0][0] == (FIRST,)


def test_disappeared_members_are_rechecked_with_summary() -> None:
    patch = _full_patch(SECOND)
    scope, items, gateway = _ready((patch,), members=frozenset())
    gateway.put_item(_full_patch(SECOND, fetched_at=SOON, state=ItemState.MERGED, closed_at=SOON))
    batch = scope.next_batch(gateway, None, None)
    assert gateway.fetches == [((SECOND,), frozenset({Part.SUMMARY}))]
    items.apply(batch.batch.items)
    found = items.get(SECOND)
    assert found is not None
    assert found.summary.state is ItemState.MERGED


def test_round_stops_at_cost_budget() -> None:
    patches = tuple(
        ItemPatch(
            ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number),
            summary=Fetched(
                _summary(ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number)),
                WHEN,
                HEAD,
            ),
        )
        for number in range(1, 61)
    )
    scope, _items, gateway = _ready(patches, cost=1)
    scope.next_batch(gateway, None, None)
    assert len(gateway.fetches) == 50


def test_round_stops_at_item_budget() -> None:
    patches = tuple(
        ItemPatch(
            ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number),
            summary=Fetched(
                _summary(ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number)),
                WHEN,
                HEAD,
            ),
        )
        for number in range(1, 102)
    )
    scope, _items, gateway = _ready(patches, cost=0)
    scope.next_batch(gateway, None, None)
    assert len(gateway.fetches) == 100


def test_gone_disappeared_member_is_reported() -> None:
    patch = _full_patch(SECOND)
    scope, _items, gateway = _ready((patch,), members=frozenset())
    gateway.mark_gone(SECOND)
    batch = scope.next_batch(gateway, None, None)
    assert batch.gone == (SECOND,)
    assert batch.batch.items == ()


def test_inaccessible_disappeared_member_keeps_patch_empty() -> None:
    patch = _full_patch(SECOND)
    scope, items, gateway = _ready((patch,), members=frozenset())
    gateway.mark_inaccessible(SECOND)
    batch = scope.next_batch(gateway, None, None)
    assert batch.inaccessible == (SECOND,)
    assert items.get(SECOND) is not None


def test_clock_rollback_refetches_ttl_parts() -> None:
    future = WHEN + timedelta(minutes=5)
    scope, _items, gateway = _ready((_full_patch(FIRST, fetched_at=future),), now=WHEN)
    scope.next_batch(gateway, None, None)
    assert gateway.fetches == [((FIRST,), frozenset({Part.CHECKS, Part.REVIEWS}))]


def test_sync_service_applies_detail_refresh_after_authored_run() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_full_patch(FIRST), _full_patch(SECOND)))
    items.add_to_scope(ScopeName.AUTHORED, frozenset({FIRST, SECOND}))
    gateway = MemoryForgeGateway(me=ME)
    gateway.put_item(_full_patch(FIRST, fetched_at=LATE))
    gateway.put_item(_full_patch(SECOND, fetched_at=LATE, state=ItemState.MERGED, closed_at=LATE))
    clock = FrozenClock(LATE)
    detail = DetailRefreshScope(VIEWER, items, clock)

    class AuthoredOnce:
        name = ScopeName.AUTHORED
        interval = timedelta(minutes=5)
        enumerates_all = True

        def next_batch(
            self, gateway: ForgeGateway, since: datetime | None, cursor: str | None
        ) -> ScopeBatch:
            del gateway, since, cursor
            patch = _full_patch(FIRST, fetched_at=LATE)
            return ScopeBatch(Batch((patch,), None, cost=1), frozenset({FIRST}))

    service = SyncService(
        VIEWER,
        gateway,
        items,
        MemorySyncStateRepository(),
        clock,
        [AuthoredOnce(), detail],
    )
    service.run_once()
    gone = items.get(SECOND)
    assert gone is not None
    assert gone.summary.state is ItemState.MERGED
    refreshed = items.get(FIRST, frozenset({Part.CHECKS, Part.REVIEWS}))
    assert isinstance(refreshed, PullRequest)
    assert refreshed.checks is not None
    stamps = items.stamps((FIRST,))[FIRST]
    assert stamps[Part.CHECKS].fetched_at == LATE
