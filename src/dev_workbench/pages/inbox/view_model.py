"""把收件箱条目转成页面展示数据。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from dev_workbench.pages.copy import text
from dev_workbench.pages.inbox.copy import INBOX_COPY
from dev_workbench.pages.urls import https_url
from dev_workbench.services.inbox import InboxEntry, InboxGroup

_GROUP_ORDER = (InboxGroup.REPLY, InboxGroup.MY_PRS, InboxGroup.REVIEW, InboxGroup.WATCH)


@dataclass(frozen=True)
class InboxRow:
    repo_and_number: str
    title: str
    url: str | None
    why: str
    draft: bool


@dataclass(frozen=True)
class InboxGroupView:
    title: str
    collapsed: bool
    rows: tuple[InboxRow, ...]


@dataclass(frozen=True)
class InboxView:
    title: str
    empty: str
    why: str
    groups: tuple[InboxGroupView, ...]


def build_view(entries: Sequence[InboxEntry]) -> InboxView:
    grouped: dict[InboxGroup, list[InboxRow]] = {group: [] for group in _GROUP_ORDER}
    for entry in entries:
        grouped[entry.group].append(_row(entry))
    groups = tuple(
        InboxGroupView(
            title=text(INBOX_COPY, f"inbox.group.{group.value}"),
            collapsed=group is InboxGroup.WATCH,
            rows=tuple(grouped[group]),
        )
        for group in _GROUP_ORDER
        if grouped[group]
    )
    return InboxView(
        title=text(INBOX_COPY, "inbox.title"),
        empty=text(INBOX_COPY, "inbox.empty"),
        why=text(INBOX_COPY, "inbox.why"),
        groups=groups,
    )


def _row(entry: InboxEntry) -> InboxRow:
    card = entry.card
    labels = tuple(_reason(reason.code) for reason in card.reasons)
    return InboxRow(
        repo_and_number=f"{card.ref.repo.owner}/{card.ref.repo.name}#{card.ref.number}",
        title=card.title,
        url=https_url(card.url),
        why="、".join(labels) if labels else card.status,
        draft=card.is_draft,
    )


def _reason(code: str) -> str:
    return INBOX_COPY.get(f"inbox.reason.{code}", code)
