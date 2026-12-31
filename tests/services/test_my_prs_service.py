from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain.memory import FrozenClock, MemoryWorkItemRepository
from dev_workbench.domain.shared import (
    Account,
    Activities,
    Checks,
    CheckState,
    CommitSha,
    Fetched,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Mergeable,
    RepoRef,
    Review,
    ReviewKind,
    Reviews,
    Summary,
)
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.catalog import ConfiguredCatalog
from dev_workbench.infra.config import parse_local_config
from dev_workbench.services.my_prs import (
    LocalMyPullRequestsService,
    MyPrActionFilter,
    MyPrQuery,
    MyPrScope,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
NOW = WHEN + timedelta(days=6)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME)


def _ref(number: int) -> ItemRef:
    return ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number)


def _summary(number: int, **overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": f"pr-{number}",
        "body": "body",
        "url": f"https://example.com/{number}",
        "author": ME,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
        "head_sha": HEAD,
        "head_committed_at": WHEN,
    }
    values.update(overrides)
    return Summary(**values)  # type: ignore[arg-type]


def _ready_patch(number: int, **parts: object) -> ItemPatch:
    fetched_at = WHEN
    summary = parts.pop("summary", Fetched(_summary(number), fetched_at, HEAD))
    checks = parts.pop(
        "checks", Fetched(Checks(CheckState.PASSED, Mergeable.CLEAN), fetched_at, HEAD)
    )
    reviews = parts.pop(
        "reviews",
        Fetched(
            Reviews(
                reviews=(
                    Review(
                        id="ok",
                        author=OTHER,
                        kind=ReviewKind.APPROVED,
                        commit_sha=HEAD,
                        submitted_at=WHEN,
                    ),
                )
            ),
            fetched_at,
        ),
    )
    activities = parts.pop("activities", Fetched(Activities(items=()), fetched_at))
    return ItemPatch(
        ref=_ref(number),
        summary=summary,  # type: ignore[arg-type]
        checks=checks,  # type: ignore[arg-type]
        reviews=reviews,  # type: ignore[arg-type]
        activities=activities,  # type: ignore[arg-type]
    )


def _service(*patches: ItemPatch) -> LocalMyPullRequestsService:
    items = MemoryWorkItemRepository()
    items.apply(patches)
    return LocalMyPullRequestsService(
        items, ConfiguredCatalog(parse_local_config({})), FrozenClock(NOW)
    )


def test_missing_parts_show_syncing() -> None:
    patch = ItemPatch(ref=_ref(1), summary=Fetched(_summary(1), WHEN, HEAD))
    cards = _service(patch).list(VIEWER)
    assert cards[0].status == "syncing"


def test_non_drafts_sort_before_drafts() -> None:
    draft = _ready_patch(1, summary=Fetched(_summary(1, is_draft=True), WHEN, HEAD))
    ready = _ready_patch(2)
    cards = _service(draft, ready).list(VIEWER)
    assert [card.ref.number for card in cards] == [2, 1]


def test_needs_me_and_waiting_others_filters() -> None:
    failed = _ready_patch(1, checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN, HEAD))
    waiting = _ready_patch(
        2,
        reviews=Fetched(Reviews(reviews=()), WHEN),
    )
    service = _service(failed, waiting)
    needs = service.list(VIEWER, MyPrQuery(scope=MyPrScope.NEEDS_ME))
    others = service.list(VIEWER, MyPrQuery(scope=MyPrScope.WAITING_OTHERS))
    assert [card.status for card in needs] == ["ci_failed"]
    assert [card.status for card in others] == ["waiting_review"]


@pytest.mark.parametrize(
    ("action", "status"),
    [
        (MyPrActionFilter.CI_FAILED, "ci_failed"),
        (MyPrActionFilter.CODE_CHANGE, "ci_failed"),
        (MyPrActionFilter.NEED_REVIEW, "waiting_review"),
        (MyPrActionFilter.NEED_REVIEW_REMIND, "waiting_review"),
        (MyPrActionFilter.NEED_MERGE, "mergeable"),
        (MyPrActionFilter.PENDING_VERIFY, "waiting_checks"),
    ],
)
def test_action_filters(action: MyPrActionFilter, status: str) -> None:
    patches = {
        "ci_failed": _ready_patch(
            1, checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN, HEAD)
        ),
        "waiting_review": _ready_patch(2, reviews=Fetched(Reviews(reviews=()), WHEN)),
        "mergeable": _ready_patch(3),
        "waiting_checks": _ready_patch(
            4, checks=Fetched(Checks(CheckState.PENDING, Mergeable.CLEAN), WHEN, HEAD)
        ),
    }
    cards = _service(*patches.values()).list(VIEWER, MyPrQuery(action=action))
    assert status in {card.status for card in cards}
    assert all(status == card.status or action is MyPrActionFilter.CODE_CHANGE for card in cards)
