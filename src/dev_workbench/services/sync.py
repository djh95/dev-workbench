"""同步调度：按来源拉取补丁并写入缓存。"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol
from uuid import uuid4

from dev_workbench.domain.ports import (
    Batch,
    Clock,
    ForgeGateway,
    SyncState,
    SyncStateRepository,
    WorkItemRepository,
)
from dev_workbench.domain.ports import SyncStatus as SyncStatus
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared.enums import Part, ScopeName
from dev_workbench.domain.shared.errors import (
    AuthExpiredError,
    CursorExpiredError,
    RateLimitedError,
    WorkbenchError,
)
from dev_workbench.domain.shared.parts import Fetched, ItemPatch
from dev_workbench.domain.shared.values import ItemRef
from dev_workbench.domain.viewer import Viewer

_LOG = logging.getLogger(__name__)
_WATERMARK_SLACK = timedelta(minutes=10)
_ACCOUNT_MISMATCH = "account_mismatch"


@dataclass(frozen=True)
class ScopeBatch:
    """一路来源的一批结果。"""

    batch: Batch[ItemPatch]
    members: frozenset[ItemRef]
    gone: tuple[ItemRef, ...] = ()
    inaccessible: tuple[ItemRef, ...] = ()


class SyncScope(Protocol):
    """一路同步来源。需要读缓存时通过构造函数接收仓储。"""

    @property
    def name(self) -> ScopeName: ...
    @property
    def interval(self) -> timedelta: ...
    @property
    def enumerates_all(self) -> bool:
        """为 True 时，一轮结束后用暂存成员整体替换来源成员。"""
        ...

    def next_batch(
        self, gateway: ForgeGateway, since: datetime | None, cursor: str | None
    ) -> ScopeBatch: ...


class SyncStatusReader(Protocol):
    """页面读取同步进度与限流重试时间。"""

    def status(self) -> Sequence[SyncStatus]: ...
    def request_run(self) -> bool: ...


class StoredSyncStatus:
    """从同步状态仓储读取当前使用者的进度。"""

    def __init__(self, states: SyncStateRepository, owner_id: str) -> None:
        self._states = states
        self._owner_id = owner_id

    def status(self) -> Sequence[SyncStatus]:
        return self._states.statuses(self._owner_id)

    def request_run(self) -> bool:
        return False


class SyncService:
    """按来源执行同步一轮，并把水位和状态按 owner_id 分开保存。"""

    def __init__(
        self,
        viewer: Viewer,
        gateway: ForgeGateway,
        items: WorkItemRepository,
        states: SyncStateRepository,
        clock: Clock,
        scopes: Sequence[SyncScope],
    ) -> None:
        self._viewer = viewer
        self._gateway = gateway
        self._items = items
        self._states = states
        self._clock = clock
        self._scopes = tuple(scopes)
        self._lock = threading.Lock()
        self._running: set[ScopeName] = set()
        self._queued: set[ScopeName] = set()
        self._pending_detail: set[ItemRef] = set()

    @property
    def pending_detail_refs(self) -> frozenset[ItemRef]:
        """全量来源提交后消失、等待详情刷新复核的条目。"""
        return frozenset(self._pending_detail)

    def request_run(self, scope: ScopeName | None = None) -> bool:
        """非阻塞。指定来源已在运行或已排队时返回 False。"""
        wanted = self._select(scope)
        with self._lock:
            fresh = [item.name for item in wanted if item.name not in self._running | self._queued]
            if not fresh:
                return False
            self._queued.update(fresh)
        thread = threading.Thread(target=self._drain, args=(tuple(fresh),), daemon=True)
        thread.start()
        return True

    def run_once(self, scope: ScopeName | None = None) -> Sequence[SyncStatus]:
        """阻塞执行一轮，供命令行与冒烟测试使用。"""
        if not self._account_matches():
            return self._pause_all(scope)
        results = [self._run_scope(item) for item in self._select(scope, include_detail=False)]
        detail = self._detail_scope()
        if detail is not None and (scope is None or scope is ScopeName.DETAIL_REFRESH):
            results.append(self._run_scope(detail))
        return tuple(results)

    def status(self) -> Sequence[SyncStatus]:
        return self._states.statuses(self._viewer.owner_id)

    def _drain(self, names: tuple[ScopeName, ...]) -> None:
        try:
            if not self._account_matches():
                self._pause_all(None)
                return
            for name in names:
                if name is ScopeName.DETAIL_REFRESH:
                    continue
                selected = self._select(name)
                if selected:
                    self._run_scope(selected[0])
            detail = self._detail_scope()
            if detail is not None and (
                ScopeName.DETAIL_REFRESH in names
                or set(names) == {item.name for item in self._scopes}
            ):
                self._run_scope(detail)
        finally:
            with self._lock:
                self._queued.difference_update(names)

    def _select(
        self, scope: ScopeName | None, *, include_detail: bool = True
    ) -> tuple[SyncScope, ...]:
        chosen = []
        for item in self._scopes:
            if scope is not None and item.name is not scope:
                continue
            if not include_detail and item.name is ScopeName.DETAIL_REFRESH:
                continue
            chosen.append(item)
        return tuple(chosen)

    def _detail_scope(self) -> SyncScope | None:
        for item in self._scopes:
            if item.name is ScopeName.DETAIL_REFRESH:
                return item
        return None

    def _account_matches(self) -> bool:
        current = self._gateway.current_account()
        return current == self._viewer.me

    def _pause_all(self, scope: ScopeName | None) -> tuple[SyncStatus, ...]:
        paused = []
        for item in self._select(scope):
            status = SyncStatus(
                scope=item.name,
                last_success_at=self._previous_success(item.name),
                error_code=_ACCOUNT_MISMATCH,
            )
            self._states.record(self._viewer.owner_id, status)
            paused.append(status)
        return tuple(paused)

    def _previous_success(self, scope: ScopeName) -> datetime | None:
        for status in self._states.statuses(self._viewer.owner_id):
            if status.scope is scope:
                return status.last_success_at
        return None

    def _run_scope(self, scope: SyncScope) -> SyncStatus:
        with self._lock:
            if scope.name in self._running:
                return self._current_status(scope.name)
            self._running.add(scope.name)
        started = self._clock.now()
        self._states.record(
            self._viewer.owner_id,
            SyncStatus(
                scope=scope.name,
                last_success_at=self._previous_success(scope.name),
                running=True,
            ),
        )
        try:
            status = self._sync_scope(scope, started, restarted=False)
        except WorkbenchError as err:
            status = self._failed(scope.name, started, err)
        finally:
            with self._lock:
                self._running.discard(scope.name)
        self._states.record(self._viewer.owner_id, status)
        return status

    def _current_status(self, scope: ScopeName) -> SyncStatus:
        for status in self._states.statuses(self._viewer.owner_id):
            if status.scope is scope:
                return status
        return SyncStatus(scope=scope, last_success_at=None, running=True)

    def _sync_scope(self, scope: SyncScope, started: datetime, *, restarted: bool) -> SyncStatus:
        state = self._begin_run(scope, restarted=restarted)
        since = self._since(scope, state)
        cursor = state.resume_cursor
        fetched = 0
        cost = 0
        search_requests = 0
        while True:
            try:
                page = scope.next_batch(self._gateway, since, cursor)
            except CursorExpiredError:
                if restarted:
                    raise
                self._states.save(
                    self._viewer.owner_id,
                    scope.name,
                    SyncState(watermark=state.watermark),
                )
                return self._sync_scope(scope, started, restarted=True)
            self._apply_page(scope, state.run_id or "", page)
            fetched += len(page.batch.items)
            cost += page.batch.cost
            search_requests += page.batch.search_requests
            cursor = page.batch.next_cursor
            self._states.save(
                self._viewer.owner_id,
                scope.name,
                replace(state, resume_cursor=cursor),
            )
            self._states.record(
                self._viewer.owner_id,
                SyncStatus(
                    scope=scope.name,
                    last_success_at=self._previous_success(scope.name),
                    fetched=fetched,
                    progress_total=page.batch.total_count,
                    cost=cost,
                    search_requests=search_requests,
                    running=True,
                ),
            )
            if cursor is None or self._batch_before_since(page, since):
                break
        self._finish_run(scope, state)
        finished = self._clock.now()
        return SyncStatus(
            scope=scope.name,
            last_success_at=finished,
            duration=finished - started,
            fetched=fetched,
            cost=cost,
            search_requests=search_requests,
        )

    def _begin_run(self, scope: SyncScope, *, restarted: bool) -> SyncState:
        state = self._states.load(self._viewer.owner_id, scope.name)
        if not restarted and state.run_id and state.resume_cursor is not None:
            return state
        started = SyncState(
            watermark=state.watermark,
            run_id=uuid4().hex,
            run_started_at=self._clock.now(),
            last_reconciled_at=state.last_reconciled_at,
        )
        self._states.save(self._viewer.owner_id, scope.name, started)
        return started

    def _since(self, scope: SyncScope, state: SyncState) -> datetime | None:
        if scope.enumerates_all or state.watermark is None:
            return None
        return state.watermark - _WATERMARK_SLACK

    def _apply_page(self, scope: SyncScope, run_id: str, page: ScopeBatch) -> None:
        patches = tuple(self._with_previous_checks(patch) for patch in page.batch.items)
        if patches:
            self._items.apply(patches)
        if scope.enumerates_all:
            self._items.stage_scope_members(scope.name, run_id, page.members)
        elif page.members:
            self._items.add_to_scope(scope.name, page.members)
        if page.gone:
            self._items.forget(page.gone)
        for ref in page.inaccessible:
            _LOG.warning("keeping cache for inaccessible item %s", ref)

    def _with_previous_checks(self, patch: ItemPatch) -> ItemPatch:
        if patch.checks is None:
            return patch
        stored = self._items.get(patch.ref, frozenset({Part.CHECKS}))
        previous = stored.checks if isinstance(stored, PullRequest) else None
        merged = patch.checks.data.with_previous(previous, patch.checks.fetched_at)
        return replace(
            patch,
            checks=Fetched(merged, patch.checks.fetched_at, patch.checks.head_sha),
        )

    def _batch_before_since(self, page: ScopeBatch, since: datetime | None) -> bool:
        if since is None or not page.batch.items:
            return False
        for patch in page.batch.items:
            if patch.summary is None or patch.summary.data.updated_at >= since:
                return False
        return True

    def _finish_run(self, scope: SyncScope, state: SyncState) -> None:
        if scope.enumerates_all and state.run_id is not None:
            disappeared = self._items.commit_scope_run(scope.name, state.run_id)
            self._pending_detail.update(disappeared)
        self._states.save(
            self._viewer.owner_id,
            scope.name,
            SyncState(
                watermark=state.run_started_at,
                last_reconciled_at=state.last_reconciled_at,
            ),
        )

    def _failed(self, scope: ScopeName, started: datetime, err: WorkbenchError) -> SyncStatus:
        retry_at = err.retry_at if isinstance(err, RateLimitedError) else None
        code = "auth_expired" if isinstance(err, AuthExpiredError) else type(err).__name__
        finished = self._clock.now()
        return SyncStatus(
            scope=scope,
            last_success_at=self._previous_success(scope),
            duration=finished - started,
            error_code=code,
            retry_at=retry_at,
        )
