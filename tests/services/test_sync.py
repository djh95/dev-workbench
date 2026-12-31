from datetime import UTC, datetime, timedelta

from dev_workbench.domain.memory import (
    FrozenClock,
    MemorySyncStateRepository,
    MemoryWorkItemRepository,
)
from dev_workbench.domain.ports import Batch, ForgeGateway, SyncState
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared import (
    Account,
    Checks,
    CheckState,
    CommitSha,
    Fetched,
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
from dev_workbench.domain.shared.errors import CursorExpiredError, ForgeUnavailableError
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.memory_forge import MemoryForgeGateway
from dev_workbench.services.sync import ScopeBatch, SyncService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
LATER = WHEN + timedelta(minutes=20)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
HEAD = CommitSha("abcdef1")
FIRST = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
SECOND = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)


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


def _patch(ref: ItemRef, *, fetched_at: datetime = WHEN, **parts: object) -> ItemPatch:
    summary = parts.pop("summary", Fetched(_summary(ref), fetched_at, HEAD))
    return ItemPatch(ref=ref, summary=summary, **parts)  # type: ignore[arg-type]


class ListScope:
    def __init__(
        self,
        name: ScopeName,
        pages: list[ScopeBatch],
        *,
        enumerates_all: bool = True,
        error: Exception | None = None,
        expire_once: bool = False,
    ) -> None:
        self._name = name
        self.pages = pages
        self._enumerates_all = enumerates_all
        self.error = error
        self.expire_once = expire_once
        self.calls: list[tuple[datetime | None, str | None]] = []

    @property
    def name(self) -> ScopeName:
        return self._name

    @property
    def interval(self) -> timedelta:
        return timedelta(minutes=5)

    @property
    def enumerates_all(self) -> bool:
        return self._enumerates_all

    def next_batch(
        self, gateway: ForgeGateway, since: datetime | None, cursor: str | None
    ) -> ScopeBatch:
        del gateway
        self.calls.append((since, cursor))
        if self.error is not None:
            raise self.error
        if self.expire_once:
            self.expire_once = False
            raise CursorExpiredError("expired")
        index = 0 if cursor is None else int(cursor)
        return self.pages[index]


def _page(
    patches: tuple[ItemPatch, ...],
    *,
    cursor: str | None,
    members: frozenset[ItemRef] | None = None,
    gone: tuple[ItemRef, ...] = (),
    inaccessible: tuple[ItemRef, ...] = (),
    cost: int = 1,
    search_requests: int = 0,
) -> ScopeBatch:
    refs = members if members is not None else frozenset(patch.ref for patch in patches)
    return ScopeBatch(
        batch=Batch(patches, cursor, cost=cost, search_requests=search_requests),
        members=refs,
        gone=gone,
        inaccessible=inaccessible,
    )


def _service(
    scopes: list[ListScope],
    *,
    me: Account = ME,
    items: MemoryWorkItemRepository | None = None,
    states: MemorySyncStateRepository | None = None,
) -> tuple[SyncService, MemoryWorkItemRepository, MemorySyncStateRepository, MemoryForgeGateway]:
    gateway = MemoryForgeGateway(me)
    repo = items or MemoryWorkItemRepository()
    sync_states = states or MemorySyncStateRepository()
    service = SyncService(
        Viewer(owner_id="owner", me=ME),
        gateway,
        repo,
        sync_states,
        FrozenClock(LATER),
        scopes,
    )
    return service, repo, sync_states, gateway


def test_repeat_sync_is_idempotent() -> None:
    scope = ListScope(ScopeName.AUTHORED, [_page((_patch(FIRST),), cursor=None)])
    service, items, states, _gateway = _service([scope])
    service.run_once()
    service.run_once()
    found = items.get(FIRST)
    assert found is not None
    assert found.summary.title == "pr-1"
    assert states.load("owner", ScopeName.AUTHORED).resume_cursor is None
    assert items.scopes_of(FIRST) == frozenset({ScopeName.AUTHORED})


def test_checks_with_previous_keeps_terminal_flip() -> None:
    first = _patch(
        FIRST,
        checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN, HEAD),
    )
    pending = _patch(
        FIRST,
        fetched_at=LATER,
        checks=Fetched(Checks(CheckState.PENDING, Mergeable.CLEAN), LATER, HEAD),
    )
    scope = ListScope(ScopeName.AUTHORED, [_page((first,), cursor=None)])
    service, items, _states, _gateway = _service([scope])
    service.run_once()
    scope.pages = [_page((pending,), cursor=None)]
    service.run_once()
    found = items.get(FIRST, frozenset({Part.CHECKS}))
    assert isinstance(found, PullRequest)
    assert found.checks is not None
    assert found.checks.state is CheckState.PENDING
    assert found.checks.last_terminal_state is CheckState.FAILED


def test_one_scope_failure_does_not_block_others() -> None:
    bad = ListScope(
        ScopeName.INVOLVING_ME,
        [_page((_patch(SECOND),), cursor=None)],
        error=ForgeUnavailableError("down"),
    )
    good = ListScope(ScopeName.AUTHORED, [_page((_patch(FIRST),), cursor=None)])
    service, items, _states, _gateway = _service([bad, good])
    results = {status.scope: status for status in service.run_once()}
    assert results[ScopeName.INVOLVING_ME].error_code == "ForgeUnavailableError"
    assert results[ScopeName.AUTHORED].error_code is None
    assert items.get(FIRST) is not None
    assert items.get(SECOND) is None


def test_account_mismatch_pauses_sync() -> None:
    scope = ListScope(ScopeName.AUTHORED, [_page((_patch(FIRST),), cursor=None)])
    service, items, _states, _gateway = _service([scope], me=OTHER)
    results = service.run_once()
    assert results[0].error_code == "account_mismatch"
    assert items.get(FIRST) is None
    assert scope.calls == []


def test_gone_items_are_forgotten() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_patch(FIRST),))
    scope = ListScope(
        ScopeName.AUTHORED,
        [_page((), cursor=None, members=frozenset(), gone=(FIRST,))],
    )
    service, _repo, _states, _gateway = _service([scope], items=items)
    service.run_once()
    assert items.get(FIRST) is None


def test_inaccessible_keeps_cache() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_patch(FIRST),))
    scope = ListScope(
        ScopeName.AUTHORED,
        [_page((), cursor=None, members=frozenset(), inaccessible=(FIRST,))],
    )
    service, _repo, _states, _gateway = _service([scope], items=items)
    service.run_once()
    assert items.get(FIRST) is not None


def test_resume_uses_saved_cursor() -> None:
    pages = [
        _page((_patch(FIRST),), cursor="1"),
        _page((_patch(SECOND),), cursor=None),
    ]
    scope = ListScope(ScopeName.AUTHORED, pages)
    states = MemorySyncStateRepository()
    states.save(
        "owner",
        ScopeName.AUTHORED,
        SyncState(run_id="run-1", run_started_at=WHEN, resume_cursor="1"),
    )
    service, items, _saved, _gateway = _service([scope], states=states)
    service.run_once()
    assert scope.calls[0][1] == "1"
    assert items.get(FIRST) is None
    assert items.get(SECOND) is not None


def test_expired_cursor_restarts_run() -> None:
    scope = ListScope(
        ScopeName.AUTHORED,
        [_page((_patch(FIRST),), cursor=None)],
        expire_once=True,
    )
    service, items, states, _gateway = _service([scope])
    service.run_once()
    assert items.get(FIRST) is not None
    assert states.load("owner", ScopeName.AUTHORED).resume_cursor is None
    assert len(scope.calls) == 2


def test_cost_and_search_requests_are_summed() -> None:
    scope = ListScope(
        ScopeName.INVOLVING_ME,
        [
            _page((_patch(FIRST),), cursor="1", cost=3, search_requests=1),
            _page((_patch(SECOND),), cursor=None, cost=4, search_requests=2),
        ],
        enumerates_all=False,
    )
    service, _items, _states, _gateway = _service([scope])
    status = service.run_once()[0]
    assert status.cost == 7
    assert status.search_requests == 3
    assert status.fetched == 2


def test_disappeared_members_wait_for_detail_refresh() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_patch(FIRST), _patch(SECOND)))
    items.add_to_scope(ScopeName.AUTHORED, frozenset({FIRST, SECOND}))
    authored = ListScope(ScopeName.AUTHORED, [_page((_patch(FIRST),), cursor=None)])
    detail = ListScope(ScopeName.DETAIL_REFRESH, [_page((), cursor=None, members=frozenset())])
    service, _repo, _states, _gateway = _service([authored, detail], items=items)
    service.run_once()
    assert service.pending_detail_refs == frozenset({SECOND})
    assert detail.calls


def test_incremental_scope_stops_when_batch_is_before_since() -> None:
    old = WHEN - timedelta(hours=2)
    scope = ListScope(
        ScopeName.PATH_SCAN,
        [
            _page(
                (_patch(FIRST, summary=Fetched(_summary(FIRST, updated_at=old), WHEN, HEAD)),),
                cursor="1",
            ),
            _page((_patch(SECOND),), cursor=None),
        ],
        enumerates_all=False,
    )
    states = MemorySyncStateRepository()
    states.save("owner", ScopeName.PATH_SCAN, SyncState(watermark=WHEN))
    service, items, _saved, _gateway = _service([scope], states=states)
    service.run_once()
    assert items.get(FIRST) is not None
    assert items.get(SECOND) is None
    assert scope.calls[0][0] == WHEN - timedelta(minutes=10)
