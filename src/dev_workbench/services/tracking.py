"""个人跟踪用例：已读、延后、忽略、关注与检视标记。"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Protocol

from dev_workbench.domain.ports import Clock, TrackingRepository, WorkItemRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared.enums import ItemKind as ItemKind
from dev_workbench.domain.shared.enums import ReviewMark
from dev_workbench.domain.shared.errors import InvalidInputError, NotFoundError
from dev_workbench.domain.shared.values import ItemRef as ItemRef
from dev_workbench.domain.shared.values import RepoRef as RepoRef
from dev_workbench.domain.shared.values import UndoToken as UndoToken
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer
from dev_workbench.domain.work_item import WorkItem

UNDO_TTL = timedelta(minutes=15)


class StoredUndo(Protocol):
    """撤销令牌的只读视图。"""

    @property
    def owner_id(self) -> str: ...
    @property
    def snapshot(self) -> UserTracking: ...
    @property
    def expires_at(self) -> datetime: ...
    @property
    def used(self) -> bool: ...


class UndoStore(Protocol):
    """服务端撤销令牌存储。"""

    def put(
        self,
        token: UndoToken,
        owner_id: str,
        snapshot: UserTracking,
        expires_at: datetime,
    ) -> None: ...
    def get(self, token: UndoToken) -> StoredUndo | None: ...
    def mark_used(self, token: UndoToken) -> None: ...


class TrackingService(Protocol):
    """每个修改都返回撤销令牌。服务端令牌有效期 15 分钟。"""

    def mark_seen(self, viewer: Viewer, ref: ItemRef) -> UndoToken: ...
    def snooze(self, viewer: Viewer, ref: ItemRef, until: datetime | None) -> UndoToken: ...
    def dismiss_inbox(
        self,
        viewer: Viewer,
        ref: ItemRef,
        irrelevant_signals: Sequence[str] = (),
    ) -> UndoToken:
        """若当前条目为草稿 PR，自动记录草稿态隐藏以便转正时自动恢复。"""
        ...

    def restore_inbox(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        """从已隐藏/已忽略或已延后状态手动恢复条目。"""
        ...

    def dismiss_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken: ...
    def restore_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken: ...
    def follow(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken: ...
    def pin_review(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken: ...
    def mark_review(self, viewer: Viewer, ref: ItemRef, mark: ReviewMark) -> UndoToken: ...
    def undo(self, viewer: Viewer, token: UndoToken) -> None:
        """令牌不存在或归属与 viewer 不符时抛 InvalidInputError。"""
        ...


class MemoryTrackingService:
    """内存跟踪服务，供后续服务和页面并行开发。"""

    def __init__(
        self,
        tracking: TrackingRepository,
        items: WorkItemRepository,
        clock: Clock,
    ) -> None:
        self._tracking = tracking
        self._items = items
        self._clock = clock
        self._undos: dict[str, tuple[str, UserTracking]] = {}
        self._next = 0

    def mark_seen(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        now = self._clock.now()
        return self._mutate(viewer, ref, lambda row: row.mark_seen(now))

    def snooze(self, viewer: Viewer, ref: ItemRef, until: datetime | None) -> UndoToken:
        now = self._clock.now()
        return self._mutate(viewer, ref, lambda row: row.snooze_until(until, now))

    def dismiss_inbox(
        self,
        viewer: Viewer,
        ref: ItemRef,
        irrelevant_signals: Sequence[str] = (),
    ) -> UndoToken:
        item = self._require_item(ref)
        now = self._clock.now()
        while_draft = isinstance(item, PullRequest) and item.summary.is_draft
        return self._mutate(
            viewer,
            ref,
            lambda row: row.dismiss_inbox(now, irrelevant_signals, while_draft=while_draft),
        )

    def restore_inbox(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.restore_inbox())

    def dismiss_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        now = self._clock.now()
        return self._mutate(viewer, ref, lambda row: row.dismiss_review(now))

    def restore_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.restore_review())

    def follow(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.set_followed(on))

    def pin_review(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.set_review_pinned(on))

    def mark_review(self, viewer: Viewer, ref: ItemRef, mark: ReviewMark) -> UndoToken:
        item = self._require_item(ref)
        now = self._clock.now()
        return self._mutate(
            viewer, ref, lambda row: row.set_review_mark(mark, item.summary.head_sha, now)
        )

    def undo(self, viewer: Viewer, token: UndoToken) -> None:
        stored = self._undos.get(token.value)
        if stored is None or stored[0] != viewer.owner_id:
            raise InvalidInputError("undo token is missing or does not belong to this viewer")
        del self._undos[token.value]
        self._tracking.save(stored[1])

    def _require_item(self, ref: ItemRef) -> WorkItem:
        item = self._items.get(ref)
        if item is None:
            raise NotFoundError(f"item not found: {ref}")
        return item

    def _mutate(
        self,
        viewer: Viewer,
        ref: ItemRef,
        change: Callable[[UserTracking], UserTracking],
    ) -> UndoToken:
        current = self._tracking.get(viewer.owner_id, ref)
        self._tracking.save(change(current))
        self._next += 1
        token = UndoToken(f"{viewer.owner_id}:{self._next}")
        self._undos[token.value] = (viewer.owner_id, current)
        return token


class SqliteTrackingService:
    """把跟踪状态和撤销令牌写入本机库。"""

    def __init__(
        self,
        tracking: TrackingRepository,
        items: WorkItemRepository,
        clock: Clock,
        undos: UndoStore,
    ) -> None:
        self._tracking = tracking
        self._items = items
        self._clock = clock
        self._undos = undos

    def mark_seen(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        now = self._clock.now()
        return self._mutate(viewer, ref, lambda row: row.mark_seen(now))

    def snooze(self, viewer: Viewer, ref: ItemRef, until: datetime | None) -> UndoToken:
        now = self._clock.now()
        return self._mutate(viewer, ref, lambda row: row.snooze_until(until, now))

    def dismiss_inbox(
        self,
        viewer: Viewer,
        ref: ItemRef,
        irrelevant_signals: Sequence[str] = (),
    ) -> UndoToken:
        item = self._require_item(ref)
        now = self._clock.now()
        while_draft = isinstance(item, PullRequest) and item.summary.is_draft
        return self._mutate(
            viewer,
            ref,
            lambda row: row.dismiss_inbox(now, irrelevant_signals, while_draft=while_draft),
        )

    def restore_inbox(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.restore_inbox())

    def dismiss_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        now = self._clock.now()
        return self._mutate(viewer, ref, lambda row: row.dismiss_review(now))

    def restore_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.restore_review())

    def follow(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.set_followed(on))

    def pin_review(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken:
        return self._mutate(viewer, ref, lambda row: row.set_review_pinned(on))

    def mark_review(self, viewer: Viewer, ref: ItemRef, mark: ReviewMark) -> UndoToken:
        item = self._require_item(ref)
        now = self._clock.now()
        return self._mutate(
            viewer, ref, lambda row: row.set_review_mark(mark, item.summary.head_sha, now)
        )

    def undo(self, viewer: Viewer, token: UndoToken) -> None:
        stored = self._undos.get(token)
        now = self._clock.now()
        if stored is None or stored.owner_id != viewer.owner_id:
            raise InvalidInputError("undo token is missing or does not belong to this viewer")
        if stored.expires_at <= now:
            raise InvalidInputError("undo token has expired")
        if stored.used:
            return
        self._tracking.save(stored.snapshot)
        self._undos.mark_used(token)

    def _require_item(self, ref: ItemRef) -> WorkItem:
        item = self._items.get(ref)
        if item is None:
            raise NotFoundError(f"item not found: {ref}")
        return item

    def _mutate(
        self,
        viewer: Viewer,
        ref: ItemRef,
        change: Callable[[UserTracking], UserTracking],
    ) -> UndoToken:
        current = self._tracking.get(viewer.owner_id, ref)
        self._tracking.save(change(current))
        now = self._clock.now()
        token = UndoToken(secrets.token_urlsafe(24))
        self._undos.put(token, viewer.owner_id, current, now + UNDO_TTL)
        return token
