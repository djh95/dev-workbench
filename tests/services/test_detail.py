from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain.memory import FrozenClock, MemoryWorkItemRepository
from dev_workbench.domain.memory_tracking import MemoryTrackingRepository
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared import (
    Account,
    Activities,
    Activity,
    ActivityKind,
    Fetched,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Link,
    LinkKind,
    Links,
    RepoRef,
    Summary,
)
from dev_workbench.domain.shared.errors import NotFoundError
from dev_workbench.domain.viewer import Viewer
from dev_workbench.services.detail import LocalDetailService

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
NOW = WHEN + timedelta(hours=1)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME)


class _Catalog:
    def repos(self) -> Sequence[RepoRef]:
        return (REPO,)

    def policy(self, repo: RepoRef) -> RepoPolicy:
        del repo
        return RepoPolicy()


def _ref(number: int, kind: ItemKind = ItemKind.ISSUE) -> ItemRef:
    return ItemRef(repo=REPO, kind=kind, number=number)


def _summary(*, title: str = "issue", body: str = "body", author: Account = OTHER) -> Summary:
    return Summary(
        title=title,
        body=body,
        url="https://example.com/octo/demo/issues/1",
        author=author,
        state=ItemState.OPEN,
        created_at=WHEN,
        updated_at=WHEN,
    )


def _service(items: MemoryWorkItemRepository) -> LocalDetailService:
    return LocalDetailService(items, MemoryTrackingRepository(), _Catalog(), FrozenClock(NOW))


def test_detail_returns_summary_activities_and_reasons() -> None:
    items = MemoryWorkItemRepository()
    items.apply(
        (
            ItemPatch(
                ref=_ref(1),
                summary=Fetched(_summary(body="please look @me"), WHEN),
                activities=Fetched(
                    Activities(
                        items=(
                            Activity(
                                id="a1",
                                kind=ActivityKind.COMMENT,
                                actor=OTHER,
                                at=WHEN,
                                body="hello",
                                url="https://example.com/c/1",
                            ),
                        )
                    ),
                    WHEN,
                ),
            ),
        )
    )
    detail = _service(items).detail(VIEWER, _ref(1))
    assert detail.title == "issue"
    assert detail.body == "please look @me"
    assert detail.activities is not None
    assert detail.activities[0].body == "hello"
    assert "mentioned" in detail.reasons


def test_related_reuses_explicit_links() -> None:
    items = MemoryWorkItemRepository()
    items.apply(
        (
            ItemPatch(
                ref=_ref(1),
                summary=Fetched(_summary(), WHEN),
                links=Fetched(
                    Links(items=(Link(source=_ref(1), target=_ref(2), kind=LinkKind.FIXES),)),
                    WHEN,
                ),
            ),
            ItemPatch(ref=_ref(2), summary=Fetched(_summary(title="other"), WHEN)),
        )
    )
    related = _service(items).related(VIEWER, _ref(1))
    assert len(related) == 1
    assert related[0].kind == "explicit"
    assert related[0].title == "other"


def test_missing_item_raises_not_found() -> None:
    with pytest.raises(NotFoundError):
        _service(MemoryWorkItemRepository()).detail(VIEWER, _ref(9))


def test_unfetched_activities_stay_unknown() -> None:
    items = MemoryWorkItemRepository()
    items.apply((ItemPatch(ref=_ref(1), summary=Fetched(_summary(), WHEN)),))
    assert _service(items).detail(VIEWER, _ref(1)).activities is None
