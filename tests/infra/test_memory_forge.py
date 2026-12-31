from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain.ports import Involvement, SearchQuery
from dev_workbench.domain.shared import (
    Account,
    ChangedFile,
    Fetched,
    Files,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Part,
    RepoRef,
    Summary,
)
from dev_workbench.domain.shared.errors import CursorExpiredError
from dev_workbench.infra.memory_forge import MemoryForgeGateway

REPO = RepoRef(forge="github", owner="octo", name="demo")
OTHER_REPO = RepoRef(forge="github", owner="octo", name="other")
WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
LATER = WHEN + timedelta(hours=1)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
OPEN = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
CLOSED = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)
FOREIGN = ItemRef(repo=OTHER_REPO, kind=ItemKind.PULL_REQUEST, number=3)
SECOND = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=4)
OTHER_FORGE = Account(forge="gitlab", id="1", login="me")


def _summary(**overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": "hello",
        "body": "world",
        "url": "https://example.com/1",
        "author": ME,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
    }
    values.update(overrides)
    return Summary(**values)  # type: ignore[arg-type]


def _patch(ref: ItemRef, **parts: object) -> ItemPatch:
    summary = parts.pop("summary", Fetched(_summary(), WHEN))
    return ItemPatch(ref=ref, summary=summary, **parts)  # type: ignore[arg-type]


def _gateway() -> MemoryForgeGateway:
    gateway = MemoryForgeGateway(me=ME, page_size=1)
    gateway.put_account(OTHER)
    gateway.put_item(
        _patch(
            OPEN,
            files=Fetched(Files(files=(ChangedFile("a.py", 1, 0),)), WHEN),
        ),
        involvements={ME: frozenset({Involvement.MENTIONED})},
    )
    gateway.put_item(
        _patch(
            CLOSED,
            summary=Fetched(
                _summary(
                    title="closed",
                    state=ItemState.MERGED,
                    closed_at=LATER,
                    updated_at=LATER,
                ),
                LATER,
            ),
        )
    )
    gateway.put_item(
        _patch(
            FOREIGN,
            summary=Fetched(_summary(author=OTHER, title="foreign"), WHEN),
        )
    )
    gateway.put_codeowners(REPO, "* @me")
    return gateway


def test_resolve_account_and_current_account() -> None:
    gateway = _gateway()
    assert gateway.current_account() == ME
    assert gateway.resolve_account("other") == OTHER
    assert gateway.resolve_account("missing") is None


def test_authored_lists_open_items_and_pages() -> None:
    gateway = _gateway()
    gateway.put_item(
        _patch(SECOND, summary=Fetched(_summary(title="second", updated_at=LATER), LATER))
    )
    first = gateway.authored(ME, ItemKind.PULL_REQUEST, frozenset(), None, None)
    assert [patch.ref for patch in first.items] == [SECOND]
    assert first.next_cursor is not None
    assert first.items[0].summary is not None
    second = gateway.authored(ME, ItemKind.PULL_REQUEST, frozenset(), None, first.next_cursor)
    assert [patch.ref for patch in second.items] == [OPEN]
    assert second.next_cursor is None
    closed = gateway.authored(ME, ItemKind.PULL_REQUEST, frozenset({REPO}), LATER, None)
    assert [patch.ref for patch in closed.items] == [CLOSED]
    other_forge = gateway.authored(OTHER_FORGE, ItemKind.PULL_REQUEST, frozenset(), None, None)
    assert other_forge.items == ()


def test_expired_cursor_is_rejected() -> None:
    gateway = _gateway()
    with pytest.raises(CursorExpiredError):
        gateway.authored(ME, ItemKind.PULL_REQUEST, frozenset(), None, "nope")
    with pytest.raises(CursorExpiredError):
        gateway.search(SearchQuery(), "99")


def test_search_open_items_counts_requests_and_stops_before_since() -> None:
    gateway = _gateway()
    found = gateway.search(SearchQuery(involves=ME, how=Involvement.MENTIONED), None)
    assert [patch.ref for patch in found.items] == [OPEN]
    assert found.search_requests == 1
    assert found.cost == 1
    newer = gateway.search(SearchQuery(updated_since=WHEN), None)
    assert [patch.ref for patch in newer.items] == [OPEN]
    stopped = gateway.search(SearchQuery(updated_since=LATER), None)
    assert stopped.items
    assert stopped.next_cursor is None
    assert stopped.search_requests == 1
    other_forge = gateway.search(SearchQuery(involves=OTHER_FORGE), None)
    assert other_forge.items == ()


def test_updated_in_repo_returns_requested_parts() -> None:
    gateway = _gateway()
    batch = gateway.updated_in_repo(
        REPO, ItemKind.PULL_REQUEST, None, None, parts=frozenset({Part.FILES})
    )
    assert [patch.ref for patch in batch.items] == [OPEN]
    assert batch.items[0].summary is not None
    assert batch.items[0].files is not None
    later = MemoryForgeGateway(me=ME)
    later.put_item(_patch(OPEN))
    later.put_item(
        _patch(
            CLOSED,
            summary=Fetched(
                _summary(state=ItemState.MERGED, closed_at=LATER, updated_at=LATER),
                LATER,
            ),
        )
    )
    found = later.updated_in_repo(REPO, ItemKind.PULL_REQUEST, LATER, None)
    assert {patch.ref for patch in found.items} == {OPEN, CLOSED}


def test_fetch_separates_gone_and_inaccessible() -> None:
    gateway = _gateway()
    missing = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=9)
    gateway.mark_gone(CLOSED)
    gateway.mark_inaccessible(FOREIGN)
    result = gateway.fetch((OPEN, CLOSED, FOREIGN, missing), frozenset({Part.FILES}))
    assert [patch.ref for patch in result.patches] == [OPEN]
    assert result.patches[0].files is not None
    assert result.gone == (CLOSED,)
    assert result.inaccessible == (FOREIGN, missing)


def test_codeowners_returns_stored_text() -> None:
    gateway = _gateway()
    assert gateway.codeowners(REPO) == "* @me"
    assert gateway.codeowners(OTHER_REPO) is None
