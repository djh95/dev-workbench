"""ForgeGateway 的内存假实现，供契约测试和并行开发使用。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from dev_workbench.domain.ports import (
    Batch,
    FetchResult,
    Involvement,
    SearchQuery,
)
from dev_workbench.domain.shared.enums import ItemKind, ItemState, Part
from dev_workbench.domain.shared.errors import CursorExpiredError, InvalidInputError
from dev_workbench.domain.shared.parts import ItemPatch, Summary
from dev_workbench.domain.shared.values import Account, ItemRef, RepoRef

_DEFAULT_PAGE_SIZE = 50
_SUMMARY_ONLY = frozenset({Part.SUMMARY})


@dataclass
class MemoryForgeGateway:
    """内存平台。列表至少返回 SUMMARY；fetch 区分 gone 与 inaccessible。"""

    me: Account
    page_size: int = _DEFAULT_PAGE_SIZE
    _accounts: dict[str, Account] = field(default_factory=dict)
    _items: dict[ItemRef, ItemPatch] = field(default_factory=dict)
    _gone: set[ItemRef] = field(default_factory=set)
    _inaccessible: set[ItemRef] = field(default_factory=set)
    _codeowners: dict[RepoRef, str] = field(default_factory=dict)
    _involvements: dict[tuple[ItemRef, str], frozenset[Involvement]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.page_size < 1:
            raise InvalidInputError("page_size must be positive")
        self._accounts[self.me.login] = self.me

    def put_account(self, account: Account) -> None:
        self._accounts[account.login] = account

    def put_item(
        self,
        patch: ItemPatch,
        *,
        involvements: dict[str, frozenset[Involvement]] | None = None,
    ) -> None:
        if patch.summary is None:
            raise InvalidInputError("stored item requires SUMMARY")
        self._items[patch.ref] = patch
        self._gone.discard(patch.ref)
        self._inaccessible.discard(patch.ref)
        if involvements is None:
            return
        for account_id, how in involvements.items():
            self._involvements[(patch.ref, account_id)] = how

    def mark_gone(self, ref: ItemRef) -> None:
        self._items.pop(ref, None)
        self._inaccessible.discard(ref)
        self._gone.add(ref)

    def mark_inaccessible(self, ref: ItemRef) -> None:
        self._items.pop(ref, None)
        self._gone.discard(ref)
        self._inaccessible.add(ref)

    def put_codeowners(self, repo: RepoRef, text: str) -> None:
        self._codeowners[repo] = text

    def current_account(self) -> Account:
        return self.me

    def resolve_account(self, login: str) -> Account | None:
        return self._accounts.get(login)

    def authored(
        self,
        account: Account,
        kind: ItemKind,
        repos: frozenset[RepoRef],
        closed_since: datetime | None,
        cursor: str | None,
    ) -> Batch[ItemPatch]:
        selected = [
            patch
            for patch in self._items.values()
            if _authored_match(patch, account, kind, repos, closed_since)
        ]
        return self._page(selected, cursor, parts=_SUMMARY_ONLY, search=False)

    def search(self, query: SearchQuery, cursor: str | None) -> Batch[ItemPatch]:
        selected = [patch for patch in self._items.values() if self._search_match(patch, query)]
        return self._page(
            selected,
            cursor,
            parts=_SUMMARY_ONLY,
            search=True,
            stop_before=query.updated_since,
        )

    def updated_in_repo(
        self,
        repo: RepoRef,
        kind: ItemKind,
        since: datetime | None,
        cursor: str | None,
        parts: frozenset[Part] = _SUMMARY_ONLY,
    ) -> Batch[ItemPatch]:
        wanted = parts | _SUMMARY_ONLY
        selected = [
            patch for patch in self._items.values() if _repo_match(patch, repo, kind, since)
        ]
        return self._page(selected, cursor, parts=wanted, search=False, stop_before=since)

    def fetch(self, refs: Sequence[ItemRef], parts: frozenset[Part]) -> FetchResult:
        wanted = parts | _SUMMARY_ONLY
        patches: list[ItemPatch] = []
        gone: list[ItemRef] = []
        inaccessible: list[ItemRef] = []
        for ref in refs:
            if ref in self._gone:
                gone.append(ref)
                continue
            stored = self._items.get(ref)
            if stored is None or ref in self._inaccessible:
                inaccessible.append(ref)
                continue
            patches.append(_project(stored, wanted))
        return FetchResult(
            patches=tuple(patches),
            gone=tuple(gone),
            inaccessible=tuple(inaccessible),
            cost=1 if refs else 0,
        )

    def codeowners(self, repo: RepoRef) -> str | None:
        return self._codeowners.get(repo)

    def _search_match(self, patch: ItemPatch, query: SearchQuery) -> bool:
        summary = _summary(patch)
        if summary.state != ItemState.OPEN:
            return False
        if query.repo is not None and patch.ref.repo != query.repo:
            return False
        if query.kind is not None and patch.ref.kind != query.kind:
            return False
        if query.keyword is not None and query.keyword not in summary.title + summary.body:
            return False
        if query.involves is None:
            return True
        how = self._involvements.get((patch.ref, query.involves.id), frozenset())
        if query.how is None:
            return bool(how)
        return query.how in how

    def _page(
        self,
        patches: list[ItemPatch],
        cursor: str | None,
        *,
        parts: frozenset[Part],
        search: bool,
        stop_before: datetime | None = None,
    ) -> Batch[ItemPatch]:
        ordered = sorted(patches, key=lambda patch: _summary(patch).updated_at, reverse=True)
        start = _cursor_index(cursor, len(ordered))
        window = ordered[start : start + self.page_size]
        if (
            stop_before is not None
            and window
            and all(_summary(patch).updated_at < stop_before for patch in window)
        ):
            return Batch(
                items=(),
                next_cursor=None,
                total_count=len(ordered),
                cost=1,
                search_requests=1 if search else 0,
            )
        nxt = start + len(window)
        next_cursor = str(nxt) if nxt < len(ordered) else None
        return Batch(
            items=tuple(_project(patch, parts) for patch in window),
            next_cursor=next_cursor,
            total_count=len(ordered),
            cost=1,
            search_requests=1 if search else 0,
        )


def _summary(patch: ItemPatch) -> Summary:
    if patch.summary is None:
        raise InvalidInputError("stored item requires SUMMARY")
    return patch.summary.data


def _authored_match(
    patch: ItemPatch,
    account: Account,
    kind: ItemKind,
    repos: frozenset[RepoRef],
    closed_since: datetime | None,
) -> bool:
    summary = _summary(patch)
    if patch.ref.kind != kind:
        return False
    if repos and patch.ref.repo not in repos:
        return False
    if summary.author is None or summary.author.id != account.id:
        return False
    if closed_since is None:
        return summary.state == ItemState.OPEN
    if summary.state == ItemState.OPEN or summary.closed_at is None:
        return False
    return summary.closed_at >= closed_since


def _repo_match(patch: ItemPatch, repo: RepoRef, kind: ItemKind, since: datetime | None) -> bool:
    summary = _summary(patch)
    if patch.ref.repo != repo or patch.ref.kind != kind:
        return False
    if since is None:
        return summary.state == ItemState.OPEN
    if summary.state == ItemState.OPEN:
        return True
    closed_at = summary.closed_at or summary.updated_at
    return closed_at >= since


def _project(patch: ItemPatch, parts: frozenset[Part]) -> ItemPatch:
    return replace(
        patch,
        files=patch.files if Part.FILES in parts else None,
        checks=patch.checks if Part.CHECKS in parts else None,
        reviews=patch.reviews if Part.REVIEWS in parts else None,
        activities=patch.activities if Part.ACTIVITIES in parts else None,
        links=patch.links if Part.LINKS in parts else None,
    )


def _cursor_index(cursor: str | None, total: int) -> int:
    if cursor is None:
        return 0
    if not cursor.isdigit():
        raise CursorExpiredError("cursor expired")
    index = int(cursor)
    if index > total:
        raise CursorExpiredError("cursor expired")
    return index
