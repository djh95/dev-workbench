from datetime import UTC, datetime

import pytest

from dev_workbench.domain.issue import Issue
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import IssueType, ItemKind, ItemState
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import Summary
from dev_workbench.domain.shared.values import Account, ItemRef, RepoRef

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
AUTHOR = Account(forge="github", id="1", login="octo")
POLICY = RepoPolicy()


def _issue(*, title: str = "plain", labels: tuple[str, ...] = ()) -> Issue:
    return Issue(
        ref=ItemRef(repo=REPO, kind=ItemKind.ISSUE, number=1),
        summary=Summary(
            title=title,
            body="body",
            url="https://example.com/1",
            author=AUTHOR,
            state=ItemState.OPEN,
            created_at=WHEN,
            updated_at=WHEN,
            labels=labels,
        ),
    )


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (("bug",), IssueType.BUG),
        (("Defect",), IssueType.BUG),
        (("缺陷",), IssueType.BUG),
        (("rfc",), IssueType.DESIGN),
        (("design",), IssueType.DESIGN),
        (("设计",), IssueType.DESIGN),
        (("feature",), IssueType.FEATURE),
        (("enhancement",), IssueType.FEATURE),
        (("功能",), IssueType.FEATURE),
        (("tracking",), IssueType.TRACKING),
        (("epic",), IssueType.TRACKING),
        (("跟踪",), IssueType.TRACKING),
        (("help wanted",), IssueType.OTHER),
        ((), IssueType.OTHER),
    ],
)
def test_label_mapping(labels: tuple[str, ...], expected: IssueType) -> None:
    assert _issue(labels=labels).classify(POLICY) is expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("bug: crash on start", IssueType.BUG),
        ("[Bug] crash on start", IssueType.BUG),
        ("RFC: cache layout", IssueType.DESIGN),
        ("[design] cache layout", IssueType.DESIGN),
        ("feature: dark mode", IssueType.FEATURE),
        ("feat: dark mode", IssueType.FEATURE),
        ("[Feature] dark mode", IssueType.FEATURE),
        ("tracking: 1.0", IssueType.TRACKING),
        ("[epic] 1.0", IssueType.TRACKING),
        ("[bug]", IssueType.BUG),
        ("[bugfix] crash on start", IssueType.OTHER),
        ("please look at this", IssueType.OTHER),
    ],
)
def test_title_prefix_mapping(title: str, expected: IssueType) -> None:
    assert _issue(title=title).classify(POLICY) is expected


def test_policy_label_map_overrides_defaults() -> None:
    policy = RepoPolicy(issue_types={"kind/bug": IssueType.BUG, "bug": IssueType.FEATURE})
    assert _issue(labels=("kind/bug",)).classify(policy) is IssueType.BUG
    assert _issue(labels=("bug",)).classify(policy) is IssueType.FEATURE


def test_label_wins_over_title_prefix() -> None:
    assert _issue(title="RFC: something", labels=("bug",)).classify(POLICY) is IssueType.BUG


def test_issue_rejects_pull_request_ref() -> None:
    with pytest.raises(InvalidInputError, match="kind"):
        Issue(
            ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
            summary=_issue().summary,
        )
