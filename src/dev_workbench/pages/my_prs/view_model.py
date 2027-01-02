"""把列表卡片转成页面展示数据。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from dev_workbench.pages.copy import text
from dev_workbench.pages.my_prs.copy import MY_PRS_COPY
from dev_workbench.pages.urls import https_url
from dev_workbench.services.my_prs import ItemCard, MyPrActionFilter, MyPrQuery, MyPrScope


@dataclass(frozen=True)
class MyPrRow:
    repo_and_number: str
    title: str
    url: str | None
    status: str
    extra_reasons: int
    stay_days: int
    next_step: str
    turn: str
    is_draft: bool
    remind: str
    repo: str
    number: int
    forge: str
    owner: str
    name: str
    kind: str
    other_entries: tuple[str, ...]


@dataclass(frozen=True)
class MyPrsView:
    title: str
    empty: str
    rows: tuple[MyPrRow, ...]
    scopes: tuple[tuple[str, str, bool], ...]
    actions: tuple[tuple[str, str, bool], ...]
    columns: tuple[str, ...]
    open_label: str
    menu_label: str
    create_new_label: str
    create_new_other_label: str
    continue_label: str
    history_label: str
    hidden: bool
    hidden_label: str
    hidden_href: str
    hide: str
    restore: str
    undo: str
    undo_token: str


def build_view(
    cards: Sequence[ItemCard],
    query: MyPrQuery,
    now: datetime,
    other_entries: Mapping[tuple[str, int], Sequence[str]] | None = None,
    *,
    undo_token: str = "",
) -> MyPrsView:
    chosen = {} if other_entries is None else other_entries
    rows = tuple(_row(card, now, chosen) for card in cards)
    hidden = query.only_hidden
    return MyPrsView(
        title=text(MY_PRS_COPY, "my_prs.hidden" if hidden else "my_prs.title"),
        empty=text(MY_PRS_COPY, "my_prs.hidden.empty" if hidden else "my_prs.empty"),
        rows=rows,
        scopes=tuple(
            (scope.value, text(MY_PRS_COPY, f"my_prs.scope.{scope.value}"), query.scope is scope)
            for scope in MyPrScope
        ),
        actions=tuple(
            (
                action.value,
                text(MY_PRS_COPY, f"my_prs.action.{action.value}"),
                query.action is action,
            )
            for action in MyPrActionFilter
        ),
        columns=(
            text(MY_PRS_COPY, "my_prs.column.item"),
            text(MY_PRS_COPY, "my_prs.column.status"),
            text(MY_PRS_COPY, "my_prs.column.more"),
            text(MY_PRS_COPY, "my_prs.column.days"),
            text(MY_PRS_COPY, "my_prs.column.next"),
            text(MY_PRS_COPY, "my_prs.column.session"),
        ),
        open_label=text(MY_PRS_COPY, "my_prs.session.open"),
        menu_label=text(MY_PRS_COPY, "my_prs.session.menu"),
        create_new_label=text(MY_PRS_COPY, "my_prs.session.create_new"),
        create_new_other_label=text(MY_PRS_COPY, "my_prs.session.create_new_other"),
        continue_label=text(MY_PRS_COPY, "my_prs.session.continue_with"),
        history_label=text(MY_PRS_COPY, "my_prs.session.history"),
        hidden=hidden,
        hidden_label=text(MY_PRS_COPY, "my_prs.back" if hidden else "my_prs.hidden"),
        hidden_href="/my-prs/" if hidden else "/my-prs/?hidden=1",
        hide=text(MY_PRS_COPY, "my_prs.hide"),
        restore=text(MY_PRS_COPY, "my_prs.restore"),
        undo=text(MY_PRS_COPY, "my_prs.undo"),
        undo_token=undo_token,
    )


def _row(
    card: ItemCard, now: datetime, other_entries: Mapping[tuple[str, int], Sequence[str]]
) -> MyPrRow:
    extra = max(len(card.reasons) - 1, 0)
    stay = max((now - card.since).days, 0)
    return MyPrRow(
        repo_and_number=f"{card.ref.repo.owner}/{card.ref.repo.name}#{card.ref.number}",
        title=card.title,
        url=https_url(card.url),
        status=text(MY_PRS_COPY, f"my_prs.status.{card.status}"),
        extra_reasons=extra,
        stay_days=stay,
        next_step=text(MY_PRS_COPY, f"my_prs.next.{card.status}"),
        turn=text(MY_PRS_COPY, f"my_prs.turn.{card.turn.value}"),
        is_draft=card.is_draft,
        remind=text(MY_PRS_COPY, "my_prs.remind") if card.needs_review_remind else "",
        repo=f"{card.ref.repo.owner}/{card.ref.repo.name}",
        number=card.ref.number,
        forge=card.ref.repo.forge,
        owner=card.ref.repo.owner,
        name=card.ref.repo.name,
        kind=card.ref.kind.value,
        other_entries=tuple(
            other_entries.get((f"{card.ref.repo.owner}/{card.ref.repo.name}", card.ref.number), ())
        ),
    )
