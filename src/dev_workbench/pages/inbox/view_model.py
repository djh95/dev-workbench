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
    forge: str
    owner: str
    name: str
    kind: str
    number: int
    repo_and_number: str
    title: str
    url: str | None
    why: str
    signals: str
    draft: bool


@dataclass(frozen=True)
class InboxGroupView:
    key: str
    title: str
    collapsed: bool
    rows: tuple[InboxRow, ...]


@dataclass(frozen=True)
class InboxView:
    title: str
    empty: str
    hidden_label: str
    hidden_href: str
    groups: tuple[InboxGroupView, ...]
    why: str
    seen: str
    snooze: str
    snooze_until: str
    dismiss: str
    irrelevant: str
    restore: str
    undo: str
    undo_token: str
    hidden: bool


def build_view(
    entries: Sequence[InboxEntry],
    *,
    hidden: bool,
    undo_token: str = "",
) -> InboxView:
    grouped: dict[InboxGroup, list[InboxRow]] = {group: [] for group in _GROUP_ORDER}
    for entry in entries:
        grouped[entry.group].append(_row(entry))
    groups = tuple(
        InboxGroupView(
            key=group.value,
            title=text(INBOX_COPY, f"inbox.group.{group.value}"),
            collapsed=group is InboxGroup.WATCH and not hidden,
            rows=tuple(grouped[group]),
        )
        for group in _GROUP_ORDER
        if grouped[group]
    )
    return InboxView(
        title=text(INBOX_COPY, "inbox.hidden" if hidden else "inbox.title"),
        empty=text(INBOX_COPY, "inbox.hidden.empty" if hidden else "inbox.empty"),
        hidden_label=text(INBOX_COPY, "inbox.back" if hidden else "inbox.hidden"),
        hidden_href="/inbox/" if hidden else "/inbox/?hidden=1",
        groups=groups,
        why=text(INBOX_COPY, "inbox.why"),
        seen=text(INBOX_COPY, "inbox.seen"),
        snooze=text(INBOX_COPY, "inbox.snooze"),
        snooze_until=text(INBOX_COPY, "inbox.snooze.until"),
        dismiss=text(INBOX_COPY, "inbox.dismiss"),
        irrelevant=text(INBOX_COPY, "inbox.irrelevant"),
        restore=text(INBOX_COPY, "inbox.restore"),
        undo=text(INBOX_COPY, "inbox.undo"),
        undo_token=undo_token,
        hidden=hidden,
    )


def _row(entry: InboxEntry) -> InboxRow:
    card = entry.card
    labels = tuple(_reason(reason.code) for reason in card.reasons)
    return InboxRow(
        forge=card.ref.repo.forge,
        owner=card.ref.repo.owner,
        name=card.ref.repo.name,
        kind=card.ref.kind.value,
        number=card.ref.number,
        repo_and_number=f"{card.ref.repo.owner}/{card.ref.repo.name}#{card.ref.number}",
        title=card.title,
        url=https_url(card.url),
        why="、".join(labels) if labels else card.status,
        signals=",".join(reason.code for reason in card.reasons),
        draft=card.is_draft,
    )


def _reason(code: str) -> str:
    key = f"inbox.reason.{code}"
    return INBOX_COPY.get(key, code)
