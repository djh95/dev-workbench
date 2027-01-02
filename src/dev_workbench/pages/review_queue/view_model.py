"""把检视队列行转成页面展示数据。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from dev_workbench.pages.copy import text
from dev_workbench.pages.review_queue.copy import REVIEW_QUEUE_COPY
from dev_workbench.pages.urls import https_url
from dev_workbench.services.review import ReviewRow


@dataclass(frozen=True)
class ReviewQueueItem:
    forge: str
    owner: str
    name: str
    number: int
    repo_and_number: str
    title: str
    url: str | None
    status: str
    status_key: str
    notes: str
    files: str
    change_lines: int
    checks: str
    wait_days: int
    my_turn: bool
    ignored: bool
    large_change: bool
    pinned: bool
    repo: str
    other_entries: tuple[str, ...]


@dataclass(frozen=True)
class ReviewQueueView:
    title: str
    empty: str
    only_mine: bool
    include_drafts: bool
    scopes: tuple[tuple[str, str, bool], ...]
    drafts_label: str
    drafts_href: str
    columns: tuple[str, ...]
    rows: tuple[ReviewQueueItem, ...]
    large_rows: tuple[ReviewQueueItem, ...]
    large_label: str
    mark_partial: str
    mark_waiting: str
    mark_done: str
    dismiss: str
    restore: str
    pin: str
    unpin: str
    pin_owner: str
    pin_name: str
    pin_number: str
    pin_forge: str
    open_label: str
    menu_label: str
    create_new_label: str
    create_new_other_label: str
    continue_label: str
    history_label: str


def build_view(
    rows: Sequence[ReviewRow],
    *,
    only_mine: bool,
    include_drafts: bool,
    now: datetime,
    other_entries: Mapping[tuple[str, int], Sequence[str]] | None = None,
) -> ReviewQueueView:
    chosen = {} if other_entries is None else other_entries
    items = tuple(_item(row, now, chosen) for row in rows)
    scope = "mine" if only_mine else "all"
    drafts_flag = "0" if include_drafts else "1"
    return ReviewQueueView(
        title=text(REVIEW_QUEUE_COPY, "review_queue.title"),
        empty=text(REVIEW_QUEUE_COPY, "review_queue.empty"),
        only_mine=only_mine,
        include_drafts=include_drafts,
        scopes=(
            ("mine", text(REVIEW_QUEUE_COPY, "review_queue.scope.mine"), only_mine),
            ("all", text(REVIEW_QUEUE_COPY, "review_queue.scope.all"), not only_mine),
        ),
        drafts_label=text(
            REVIEW_QUEUE_COPY,
            "review_queue.drafts.hide" if include_drafts else "review_queue.drafts.show",
        ),
        drafts_href=f"?scope={scope}&drafts={drafts_flag}",
        columns=(
            text(REVIEW_QUEUE_COPY, "review_queue.column.item"),
            text(REVIEW_QUEUE_COPY, "review_queue.column.status"),
            text(REVIEW_QUEUE_COPY, "review_queue.column.files"),
            text(REVIEW_QUEUE_COPY, "review_queue.column.lines"),
            text(REVIEW_QUEUE_COPY, "review_queue.column.checks"),
            text(REVIEW_QUEUE_COPY, "review_queue.column.days"),
            text(REVIEW_QUEUE_COPY, "review_queue.column.actions"),
        ),
        rows=tuple(item for item in items if not item.large_change),
        large_rows=tuple(item for item in items if item.large_change),
        large_label=text(REVIEW_QUEUE_COPY, "review_queue.large"),
        mark_partial=text(REVIEW_QUEUE_COPY, "review_queue.mark.partial"),
        mark_waiting=text(REVIEW_QUEUE_COPY, "review_queue.mark.waiting_author"),
        mark_done=text(REVIEW_QUEUE_COPY, "review_queue.mark.done"),
        dismiss=text(REVIEW_QUEUE_COPY, "review_queue.dismiss"),
        restore=text(REVIEW_QUEUE_COPY, "review_queue.restore"),
        pin=text(REVIEW_QUEUE_COPY, "review_queue.pin"),
        unpin=text(REVIEW_QUEUE_COPY, "review_queue.unpin"),
        pin_owner=text(REVIEW_QUEUE_COPY, "review_queue.pin.owner"),
        pin_name=text(REVIEW_QUEUE_COPY, "review_queue.pin.name"),
        pin_number=text(REVIEW_QUEUE_COPY, "review_queue.pin.number"),
        pin_forge="github",
        open_label=text(REVIEW_QUEUE_COPY, "review_queue.session.open"),
        menu_label=text(REVIEW_QUEUE_COPY, "review_queue.session.menu"),
        create_new_label=text(REVIEW_QUEUE_COPY, "review_queue.session.create_new"),
        create_new_other_label=text(REVIEW_QUEUE_COPY, "review_queue.session.create_new_other"),
        continue_label=text(REVIEW_QUEUE_COPY, "review_queue.session.continue_with"),
        history_label=text(REVIEW_QUEUE_COPY, "review_queue.session.history"),
    )


def _item(
    row: ReviewRow, now: datetime, other_entries: Mapping[tuple[str, int], Sequence[str]]
) -> ReviewQueueItem:
    notes = []
    if row.syncing:
        notes.append(text(REVIEW_QUEUE_COPY, "review_queue.syncing"))
    if row.possible_match:
        notes.append(text(REVIEW_QUEUE_COPY, "review_queue.possible_match"))
    if not row.files_complete:
        notes.append(text(REVIEW_QUEUE_COPY, "review_queue.incomplete_files"))
    files = ", ".join(changed.path for changed in row.matched_files) or "—"
    checks = (
        text(REVIEW_QUEUE_COPY, "review_queue.checks.unknown")
        if row.checks is None
        else text(REVIEW_QUEUE_COPY, f"review_queue.checks.{row.checks.value}")
    )
    ref = row.card.ref
    return ReviewQueueItem(
        forge=ref.repo.forge,
        owner=ref.repo.owner,
        name=ref.repo.name,
        number=ref.number,
        repo_and_number=f"{ref.repo.owner}/{ref.repo.name}#{ref.number}",
        title=row.card.title,
        url=https_url(row.card.url),
        status=text(REVIEW_QUEUE_COPY, f"review_queue.status.{row.card.status}"),
        status_key=row.card.status,
        notes="；".join(notes),
        files=files,
        change_lines=row.change_lines,
        checks=checks,
        wait_days=max((now - row.card.since).days, 0),
        my_turn=row.card.turn.value == "me",
        ignored=row.card.status == "ignored",
        large_change=row.large_change,
        pinned=row.review_pinned,
        repo=f"{ref.repo.owner}/{ref.repo.name}",
        other_entries=tuple(
            other_entries.get((f"{ref.repo.owner}/{ref.repo.name}", ref.number), ())
        ),
    )
