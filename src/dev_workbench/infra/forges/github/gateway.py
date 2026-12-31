from __future__ import annotations

import base64
import json
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from dev_workbench.domain.ports import Batch, Clock, FetchResult, Involvement, SearchQuery
from dev_workbench.domain.shared.enums import UNKNOWN, ItemKind, ItemState, Part
from dev_workbench.domain.shared.errors import (
    AuthExpiredError,
    CursorExpiredError,
    ForgeUnavailableError,
    RateLimitedError,
    RequestTooLargeError,
)
from dev_workbench.domain.shared.parts import Fetched, ItemPatch, Summary
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef
from dev_workbench.infra.clock import UtcClock

_SEARCH = (  # 字段对照 cli/cli api/query_builder.go（MIT）
    "query($q:String!,$cursor:String,$n:Int!){search(query:$q,type:ISSUE,first:$n,after:$cursor){"
    "issueCount pageInfo{hasNextPage endCursor} nodes{"
    "... on PullRequest{number title body url isDraft merged state updatedAt createdAt closedAt "
    "author{login databaseId __typename} repository{nameWithOwner isPrivate}}"
    "... on Issue{number title body url state updatedAt createdAt closedAt "
    "author{login databaseId __typename} repository{nameWithOwner isPrivate}}}} rateLimit{cost}}"
)
_PAGE = 50
_CODEOWNERS = ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")
_INVOLVE = {
    Involvement.MENTIONED: "mentions",
    Involvement.ASSIGNED: "assignee",
    Involvement.REVIEW_REQUESTED: "review-requested",
}


class GitHubGateway:
    """用 gh api 读取 GitHub。fetch 区分 gone 与 inaccessible。"""

    def __init__(self, api: GhApi | None = None, clock: Clock | None = None) -> None:
        self._clock = clock or UtcClock()
        self._api = api or GhApi(clock=self._clock)
        self._page_size = _PAGE

    def current_account(self) -> Account:
        return _account(_object(self._api.request("GET", "user").body))

    def resolve_account(self, login: str) -> Account | None:
        Account(forge="github", id="0", login=login)
        result = self._api.request("GET", f"users/{login}")
        return None if result.status == 404 else _account(_object(result.body))

    def authored(
        self,
        account: Account,
        kind: ItemKind,
        repos: frozenset[RepoRef],
        closed_since: datetime | None,
        cursor: str | None,
    ) -> Batch[ItemPatch]:
        terms = [
            f"author:{account.login}",
            "is:pr" if kind == ItemKind.PULL_REQUEST else "is:issue",
        ]
        terms.append("is:open" if closed_since is None else "is:closed")
        if closed_since is not None:
            terms.append(f"closed:>={closed_since.date().isoformat()}")
        terms.extend(f"repo:{repo.owner}/{repo.name}" for repo in repos)
        return self._search(" ".join(terms), cursor, None)

    def search(self, query: SearchQuery, cursor: str | None) -> Batch[ItemPatch]:
        terms = ["is:open"]
        if query.kind is not None:
            terms.append("is:pr" if query.kind == ItemKind.PULL_REQUEST else "is:issue")
        if query.repo is not None:
            terms.append(f"repo:{query.repo.owner}/{query.repo.name}")
        if query.keyword:
            terms.append(query.keyword)
        if query.involves is not None:
            prefix = "involves" if query.how is None else _INVOLVE.get(query.how, "involves")
            terms.append(f"{prefix}:{query.involves.login}")
        return self._search(" ".join(terms), cursor, query.updated_since)

    def updated_in_repo(
        self,
        repo: RepoRef,
        kind: ItemKind,
        since: datetime | None,
        cursor: str | None,
        parts: frozenset[Part] = frozenset({Part.SUMMARY}),
    ) -> Batch[ItemPatch]:
        del parts
        page = 1 if cursor is None else _page(cursor)
        collection = "pulls" if kind == ItemKind.PULL_REQUEST else "issues"
        state = "open" if since is None else "all"
        path = (
            f"repos/{repo.owner}/{repo.name}/{collection}"
            f"?state={state}&sort=updated&direction=desc&per_page={self._page_size}&page={page}"
        )
        result = self._api.request("GET", path)
        if result.status == 404:
            raise ForgeUnavailableError("repository is inaccessible")
        rows = _array(result.body)
        patches = tuple(_patch(repo, kind, row, self._clock.now()) for row in rows)
        if (
            since is not None
            and patches
            and all(item.summary.data.updated_at < since for item in patches if item.summary)
        ):
            return Batch(patches, None, cost=1)
        nxt = str(page + 1) if len(rows) == self._page_size else None
        return Batch(patches, nxt, cost=1)

    def fetch(self, refs: Sequence[ItemRef], parts: frozenset[Part]) -> FetchResult:
        del parts
        patches: list[ItemPatch] = []
        gone: list[ItemRef] = []
        inaccessible: list[ItemRef] = []
        cost = 0
        for ref in refs:
            collection = "pulls" if ref.kind == ItemKind.PULL_REQUEST else "issues"
            result = self._api.request(
                "GET", f"repos/{ref.repo.owner}/{ref.repo.name}/{collection}/{ref.number}"
            )
            cost += 1
            if result.status == 410:
                gone.append(ref)
                continue
            if result.status != 404:
                patches.append(_patch(ref.repo, ref.kind, _object(result.body), self._clock.now()))
                continue
            inaccessible.append(ref)
        return FetchResult(tuple(patches), tuple(gone), tuple(inaccessible), cost)

    def codeowners(self, repo: RepoRef) -> str | None:
        for name in _CODEOWNERS:
            result = self._api.request("GET", f"repos/{repo.owner}/{repo.name}/contents/{name}")
            if result.status == 404:
                continue
            content = _object(result.body).get("content")
            if isinstance(content, str):
                return base64.b64decode(content).decode()
        return None

    def _search(
        self, query: str, cursor: str | None, stop_before: datetime | None
    ) -> Batch[ItemPatch]:
        requests = 0
        while True:
            requests += 1
            try:
                data = self._api.graphql(
                    _SEARCH,
                    {"q": f"{query} sort:updated-desc", "cursor": cursor, "n": self._page_size},
                )
                break
            except RequestTooLargeError:
                if self._page_size == 1:
                    raise
                self._page_size = max(1, self._page_size // 2)
        search = data.get("search")
        if not isinstance(search, dict):
            raise CursorExpiredError("cursor expired")
        raw_nodes = search.get("nodes")
        nodes = raw_nodes if isinstance(raw_nodes, list) else []
        patches = tuple(
            _graphql_patch(node, self._clock.now()) for node in nodes if isinstance(node, dict)
        )
        page = search.get("pageInfo")
        nxt = None
        if (
            isinstance(page, dict)
            and page.get("hasNextPage")
            and isinstance(page.get("endCursor"), str)
        ):
            nxt = str(page["endCursor"])
        if (
            stop_before is not None
            and patches
            and all(item.summary.data.updated_at < stop_before for item in patches if item.summary)
        ):
            nxt = None
        rate = data.get("rateLimit")
        cost = (
            int(rate["cost"]) if isinstance(rate, dict) and isinstance(rate.get("cost"), int) else 1
        )
        total = search.get("issueCount")
        return Batch(patches, nxt, total if isinstance(total, int) else None, cost, requests)


def _page(cursor: str) -> int:
    if not cursor.isdigit() or int(cursor) < 1:
        raise CursorExpiredError("cursor expired")
    return int(cursor)


def _object(body: str) -> dict[str, object]:
    data = json.loads(body)
    if not isinstance(data, dict):
        raise CursorExpiredError("cursor expired")
    return data


def _array(body: str) -> list[dict[str, object]]:
    data = json.loads(body)
    if not isinstance(data, list):
        raise CursorExpiredError("cursor expired")
    return [row for row in data if isinstance(row, dict)]


def _account(data: Mapping[str, object]) -> Account:
    ident = data.get("id", data.get("databaseId"))
    return Account(
        "github",
        str(ident or ""),
        str(data.get("login") or ""),
        str(data.get("type") or data.get("__typename") or "") == "Bot",
    )


def _graphql_patch(node: Mapping[str, object], fetched_at: datetime) -> ItemPatch:
    raw = node.get("repository")
    info = raw if isinstance(raw, dict) else {}
    owner, _, name = str(info.get("nameWithOwner") or "").partition("/")
    kind = ItemKind.PULL_REQUEST if "isDraft" in node else ItemKind.ISSUE
    private = info.get("isPrivate")
    flag = private if isinstance(private, bool) else None
    return _patch(RepoRef("github", owner, name), kind, node, fetched_at, flag)


def _patch(
    repo: RepoRef,
    kind: ItemKind,
    row: Mapping[str, object],
    fetched_at: datetime,
    private: bool | None = None,
) -> ItemPatch:
    number = row["number"]
    if not isinstance(number, int):
        raise CursorExpiredError("cursor expired")
    summary = _summary(row, private)
    return ItemPatch(ItemRef(repo, kind, number), Fetched(summary, fetched_at, summary.head_sha))


def _summary(node: Mapping[str, object], private: bool | None) -> Summary:
    author_data = node.get("author") or node.get("user")
    author = (
        _account(author_data)
        if isinstance(author_data, dict) and author_data.get("login")
        else None
    )
    closed = (
        str(node.get("state") or "").lower() == "closed"
        or node.get("closed_at")
        or node.get("closedAt")
    )
    merged = node.get("merged") or node.get("merged_at") or node.get("mergedAt")
    merged = merged or str(node.get("state") or "").upper() == "MERGED"
    state = ItemState.MERGED if merged else ItemState.CLOSED if closed else ItemState.OPEN
    closed_at = node.get("closed_at") or node.get("closedAt")
    head = node.get("head")
    return Summary(
        title=str(node.get("title") or ""),
        body=str(node.get("body") or ""),
        url=str(node.get("html_url") or node.get("url") or "https://example.com"),
        author=author,
        state=state,
        created_at=_time(node.get("created_at") or node.get("createdAt")),
        updated_at=_time(node.get("updated_at") or node.get("updatedAt")),
        closed_at=None if closed_at in {None, ""} else _time(closed_at),
        is_draft=bool(node.get("draft") or node.get("isDraft")),
        head_sha=CommitSha(str(head["sha"]))
        if isinstance(head, dict) and isinstance(head.get("sha"), str)
        else None,
        is_private=UNKNOWN if private is None else private,
    )


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


@dataclass(frozen=True)
class GhResult:
    status: int
    headers: Mapping[str, str]
    body: str


class GhApi:
    def __init__(
        self,
        call: Callable[[list[str], str | None], GhResult] | None = None,
        clock: Clock | None = None,
    ) -> None:
        self._call = call or _run_gh
        self._clock = clock or UtcClock()

    def request(self, method: str, path: str, *, body: str | None = None) -> GhResult:
        args = ["api", "--include", "-X", method, path]
        if body is not None:
            args.extend(["--input", "-"])
        try:
            result = self._call(args, body)
        except TimeoutError as err:
            raise RequestTooLargeError("github request timed out") from err
        _raise_for_status(result, self._clock.now())
        return result

    def graphql(self, query: str, variables: Mapping[str, object]) -> dict[str, object]:
        raw = self.request(
            "POST", "graphql", body=json.dumps({"query": query, "variables": dict(variables)})
        )
        data = json.loads(raw.body)
        if isinstance(data, dict) and data.get("errors"):
            raise _graphql_error(data["errors"], self._clock.now())
        payload = data.get("data") if isinstance(data, dict) else None
        if not isinstance(payload, dict):
            raise ForgeUnavailableError("graphql data missing")
        return payload


def _run_gh(args: list[str], stdin: str | None) -> GhResult:
    gh = shutil.which("gh")
    if gh is None:
        raise AuthExpiredError("gh is not installed")
    try:
        done = subprocess.run(  # noqa: S603  # 参数列表固定，不经 shell
            [gh, *args], input=stdin, capture_output=True, text=True, timeout=30, check=False
        )
    except subprocess.TimeoutExpired as err:
        raise TimeoutError("gh api timed out") from err
    return _parse_include(done.stdout, done.stderr, done.returncode)


def _parse_include(stdout: str, stderr: str, code: int) -> GhResult:
    header_text, sep, body = stdout.partition("\r\n\r\n")
    if not sep:
        header_text, _, body = stdout.partition("\n\n")
    headers: dict[str, str] = {}
    status = 0
    for line in header_text.splitlines():
        if line.upper().startswith("HTTP/"):
            parts = line.split()
            status = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
            continue
        name, found, value = line.partition(":")
        if found:
            headers[name.strip().lower()] = value.strip()
    if status == 0:
        return GhResult(500 if code else 200, headers, stdout or stderr)
    return GhResult(status, headers, body)


def _raise_for_status(result: GhResult, now: datetime) -> None:
    if result.status < 400 or result.status in {404, 410}:
        return
    text = result.body.lower()
    if result.status == 401 or "bad credentials" in text:
        raise AuthExpiredError("github authentication failed")
    if result.status == 429 or (
        result.status == 403
        and (
            "rate limit" in text
            or result.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in result.headers
        )
    ):
        raise RateLimitedError(_retry_at(result.headers, now))
    if result.status == 422 and "cursor" in text:
        raise CursorExpiredError("cursor expired")
    if "timeout" in text or "too large" in text:
        raise RequestTooLargeError(f"github request too large: {result.status}")
    raise ForgeUnavailableError(f"github request failed: {result.status}")


def _retry_at(headers: Mapping[str, str], now: datetime) -> datetime:
    reset = headers.get("x-ratelimit-reset") or headers.get("retry-after")
    if reset and reset.isdigit():
        value = int(reset)
        return (
            datetime.fromtimestamp(value, UTC) if value > 10_000 else now + timedelta(seconds=value)
        )
    return now + timedelta(minutes=1)


def _graphql_error(errors: object, now: datetime) -> Exception:
    text = json.dumps(errors).lower()
    if "rate limit" in text:
        return RateLimitedError(now + timedelta(minutes=1))
    if "cursor" in text:
        return CursorExpiredError("cursor expired")
    if "timeout" in text or "max_node_limit" in text:
        return RequestTooLargeError("graphql request too large")
    return ForgeUnavailableError("graphql request failed")
