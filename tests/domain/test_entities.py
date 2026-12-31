from datetime import UTC, datetime

import pytest

from dev_workbench.domain import PullRequest, WorkItem
from dev_workbench.domain.shared import (
    UNKNOWN,
    Account,
    Activities,
    Activity,
    ActivityKind,
    Checks,
    CheckState,
    Files,
    InvalidInputError,
    ItemKind,
    ItemRef,
    ItemState,
    Links,
    RepoRef,
    Reviews,
    Summary,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
AUTHOR = Account(forge="github", id="1", login="octo")


def _summary() -> Summary:
    return Summary(
        title="t",
        body="b",
        url="https://example.com/1",
        author=AUTHOR,
        state=ItemState.OPEN,
        created_at=WHEN,
        updated_at=WHEN,
    )


def _pr_ref(number: int = 1) -> ItemRef:
    return ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number)


def test_pull_request_parts_default_to_not_fetched() -> None:
    pr = PullRequest(ref=_pr_ref(), summary=_summary())
    assert pr.activities is None
    assert pr.links is None
    assert pr.files is None
    assert pr.checks is None
    assert pr.reviews is None


def test_empty_parts_mean_fetched_and_empty() -> None:
    pr = PullRequest(
        ref=_pr_ref(),
        summary=_summary(),
        activities=Activities(items=()),
        links=Links(items=()),
        files=Files(files=()),
        checks=Checks(state=CheckState.NONE, mergeable=UNKNOWN),
        reviews=Reviews(reviews=()),
    )
    assert pr.activities is not None
    assert pr.activities.items == ()
    assert pr.files is not None
    assert pr.files.files == ()


def test_activities_hang_on_entity() -> None:
    activity = Activity(
        id="a1",
        kind=ActivityKind.COMMENT,
        actor=AUTHOR,
        at=WHEN,
    )
    pr = PullRequest(
        ref=_pr_ref(),
        summary=_summary(),
        activities=Activities(items=(activity,)),
    )
    assert pr.activities is not None
    assert pr.activities.items[0].at == WHEN
    assert pr.activities.items[0].at.tzinfo == UTC


def test_pull_request_rejects_issue_ref() -> None:
    issue_ref = ItemRef(repo=REPO, kind=ItemKind.ISSUE, number=1)
    with pytest.raises(InvalidInputError, match="kind"):
        PullRequest(ref=issue_ref, summary=_summary())


def test_work_item_is_abstract() -> None:
    with pytest.raises(TypeError):
        WorkItem(ref=_pr_ref(), summary=_summary())  # type: ignore[abstract]
