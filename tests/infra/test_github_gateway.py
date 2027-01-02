import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from dev_workbench.domain.ports import SearchQuery
from dev_workbench.domain.shared.enums import CheckState, ItemKind, ItemState, Mergeable, Part
from dev_workbench.domain.shared.errors import (
    AuthExpiredError,
    CursorExpiredError,
    ForgeUnavailableError,
    RateLimitedError,
)
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef
from dev_workbench.infra.forges.github.gateway import GhApi, GhResult, GitHubGateway

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
ME = Account(forge="github", id="1", login="me")
ALIAS = Account(forge="github", id="8", login="alias")


class _Scripted:
    def __init__(self, replies: list[GhResult | Exception]) -> None:
        self.replies = replies
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args: list[str], stdin: str | None) -> GhResult:
        self.calls.append((args, stdin))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _ok(body: object, status: int = 200, headers: dict[str, str] | None = None) -> GhResult:
    return GhResult(status=status, headers=headers or {}, body=json.dumps(body))


def _gateway(replies: list[GhResult | Exception]) -> tuple[GitHubGateway, _Scripted]:
    scripted = _Scripted(replies)
    return GitHubGateway(api=GhApi(scripted)), scripted


def _search_payload(**overrides: object) -> dict[str, object]:
    search = {
        "issueCount": 1,
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [
            {
                "number": 1,
                "title": "hello",
                "body": "world",
                "url": "https://example.com/1",
                "isDraft": False,
                "updatedAt": "2026-12-31T06:00:00Z",
                "createdAt": "2026-12-31T06:00:00Z",
                "author": {"login": "me", "databaseId": 1},
                "repository": {"nameWithOwner": "octo/demo", "isPrivate": False},
            }
        ],
    }
    search.update(overrides)
    return {"data": {"search": search, "rateLimit": {"cost": 3}}}


def test_current_and_resolve_account() -> None:
    gateway, _ = _gateway(
        [
            _ok({"login": "me", "id": 1, "type": "User"}),
            _ok({"login": "other", "id": 2, "type": "User"}),
            GhResult(status=404, headers={}, body="{}"),
        ]
    )
    assert gateway.current_account() == ME
    assert gateway.resolve_account("other") == Account(forge="github", id="2", login="other")
    assert gateway.resolve_account("missing") is None


def test_search_counts_cost_and_requests() -> None:
    gateway, scripted = _gateway([_ok(_search_payload())])
    batch = gateway.search(SearchQuery(repo=REPO, kind=ItemKind.PULL_REQUEST), None)
    assert [patch.ref.number for patch in batch.items] == [1]
    assert batch.cost == 3
    assert batch.search_requests == 1
    assert scripted.calls[0][0][:4] == ["api", "--include", "-X", "POST"]
    body = json.loads(scripted.calls[0][1] or "{}")
    assert "sort:updated-desc" in body["variables"]["q"]


def test_search_stops_when_page_is_older_than_since() -> None:
    payload = _search_payload(
        pageInfo={"hasNextPage": True, "endCursor": "abc"},
        nodes=[
            {
                "number": 1,
                "title": "old",
                "body": "",
                "url": "https://example.com/1",
                "isDraft": False,
                "updatedAt": "2026-12-30T06:00:00Z",
                "createdAt": "2026-12-30T06:00:00Z",
                "author": {"login": "me", "databaseId": 1},
                "repository": {"nameWithOwner": "octo/demo", "isPrivate": False},
            }
        ],
    )
    gateway, scripted = _gateway([_ok(payload)])
    batch = gateway.search(SearchQuery(updated_since=WHEN), None)
    assert batch.items
    assert batch.next_cursor is None
    body = json.loads(scripted.calls[0][1] or "{}")
    assert "sort:updated-desc" in body["variables"]["q"]


def test_search_exposes_thousand_cap() -> None:
    gateway, _ = _gateway(
        [_ok(_search_payload(issueCount=1000, pageInfo={"hasNextPage": True, "endCursor": "n"}))]
    )
    batch = gateway.search(SearchQuery(), None)
    assert batch.total_count == 1000


def test_authored_builds_open_query() -> None:
    gateway, scripted = _gateway([_ok(_search_payload())])
    gateway.authored(ME, ItemKind.PULL_REQUEST, frozenset({REPO}), None, None)
    body = json.loads(scripted.calls[0][1] or "{}")
    assert "author:me" in body["variables"]["q"]
    assert "is:open" in body["variables"]["q"]
    assert "sort:updated-desc" in body["variables"]["q"]


def test_authored_closed_marks_merged_pull_request() -> None:
    payload = _search_payload(
        nodes=[
            {
                "number": 2,
                "title": "merged",
                "body": "",
                "url": "https://example.com/2",
                "isDraft": False,
                "merged": True,
                "state": "MERGED",
                "updatedAt": "2026-12-31T06:00:00Z",
                "createdAt": "2026-12-30T06:00:00Z",
                "closedAt": "2026-12-31T06:00:00Z",
                "author": {"login": "me", "databaseId": 1, "__typename": "User"},
                "repository": {"nameWithOwner": "octo/demo", "isPrivate": False},
            }
        ]
    )
    gateway, scripted = _gateway([_ok(payload)])
    batch = gateway.authored(ME, ItemKind.PULL_REQUEST, frozenset({REPO}), WHEN, None)
    assert batch.items[0].summary is not None
    assert batch.items[0].summary.data.state == ItemState.MERGED
    body = json.loads(scripted.calls[0][1] or "{}")
    assert "is:closed" in body["variables"]["q"]
    assert "merged" in body["query"]
    assert "sort:updated-desc" in body["variables"]["q"]


def _fixture(name: str) -> str:
    return Path(__file__).with_name("fixtures").joinpath(name).read_text()


def test_authored_maps_alias_pull_requests_and_pages() -> None:
    gateway, scripted = _gateway(
        [
            GhResult(status=200, headers={}, body=_fixture("github_authored_prs.json")),
            GhResult(status=200, headers={}, body=_fixture("github_authored_prs_page2.json")),
        ]
    )
    first = gateway.authored(ALIAS, ItemKind.PULL_REQUEST, frozenset({REPO}), None, None)
    assert [patch.ref.number for patch in first.items] == [4]
    assert first.next_cursor == "page-2"
    summary = first.items[0].summary
    assert summary is not None
    assert summary.data.author == ALIAS
    assert summary.data.is_draft is True
    assert summary.data.is_private is True
    assert summary.data.head_sha == CommitSha("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
    assert first.items[0].files is None
    body = json.loads(scripted.calls[0][1] or "{}")
    assert "author:alias" in body["variables"]["q"]
    assert "is:pr" in body["variables"]["q"]
    assert "repo:octo/demo" in body["variables"]["q"]
    second = gateway.authored(
        ALIAS, ItemKind.PULL_REQUEST, frozenset({REPO}), None, first.next_cursor
    )
    assert [patch.ref.number for patch in second.items] == [1]
    assert second.next_cursor is None
    assert second.items[0].summary is not None
    assert second.items[0].summary.data.author == ME


def test_search_marks_bot_author() -> None:
    payload = _search_payload(
        nodes=[
            {
                "number": 3,
                "title": "bot",
                "body": "",
                "url": "https://example.com/3",
                "isDraft": False,
                "state": "OPEN",
                "updatedAt": "2026-12-31T06:00:00Z",
                "createdAt": "2026-12-31T06:00:00Z",
                "author": {"login": "dependabot", "databaseId": 9, "__typename": "Bot"},
                "repository": {"nameWithOwner": "octo/demo", "isPrivate": False},
            }
        ]
    )
    gateway, _ = _gateway([_ok(payload)])
    batch = gateway.search(SearchQuery(kind=ItemKind.PULL_REQUEST), None)
    assert batch.items[0].summary is not None
    author = batch.items[0].summary.data.author
    assert author is not None
    assert author.is_bot is True


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (GhResult(status=401, headers={}, body="Bad credentials"), AuthExpiredError),
        (
            GhResult(status=403, headers={"x-ratelimit-remaining": "0"}, body="rate limit"),
            RateLimitedError,
        ),
        (
            GhResult(status=403, headers={"retry-after": "30"}, body="secondary rate limit"),
            RateLimitedError,
        ),
        (GhResult(status=422, headers={}, body="cursor invalid"), CursorExpiredError),
    ],
)
def test_auth_rate_limit_and_cursor_errors(reply: GhResult, error: type[Exception]) -> None:
    gateway, _ = _gateway([reply])
    with pytest.raises(error):
        if error is CursorExpiredError:
            gateway.search(SearchQuery(), "bad")
        else:
            gateway.current_account()


def test_timeout_shrinks_search_page_and_counts_retry() -> None:
    gateway, scripted = _gateway(
        [TimeoutError("timeout"), _ok(_search_payload(issueCount=0, nodes=[]))]
    )
    batch = gateway.search(SearchQuery(), None)
    assert batch.items == ()
    assert batch.search_requests == 2
    second = json.loads(scripted.calls[1][1] or "{}")
    assert second["variables"]["n"] == 25


def test_updated_in_repo_pages_and_stops_before_since() -> None:
    row = {
        "number": 1,
        "title": "hello",
        "body": "",
        "html_url": "https://example.com/1",
        "state": "open",
        "created_at": "2026-12-30T06:00:00Z",
        "updated_at": "2026-12-30T06:00:00Z",
        "user": {"login": "me", "id": 1, "type": "User"},
        "draft": False,
    }
    gateway, _ = _gateway([_ok([row])])
    batch = gateway.updated_in_repo(REPO, ItemKind.PULL_REQUEST, WHEN, None)
    assert batch.items
    assert batch.next_cursor is None
    assert batch.items[0].files is None


def test_updated_in_repo_attaches_files_in_same_batch() -> None:
    row = {
        "number": 1,
        "title": "hello",
        "body": "",
        "html_url": "https://example.com/1",
        "state": "open",
        "created_at": "2026-12-30T06:00:00Z",
        "updated_at": "2026-12-31T06:00:00Z",
        "user": {"login": "me", "id": 1, "type": "User"},
        "draft": False,
        "head": {"sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    }
    gateway, scripted = _gateway(
        [
            _ok([row]),
            GhResult(status=200, headers={}, body=_fixture("github_repo_pr_files.json")),
        ]
    )
    batch = gateway.updated_in_repo(
        REPO,
        ItemKind.PULL_REQUEST,
        None,
        None,
        frozenset({Part.SUMMARY, Part.FILES}),
    )
    assert batch.cost == 2
    files = batch.items[0].files
    assert files is not None
    assert files.data.complete is True
    assert files.data.total_count == 2
    assert [item.path for item in files.data.files] == ["src/a.py", "docs/readme.md"]
    assert "p1:pullRequest" in (scripted.calls[1][1] or "")


def test_fetch_marks_files_incomplete_over_platform_limit() -> None:
    nodes = [{"path": f"src/f{index}.py", "additions": 1, "deletions": 0} for index in range(3000)]
    detail = {
        "data": {
            "repository": {
                "pullRequest": {
                    "changedFiles": 3001,
                    "files": {
                        "pageInfo": {"hasNextPage": False, "endCursor": "files-end"},
                        "nodes": nodes,
                    },
                    "mergeable": "MERGEABLE",
                    "mergeStateStatus": "CLEAN",
                    "commits": {"nodes": []},
                }
            },
            "rateLimit": {"cost": 1},
        }
    }
    gateway, _ = _gateway([_ok(_pr_row()), _ok(detail)])
    result = gateway.fetch(
        (ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),),
        frozenset({Part.FILES}),
    )
    files = result.patches[0].files
    assert files is not None
    assert files.data.complete is False
    assert files.data.total_count == 3001
    assert len(files.data.files) == 3000


def test_codeowners_reads_first_existing_file() -> None:
    encoded = "KiBtZQo="  # "* me\n"
    gateway, _ = _gateway(
        [
            GhResult(status=404, headers={}, body="{}"),
            _ok({"content": encoded}),
        ]
    )
    assert gateway.codeowners(REPO) == "* me\n"


def test_fetch_separates_gone_and_inaccessible() -> None:
    gone = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2)
    missing = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=9)
    gateway, _ = _gateway(
        [
            _ok(
                {
                    "number": 1,
                    "title": "hello",
                    "body": "",
                    "html_url": "https://example.com/1",
                    "state": "open",
                    "created_at": "2026-12-31T06:00:00Z",
                    "updated_at": "2026-12-31T06:00:00Z",
                    "user": {"login": "me", "id": 1, "type": "User"},
                    "draft": False,
                }
            ),
            GhResult(status=410, headers={}, body="{}"),
            GhResult(status=404, headers={}, body="{}"),
        ]
    )
    result = gateway.fetch(
        (ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1), gone, missing),
        frozenset(),
    )
    assert [patch.ref.number for patch in result.patches] == [1]
    assert result.gone == (gone,)
    assert result.inaccessible == (missing,)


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


def test_fetch_returns_only_requested_parts() -> None:
    detail = Path(__file__).with_name("fixtures").joinpath("github_pr_detail.json").read_text()
    gateway, scripted = _gateway(
        [
            _ok(_pr_row()),
            GhResult(status=200, headers={}, body=detail),
            GhResult(status=200, headers={}, body=_fixture("github_pr_files_page2.json")),
        ]
    )
    result = gateway.fetch(
        (ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),),
        frozenset({Part.FILES, Part.CHECKS}),
    )
    patch = result.patches[0]
    assert patch.summary is not None
    assert patch.files is not None
    assert patch.files.data.complete is True
    assert patch.files.data.total_count == 3
    assert [item.path for item in patch.files.data.files] == ["src/a.py", "src/b.py", "src/c.py"]
    assert patch.checks is not None
    assert patch.checks.data.state == CheckState.FAILED
    assert patch.checks.data.mergeable == Mergeable.CONFLICT
    assert patch.checks.data.failed[0].name == "check"
    assert patch.reviews is None
    assert patch.activities is None
    assert result.cost == 4
    assert scripted.calls[1][0][3] == "POST"
    assert "after" in (scripted.calls[2][1] or "")


def test_fetch_maps_reviews_and_incomplete_activities() -> None:
    detail = Path(__file__).with_name("fixtures").joinpath("github_pr_detail.json").read_text()
    gateway, _ = _gateway([_ok(_pr_row()), GhResult(status=200, headers={}, body=detail)])
    result = gateway.fetch(
        (ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),),
        frozenset({Part.REVIEWS, Part.ACTIVITIES}),
    )
    patch = result.patches[0]
    assert patch.files is None
    assert patch.reviews is not None
    assert patch.reviews.data.reviews[0].author is not None
    assert patch.reviews.data.requested[0].login == "reviewer"
    assert patch.reviews.data.threads[0].resolved is False
    assert patch.activities is not None
    assert patch.activities.data.complete is False
    assert patch.activities.data.items[0].body == "ping"


def test_fetch_continues_check_pages_and_maps_failed_status() -> None:
    gateway, scripted = _gateway(
        [
            _ok(_pr_row()),
            GhResult(status=200, headers={}, body=_fixture("github_pr_checks_page1.json")),
            GhResult(status=200, headers={}, body=_fixture("github_pr_checks_page2.json")),
        ]
    )
    result = gateway.fetch(
        (ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),),
        frozenset({Part.CHECKS}),
    )
    patch = result.patches[0]
    assert patch.checks is not None
    assert [item.name for item in patch.checks.data.failed] == ["ci/status"]
    assert patch.checks.data.failed[0].url == "https://example.com/status"
    assert result.cost == 4
    assert "after" in (scripted.calls[2][1] or "")


def test_fetch_continues_truncated_review_pages() -> None:
    gateway, _ = _gateway(
        [
            _ok(_pr_row()),
            GhResult(status=200, headers={}, body=_fixture("github_pr_reviews_page1.json")),
            GhResult(status=200, headers={}, body=_fixture("github_pr_reviews_page2.json")),
        ]
    )
    result = gateway.fetch(
        (ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),),
        frozenset({Part.REVIEWS}),
    )
    patch = result.patches[0]
    assert patch.reviews is not None
    assert [item.id for item in patch.reviews.data.reviews] == ["R1", "R2"]
    assert patch.reviews.data.reviews[1].body == "second"


def test_fetch_rejects_incomplete_check_page() -> None:
    gateway, _ = _gateway(
        [
            _ok(_pr_row()),
            GhResult(status=200, headers={}, body=_fixture("github_pr_checks_incomplete.json")),
        ]
    )
    with pytest.raises(ForgeUnavailableError, match="cursor missing"):
        gateway.fetch(
            (ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),),
            frozenset({Part.CHECKS}),
        )
