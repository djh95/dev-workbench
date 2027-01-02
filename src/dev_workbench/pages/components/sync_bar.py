"""把同步状态转成状态栏展示数据。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from fastapi import Request

from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.services.sync import SyncStatus, SyncStatusReader


@dataclass(frozen=True)
class SyncBarView:
    title: str
    empty: str
    refresh: str
    rows: tuple[str, ...]


def bar_from_request(request: Request) -> SyncBarView:
    reader: SyncStatusReader = request.app.state.sync_status
    return build_sync_bar(reader.status())


def build_sync_bar(statuses: Sequence[SyncStatus]) -> SyncBarView:
    return SyncBarView(
        title=text(LAYOUT_COPY, "layout.sync.title"),
        empty=text(LAYOUT_COPY, "layout.sync.empty"),
        refresh=text(LAYOUT_COPY, "layout.sync.refresh"),
        rows=tuple(_row(status) for status in statuses),
    )


def _row(status: SyncStatus) -> str:
    parts = [status.scope.value]
    if status.running:
        parts.append(text(LAYOUT_COPY, "layout.sync.running"))
    if status.progress_total is not None:
        parts.append(f"{status.fetched}/{status.progress_total}")
    elif status.fetched:
        parts.append(str(status.fetched))
    if status.last_success_at is not None:
        parts.append(
            f"{text(LAYOUT_COPY, 'layout.sync.last')} {status.last_success_at.isoformat()}"
        )
    if status.retry_at is not None:
        parts.append(f"{text(LAYOUT_COPY, 'layout.sync.retry')} {status.retry_at.isoformat()}")
    if status.error_code:
        parts.append(status.error_code)
    return " · ".join(parts)
