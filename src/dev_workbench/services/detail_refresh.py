"""详情刷新：按过期条件、TTL 和消失成员复核补取分块。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from dev_workbench.domain.ports import (
    Batch,
    Clock,
    FetchResult,
    ForgeGateway,
    ItemFilter,
    WorkItemRepository,
)
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared.enums import (
    UNKNOWN,
    CheckState,
    ItemKind,
    ItemState,
    Part,
    ScopeName,
)
from dev_workbench.domain.shared.parts import ItemPatch, PartStamp
from dev_workbench.domain.shared.values import ItemRef
from dev_workbench.domain.viewer import Viewer
from dev_workbench.domain.work_item import WorkItem
from dev_workbench.services.sync import ScopeBatch

_MAX_ITEMS = 100
_MAX_COST = 50
_TTL = timedelta(minutes=15)
_SUMMARY_ONLY = frozenset({Part.SUMMARY})


@dataclass(frozen=True)
class _Job:
    ref: ItemRef
    parts: frozenset[Part]


class DetailRefreshScope:
    """每轮其他来源结束后，为已交付范围内的条目补取缺失或过期块。"""

    def __init__(self, viewer: Viewer, items: WorkItemRepository, clock: Clock) -> None:
        self._viewer = viewer
        self._items = items
        self._clock = clock

    @property
    def name(self) -> ScopeName:
        return ScopeName.DETAIL_REFRESH

    @property
    def interval(self) -> timedelta:
        return timedelta(0)

    @property
    def enumerates_all(self) -> bool:
        return False

    def next_batch(
        self, gateway: ForgeGateway, since: datetime | None, cursor: str | None
    ) -> ScopeBatch:
        del since
        if cursor is not None:
            return _empty_batch()
        return self._refresh(gateway, self._clock.now())

    def _refresh(self, gateway: ForgeGateway, now: datetime) -> ScopeBatch:
        patches: list[ItemPatch] = []
        gone: list[ItemRef] = []
        inaccessible: list[ItemRef] = []
        cost = 0
        for fetched, job in enumerate(self._jobs(now)):
            if fetched >= _MAX_ITEMS or cost >= _MAX_COST:
                break
            result = gateway.fetch((job.ref,), job.parts)
            cost += result.cost
            _collect(result, patches, gone, inaccessible)
        return ScopeBatch(
            batch=Batch(tuple(patches), None, cost=cost),
            members=frozenset(),
            gone=tuple(gone),
            inaccessible=tuple(inaccessible),
        )

    def _jobs(self, now: datetime) -> tuple[_Job, ...]:
        authored = self._authored_open()
        disappeared = tuple(
            _Job(item.ref, _SUMMARY_ONLY) for item in authored if self._disappeared(item.ref)
        )
        refresh = tuple(
            job
            for item in authored
            if not self._disappeared(item.ref)
            for job in (self._refresh_job(item, now),)
            if job is not None
        )
        return disappeared + refresh

    def _authored_open(self) -> tuple[WorkItem, ...]:
        found = self._items.query(
            ItemFilter(
                kind=ItemKind.PULL_REQUEST,
                states=frozenset({ItemState.OPEN}),
                authors=self._viewer.all_accounts,
            )
        )
        return tuple(sorted(found, key=_item_order))

    def _disappeared(self, ref: ItemRef) -> bool:
        return ScopeName.AUTHORED not in self._items.scopes_of(ref)

    def _refresh_job(self, item: WorkItem, now: datetime) -> _Job | None:
        if not isinstance(item, PullRequest):
            return None
        stamps = self._items.stamps((item.ref,)).get(item.ref, {})
        parts = _needed_parts(item, stamps, now)
        if not parts:
            return None
        return _Job(item.ref, parts)


def _needed_parts(
    item: PullRequest, stamps: Mapping[Part, PartStamp], now: datetime
) -> frozenset[Part]:
    needed: set[Part] = set()
    if item.files is None:
        needed.add(Part.FILES)
    if _checks_needed(item, stamps, now):
        needed.add(Part.CHECKS)
    if _reviews_needed(item, stamps, now):
        needed.add(Part.REVIEWS)
    if _block_needed(item.activities, stamps.get(Part.ACTIVITIES), item, now, ttl=False):
        needed.add(Part.ACTIVITIES)
    if _block_needed(item.links, stamps.get(Part.LINKS), item, now, ttl=False):
        needed.add(Part.LINKS)
    return frozenset(needed)


def _checks_needed(item: PullRequest, stamps: Mapping[Part, PartStamp], now: datetime) -> bool:
    if item.checks is None:
        return True
    if item.checks.state is CheckState.PENDING or item.checks.mergeable == UNKNOWN:
        return True
    return _block_needed(item.checks, stamps.get(Part.CHECKS), item, now, ttl=True)


def _reviews_needed(item: PullRequest, stamps: Mapping[Part, PartStamp], now: datetime) -> bool:
    return _block_needed(item.reviews, stamps.get(Part.REVIEWS), item, now, ttl=True)


def _block_needed(
    block: object,
    stamp: PartStamp | None,
    item: WorkItem,
    now: datetime,
    *,
    ttl: bool,
) -> bool:
    if block is None or stamp is None:
        return True
    if item.summary.updated_at > stamp.fetched_at:
        return True
    if not ttl:
        return False
    if stamp.fetched_at > now:
        return True
    return stamp.fetched_at < now - _TTL


def _item_order(item: WorkItem) -> tuple[str, str, str, int]:
    ref = item.ref
    return (ref.repo.owner, ref.repo.name, ref.kind.value, ref.number)


def _collect(
    result: FetchResult,
    patches: list[ItemPatch],
    gone: list[ItemRef],
    inaccessible: list[ItemRef],
) -> None:
    patches.extend(result.patches)
    gone.extend(result.gone)
    inaccessible.extend(result.inaccessible)


def _empty_batch() -> ScopeBatch:
    return ScopeBatch(batch=Batch((), None), members=frozenset())
