import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dev_workbench.domain.ports import Involvement, SearchQuery
from dev_workbench.domain.shared.enums import ItemKind, LinkKind, Part
from dev_workbench.domain.shared.values import Account, ItemRef, RepoRef
from dev_workbench.infra.forges.github.gateway import GhApi, GhResult, GitHubGateway
from dev_workbench.infra.forges.github.references import (
    list_reference_subjects,
    reference_closed_since,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
ME = Account(forge="github", id="1", login="me")
PR = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)


class _Scripted:
    def __init__(self, replies: list[GhResult]) -> None:
        self.replies = replies
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args: list[str], stdin: str | None) -> GhResult:
        self.calls.append((args, stdin))
        return self.replies.pop(0)


def _fixture(name: str) -> str:
    return Path(__file__).with_name("fixtures").joinpath(name).read_text()


def _ok_fixture(name: str) -> GhResult:
    return GhResult(status=200, headers={}, body=_fixture(name))


def _gateway(replies: list[GhResult]) -> tuple[GitHubGateway, _Scripted]:
    scripted = _Scripted(replies)
    return GitHubGateway(api=GhApi(scripted)), scripted


def _query(scripted: _Scripted, index: int = 0) -> str:
    body = json.loads(scripted.calls[index][1] or "{}")
    return str(body["variables"]["q"])


def test_authored_issues_maps_recorded_sample() -> None:
    gateway, scripted = _gateway([_ok_fixture("github_authored_issues.json")])
    batch = gateway.authored(ME, ItemKind.ISSUE, frozenset({REPO}), None, None)
    assert [patch.ref.number for patch in batch.items] == [7]
    assert batch.items[0].ref.kind == ItemKind.ISSUE
    assert batch.items[0].summary is not None
    assert batch.items[0].summary.data.title == "authored issue"
    query = _query(scripted)
    assert "author:me" in query
    assert "is:issue" in query
    assert "is:open" in query


@pytest.mark.parametrize(
    ("how", "token", "fixture", "number", "kind"),
    [
        (
            Involvement.PARTICIPATED,
            "involves:me",
            "github_involves_participated.json",
            11,
            ItemKind.PULL_REQUEST,
        ),
        (
            Involvement.MENTIONED,
            "mentions:me",
            "github_involves_mentioned.json",
            12,
            ItemKind.ISSUE,
        ),
        (Involvement.ASSIGNED, "assignee:me", "github_involves_assigned.json", 13, ItemKind.ISSUE),
        (
            Involvement.REVIEW_REQUESTED,
            "review-requested:me",
            "github_involves_review_requested.json",
            14,
            ItemKind.PULL_REQUEST,
        ),
    ],
)
def test_involving_search_maps_each_recorded_source(
    how: Involvement, token: str, fixture: str, number: int, kind: ItemKind
) -> None:
    gateway, scripted = _gateway([_ok_fixture(fixture)])
    batch = gateway.search(SearchQuery(involves=ME, how=how), None)
    assert [patch.ref.number for patch in batch.items] == [number]
    assert batch.items[0].ref.kind == kind
    assert token in _query(scripted)
    assert "is:open" in _query(scripted)


def _pr_row() -> dict[str, object]:
    return {
        "number": 1,
        "title": "hello",
        "body": "",
        "html_url": "https://example.com/1",
        "state": "open",
        "created_at": "2026-12-31T06:00:00Z",
        "updated_at": "2026-12-31T06:00:00Z",
        "user": {"login": "me", "id": 1, "type": "User"},
        "draft": False,
        "head": {"sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    }


def test_fetch_maps_cross_references_and_continues_pages() -> None:
    gateway, scripted = _gateway(
        [
            GhResult(status=200, headers={}, body=json.dumps(_pr_row())),
            _ok_fixture("github_cross_refs_page1.json"),
            _ok_fixture("github_cross_refs_page2.json"),
        ]
    )
    result = gateway.fetch((PR,), frozenset({Part.LINKS}))
    patch = result.patches[0]
    assert patch.links is not None
    kinds = [(link.kind, link.source.number, link.target.number) for link in patch.links.data.items]
    assert kinds == [
        (LinkKind.REFERENCES, 21, 1),
        (LinkKind.FIXES, 22, 1),
        (LinkKind.FIXES, 1, 23),
        (LinkKind.DUPLICATES, 1, 24),
    ]
    assert "after" in (scripted.calls[2][1] or "")
    assert result.cost == 3


def test_reference_subjects_include_open_and_recently_closed_items() -> None:
    gateway, scripted = _gateway(
        [
            _ok_fixture("github_search_empty.json"),
            _ok_fixture("github_search_empty.json"),
            _ok_fixture("github_authored_issues.json"),
            _ok_fixture("github_authored_closed_recent.json"),
        ]
    )
    refs = list_reference_subjects(gateway, (ME,), frozenset({REPO}), WHEN)
    assert [ref.number for ref in refs] == [7, 8]
    closed_query = _query(scripted, 3)
    since = reference_closed_since(WHEN).date().isoformat()
    assert f"closed:>={since}" in closed_query
    assert since == (WHEN - timedelta(days=90)).date().isoformat()
