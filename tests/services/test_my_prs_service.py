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


class _PolicyCatalog:
    def __init__(self, policy: RepoPolicy) -> None:
        self._policy = policy

    def repos(self) -> Sequence[RepoRef]:
        return (REPO,)

    def policy(self, repo: RepoRef) -> RepoPolicy:
        return self._policy


def _service(
    *patches: ItemPatch,
    catalog: _PolicyCatalog | ConfiguredCatalog | None = None,
    now: datetime = NOW,
) -> LocalMyPullRequestsService:
    items = MemoryWorkItemRepository()
    items.apply(patches)
    tracking = MemoryTrackingRepository()
    return LocalMyPullRequestsService(
        items,
        catalog or ConfiguredCatalog(parse_local_config({})),
        FrozenClock(now),
        tracking,
    )


def test_missing_parts_show_syncing() -> None:
    patch = ItemPatch(ref=_ref(1), summary=Fetched(_summary(1), WHEN, HEAD))
    cards = _service(patch).list(VIEWER)
    assert cards[0].status == "syncing"


def test_sorts_needs_me_then_drafts_then_others() -> None:
    needs_me = _ready_patch(
        1, checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN, HEAD)
    )
    draft = _ready_patch(2, summary=Fetched(_summary(2, is_draft=True), WHEN, HEAD))
    waiting = _ready_patch(3)
    cards = _service(waiting, draft, needs_me).list(VIEWER)
    assert [card.ref.number for card in cards] == [1, 2, 3]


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


def _triggered(*extra: Activity, after: datetime = WHEN) -> Fetched[Activities]:
    trigger = Activity(
        id="go",
        kind=ActivityKind.COMMENT,
        actor=ME,
        at=after + timedelta(minutes=1),
        body="/ci run",
    )
    return Fetched(Activities(items=(trigger, *extra)), WHEN)


def _action_patches() -> tuple[ItemPatch, ...]:
    later = WHEN + timedelta(hours=1)
    fresh_head = NOW - timedelta(days=1)
    return (
        _ready_patch(
            1,
            checks=Fetched(Checks(CheckState.FAILED, Mergeable.CLEAN), WHEN, HEAD),
            activities=_triggered(),
        ),
        _ready_patch(2, reviews=Fetched(Reviews(reviews=()), WHEN), activities=_triggered()),
        _ready_patch(3, activities=_triggered()),
        _ready_patch(
            4,
            checks=Fetched(Checks(CheckState.PENDING, Mergeable.CLEAN), WHEN, HEAD),
            activities=_triggered(),
        ),
        _ready_patch(
            5,
            activities=_triggered(
                Activity(
                    id="c1",
                    kind=ActivityKind.COMMENT,
                    actor=OTHER,
                    at=later,
                    body="please fix",
                )
            ),
        ),
        _ready_patch(
            6,
            checks=Fetched(Checks(CheckState.PASSED, Mergeable.CONFLICT), WHEN, HEAD),
            activities=_triggered(),
        ),
        _ready_patch(
            7,
            checks=Fetched(Checks(CheckState.PASSED, Mergeable.BEHIND), WHEN, HEAD),
            activities=_triggered(),
        ),
        _ready_patch(
            8,
            summary=Fetched(_summary(8, labels=("needs-maintainer",)), WHEN, HEAD),
            activities=_triggered(),
        ),
        _ready_patch(9),
        _ready_patch(
            10,
            summary=Fetched(_summary(10, head_committed_at=fresh_head), WHEN, HEAD),
            reviews=Fetched(Reviews(reviews=()), WHEN),
            activities=_triggered(after=fresh_head),
        ),
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (MyPrActionFilter.CODE_CHANGE, {1, 5, 6, 7}),
        (MyPrActionFilter.REPLY_COMMENT, {5}),
        (MyPrActionFilter.CI_FAILED, {1}),
        (MyPrActionFilter.CONFLICT_OR_BEHIND, {6, 7}),
        (MyPrActionFilter.PENDING_VERIFY, {4, 9}),
        (MyPrActionFilter.NEED_REVIEW, {2, 8, 10}),
        (MyPrActionFilter.NEED_REVIEW_REMIND, {2, 8}),
        (MyPrActionFilter.NEED_MERGE, {3}),
    ],
)
def test_action_filters(action: MyPrActionFilter, expected: set[int]) -> None:
    catalog = _PolicyCatalog(
        RepoPolicy(
            require_up_to_date=True,
            maintainer_labels=frozenset({"needs-maintainer"}),
            ci_trigger_command="/ci run",
        )
    )
    cards = _service(*_action_patches(), catalog=catalog).list(VIEWER, MyPrQuery(action=action))
    assert {card.ref.number for card in cards} == expected


@pytest.mark.parametrize(
    ("number", "remind"),
    [
        (2, True),
        (3, False),
        (8, True),
        (10, False),
    ],
)
def test_stale_review_marks_remind(number: int, remind: bool) -> None:
    catalog = _PolicyCatalog(
        RepoPolicy(
            require_up_to_date=True,
            maintainer_labels=frozenset({"needs-maintainer"}),
            ci_trigger_command="/ci run",
        )
    )
    cards = {
        card.ref.number: card for card in _service(*_action_patches(), catalog=catalog).list(VIEWER)
    }
    assert cards[number].needs_review_remind is remind


def test_hidden_prs_leave_default_list_and_appear_when_only_hidden() -> None:
    items = MemoryWorkItemRepository()
    items.apply(
        (_ready_patch(1), _ready_patch(2, summary=Fetched(_summary(2, is_draft=True), WHEN, HEAD)))
    )
    tracking = MemoryTrackingRepository()
    tracking.save(tracking.get(VIEWER.owner_id, _ref(1)).dismiss_inbox(WHEN))
    tracking.save(tracking.get(VIEWER.owner_id, _ref(2)).dismiss_inbox(WHEN, while_draft=True))
    service = LocalMyPullRequestsService(
        items,
        ConfiguredCatalog(parse_local_config({})),
        FrozenClock(NOW),
        tracking,
    )
    assert [card.ref.number for card in service.list(VIEWER)] == []
    hidden = service.list(VIEWER, MyPrQuery(only_hidden=True))
    assert {card.ref.number for card in hidden} == {1, 2}


def test_draft_hide_returns_after_ready() -> None:
    items = MemoryWorkItemRepository()
    items.apply((_ready_patch(1),))
    tracking = MemoryTrackingRepository()
    tracking.save(tracking.get(VIEWER.owner_id, _ref(1)).dismiss_inbox(WHEN, while_draft=True))
    service = LocalMyPullRequestsService(
        items,
        ConfiguredCatalog(parse_local_config({})),
        FrozenClock(NOW),
        tracking,
    )
    assert [card.ref.number for card in service.list(VIEWER)] == [1]
    assert service.list(VIEWER, MyPrQuery(only_hidden=True)) == ()
