"""列出需要读取交叉引用的我创建条目：开放条目，以及近 90 天关闭的条目。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from dev_workbench.domain.ports import ForgeGateway
from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.values import Account, ItemRef, RepoRef

REFERENCE_WINDOW = timedelta(days=90)


def reference_closed_since(now: datetime) -> datetime:
    return now - REFERENCE_WINDOW


def list_reference_subjects(
    gateway: ForgeGateway,
    accounts: Sequence[Account],
    repos: frozenset[RepoRef],
    now: datetime,
) -> tuple[ItemRef, ...]:
    found: list[ItemRef] = []
    seen: set[ItemRef] = set()
    closed_since = reference_closed_since(now)
    for account in accounts:
        for kind in (ItemKind.PULL_REQUEST, ItemKind.ISSUE):
            for closed in (None, closed_since):
                _drain(gateway, account, kind, repos, closed, found, seen)
    return tuple(found)


def _drain(
    gateway: ForgeGateway,
    account: Account,
    kind: ItemKind,
    repos: frozenset[RepoRef],
    closed_since: datetime | None,
    found: list[ItemRef],
    seen: set[ItemRef],
) -> None:
    cursor: str | None = None
    while True:
        batch = gateway.authored(account, kind, repos, closed_since, cursor)
        for patch in batch.items:
            if patch.ref in seen:
                continue
            seen.add(patch.ref)
            found.append(patch.ref)
        if batch.next_cursor is None:
            return
        cursor = batch.next_cursor
