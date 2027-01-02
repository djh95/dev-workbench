"""按块取回 GitHub PR/Issue 详情。字段对照 cli/cli api/query_builder.go（MIT）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from dev_workbench.domain.ports import Clock, FetchResult
from dev_workbench.domain.shared.enums import (
    UNKNOWN,
    ActivityKind,
    CheckState,
    ItemKind,
    Mergeable,
    Part,
    ReviewKind,
    Unknown,
)
from dev_workbench.domain.shared.parts import (
    Activities,
    Activity,
    ChangedFile,
    Checks,
    FailedCheck,
    Fetched,
    Files,
    ItemPatch,
    Review,
    Reviews,
    Thread,
    ThreadComment,
)
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef
from dev_workbench.infra.forges.github.fetch_links import TIMELINE, drain_links, links_of
from dev_workbench.infra.forges.github.fetch_pages import (
    FILE_LIMIT,
    drain_checks,
    drain_files,
    drain_reviews,
)

_DETAIL = frozenset({Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES, Part.LINKS})
_FILE_PAGE = 100
_ACTOR = "login databaseId __typename"
_SUMMARY = (
    "number title body url isDraft merged state createdAt updatedAt closedAt "
    f"author{{{_ACTOR}}} headRefOid repository{{nameWithOwner isPrivate}}"
)
_ISSUE = (
    "number title body url state createdAt updatedAt closedAt "
    f"author{{{_ACTOR}}} repository{{nameWithOwner isPrivate}}"
)


def fetch_items(
    api: object, clock: Clock, refs: Sequence[ItemRef], parts: frozenset[Part]
) -> FetchResult:
    from dev_workbench.infra.forges.github.gateway import GhApi, _object, _patch

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    wanted = parts | {Part.SUMMARY}
    patches: list[ItemPatch] = []
    gone: list[ItemRef] = []
    inaccessible: list[ItemRef] = []
    cost = 0
    now = clock.now()
    for ref in refs:
        collection = "pulls" if ref.kind == ItemKind.PULL_REQUEST else "issues"
        result = api.request(
            "GET", f"repos/{ref.repo.owner}/{ref.repo.name}/{collection}/{ref.number}"
        )
        cost += 1
        if result.status == 410:
            gone.append(ref)
            continue
        if result.status == 404:
            inaccessible.append(ref)
            continue
        patch = _patch(ref.repo, ref.kind, _object(result.body), now)
        if wanted & _DETAIL:
            patch, extra = _attach(api, ref, patch, wanted, now)
            cost += extra
        patches.append(_keep(patch, wanted))
    return FetchResult(tuple(patches), tuple(gone), tuple(inaccessible), cost)


def _attach(
    api: object, ref: ItemRef, patch: ItemPatch, parts: frozenset[Part], now: datetime
) -> tuple[ItemPatch, int]:
    from dev_workbench.infra.forges.github.gateway import GhApi

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    field = "pullRequest" if ref.kind == ItemKind.PULL_REQUEST else "issue"
    data = api.graphql(
        _query(ref.kind, parts),
        {"owner": ref.repo.owner, "name": ref.repo.name, "n": ref.number},
    )
    repo = data.get("repository")
    node = repo.get(field) if isinstance(repo, dict) else None
    rate = data.get("rateLimit")
    cost = int(rate["cost"]) if isinstance(rate, dict) and isinstance(rate.get("cost"), int) else 1
    if not isinstance(node, dict):
        return patch, cost
    filled = dict(node)
    if Part.FILES in parts and ref.kind == ItemKind.PULL_REQUEST:
        cost += drain_files(api, ref, filled)
    if Part.CHECKS in parts and ref.kind == ItemKind.PULL_REQUEST:
        cost += drain_checks(api, ref, filled)
    if Part.REVIEWS in parts and ref.kind == ItemKind.PULL_REQUEST:
        cost += drain_reviews(api, ref, filled)
    if Part.LINKS in parts:
        cost += drain_links(api, ref, filled)
    return _fill(patch, filled, parts, now), cost


def _query(kind: ItemKind, parts: frozenset[Part]) -> str:
    fields = [_SUMMARY if kind == ItemKind.PULL_REQUEST else _ISSUE]
    if kind == ItemKind.PULL_REQUEST:
        if Part.FILES in parts:
            fields.append(
                f"changedFiles files(first:{_FILE_PAGE})"
                "{pageInfo{hasNextPage endCursor} nodes{path additions deletions}}"
            )
        if Part.CHECKS in parts:
            fields.append(
                "mergeable mergeStateStatus commits(last:1){nodes{commit{statusCheckRollup{"
                "state contexts(first:100){pageInfo{hasNextPage endCursor} nodes{__typename "
                "... on CheckRun{name conclusion detailsUrl} "
                "... on StatusContext{context state targetUrl}}}}}}}"
            )
        if Part.REVIEWS in parts:
            fields.append(
                "reviews(first:100){pageInfo{hasNextPage endCursor} nodes{id state body url "
                f"submittedAt commit{{oid}} author{{{_ACTOR}}}}}}}"
                " reviewRequests(first:100){pageInfo{hasNextPage endCursor} "
                "nodes{requestedReviewer{__typename "
                "... on User{" + _ACTOR + "} ... on Bot{" + _ACTOR + "} ... on Team{slug}}}}"
                " reviewThreads(first:50){pageInfo{hasNextPage endCursor} nodes{id isResolved path "
                "comments(first:20){pageInfo{hasNextPage endCursor} "
                f"nodes{{author{{{_ACTOR}}} createdAt body url}}}}}}}}"
            )
    if Part.ACTIVITIES in parts:
        fields.append(
            f"comments(first:100){{pageInfo{{hasNextPage}} nodes{{id body url createdAt "
            f"author{{{_ACTOR}}}}}}}"
        )
    if Part.LINKS in parts:
        fields.append(TIMELINE)
    target = "pullRequest" if kind == ItemKind.PULL_REQUEST else "issue"
    return (
        "query($owner:String!,$name:String!,$n:Int!){repository(owner:$owner,name:$name){"
        f"{target}(number:$n){{{' '.join(fields)}}}}} rateLimit{{cost}}}}"
    )


def _fill(
    patch: ItemPatch, node: Mapping[str, object], parts: frozenset[Part], now: datetime
) -> ItemPatch:
    head = _sha(node.get("headRefOid")) or (patch.summary.data.head_sha if patch.summary else None)
    files = (
        _files(node) if Part.FILES in parts and patch.ref.kind == ItemKind.PULL_REQUEST else None
    )
    checks = (
        _checks(node) if Part.CHECKS in parts and patch.ref.kind == ItemKind.PULL_REQUEST else None
    )
    reviews = (
        _reviews(node)
        if Part.REVIEWS in parts and patch.ref.kind == ItemKind.PULL_REQUEST
        else None
    )
    activities = _activities(node) if Part.ACTIVITIES in parts else None
    links = links_of(patch.ref, node) if Part.LINKS in parts else None
    return ItemPatch(
        patch.ref,
        patch.summary,
        None if files is None else Fetched(files, now, head),
        None if checks is None else Fetched(checks, now, head),
        None if reviews is None else Fetched(reviews, now, head),
        None if activities is None else Fetched(activities, now, head),
        None if links is None else Fetched(links, now, head),
    )


def _keep(patch: ItemPatch, parts: frozenset[Part]) -> ItemPatch:
    return ItemPatch(
        patch.ref,
        patch.summary if Part.SUMMARY in parts else patch.summary,
        patch.files if Part.FILES in parts else None,
        patch.checks if Part.CHECKS in parts else None,
        patch.reviews if Part.REVIEWS in parts else None,
        patch.activities if Part.ACTIVITIES in parts else None,
        patch.links if Part.LINKS in parts else None,
    )


def _files(node: Mapping[str, object]) -> Files:
    block = node.get("files")
    rows = block.get("nodes") if isinstance(block, dict) else None
    items = tuple(
        ChangedFile(
            str(row.get("path") or ""),
            int(row.get("additions") or 0),
            int(row.get("deletions") or 0),
        )
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, dict)
    )
    total = node.get("changedFiles")
    page = block.get("pageInfo") if isinstance(block, dict) else None
    more = isinstance(page, dict) and bool(page.get("hasNextPage"))
    if isinstance(total, int) and total > len(items):
        more = True
    if len(items) >= FILE_LIMIT and (more or (isinstance(total, int) and total > FILE_LIMIT)):
        more = True
    return Files(items, complete=not more, total_count=total if isinstance(total, int) else None)


def _checks(node: Mapping[str, object]) -> Checks:
    rollup = _rollup(node)
    state = _check_state(rollup.get("state") if rollup else None)
    failed = tuple(
        FailedCheck(name, url) for name, url, failed_flag in _contexts(rollup) if failed_flag
    )
    return Checks(state, _mergeable(node), failed)


def _rollup(node: Mapping[str, object]) -> Mapping[str, object] | None:
    commits = node.get("commits")
    nodes = commits.get("nodes") if isinstance(commits, dict) else None
    first = nodes[0] if isinstance(nodes, list) and nodes else None
    commit = first.get("commit") if isinstance(first, dict) else None
    rollup = commit.get("statusCheckRollup") if isinstance(commit, dict) else None
    return rollup if isinstance(rollup, dict) else None


def _contexts(rollup: Mapping[str, object] | None) -> list[tuple[str, str | None, bool]]:
    if rollup is None:
        return []
    contexts = rollup.get("contexts")
    rows = contexts.get("nodes") if isinstance(contexts, dict) else None
    found: list[tuple[str, str | None, bool]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        if row.get("__typename") == "StatusContext":
            name = str(row.get("context") or "")
            url = row.get("targetUrl")
            failed = str(row.get("state") or "").upper() in {"FAILURE", "ERROR"}
        else:
            name = str(row.get("name") or "")
            url = row.get("detailsUrl")
            failed = str(row.get("conclusion") or "").upper() in {
                "FAILURE",
                "TIMED_OUT",
                "CANCELLED",
            }
        found.append((name, url if isinstance(url, str) else None, failed))
    return found


def _check_state(value: object) -> CheckState:
    text = str(value or "").upper()
    if text in {"SUCCESS"}:
        return CheckState.PASSED
    if text in {"FAILURE", "ERROR"}:
        return CheckState.FAILED
    if text in {"PENDING", "EXPECTED"}:
        return CheckState.PENDING
    return CheckState.NONE


def _mergeable(node: Mapping[str, object]) -> Mergeable | Unknown:
    status = str(node.get("mergeStateStatus") or "").upper()
    flag = str(node.get("mergeable") or "").upper()
    if flag == "CONFLICTING" or status == "DIRTY":
        return Mergeable.CONFLICT
    if status == "BEHIND":
        return Mergeable.BEHIND
    if status == "BLOCKED":
        return Mergeable.BLOCKED
    if flag == "MERGEABLE" or status == "CLEAN":
        return Mergeable.CLEAN
    return UNKNOWN


def _reviews(node: Mapping[str, object]) -> Reviews:
    reviews = tuple(
        Review(
            str(row.get("id") or ""),
            _account(row.get("author")),
            _review_kind(row.get("state")),
            _sha(_commit_oid(row)),
            _time(row.get("submittedAt")),
            str(row.get("body") or ""),
            str(row["url"]) if isinstance(row.get("url"), str) else None,
        )
        for row in _nodes(node.get("reviews"))
        if row.get("submittedAt")
    )
    requested = tuple(
        account
        for account in (
            _requested(row.get("requestedReviewer")) for row in _nodes(node.get("reviewRequests"))
        )
        if account is not None
    )
    threads = tuple(_thread(row) for row in _nodes(node.get("reviewThreads")))
    return Reviews(reviews, threads, requested)


def _thread(row: Mapping[str, object]) -> Thread:
    comments = tuple(
        ThreadComment(
            _account(item.get("author")),
            _time(item.get("createdAt")),
            str(item.get("body") or ""),
            str(item["url"]) if isinstance(item.get("url"), str) else None,
        )
        for item in _nodes(row.get("comments"))
        if item.get("createdAt")
    )
    path = row.get("path")
    return Thread(
        str(row.get("id") or ""),
        path if isinstance(path, str) else None,
        bool(row.get("isResolved")),
        comments,
        comments[0].url or "" if comments else "",
    )


def _activities(node: Mapping[str, object]) -> Activities:
    block = node.get("comments")
    items = tuple(
        Activity(
            str(row.get("id") or ""),
            ActivityKind.COMMENT,
            _account(row.get("author")),
            _time(row.get("createdAt")),
            str(row.get("body") or ""),
            str(row["url"]) if isinstance(row.get("url"), str) else None,
        )
        for row in _nodes(block)
        if row.get("createdAt")
    )
    page = block.get("pageInfo") if isinstance(block, dict) else None
    complete = not (isinstance(page, dict) and page.get("hasNextPage"))
    return Activities(items, complete)


def _nodes(block: object) -> list[Mapping[str, object]]:
    rows = block.get("nodes") if isinstance(block, dict) else None
    return [row for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)]


def _account(data: object) -> Account | None:
    from dev_workbench.infra.forges.github.gateway import _account as parse

    if not isinstance(data, dict) or not data.get("login"):
        return None
    return parse(data)


def _requested(data: object) -> Account | None:
    if not isinstance(data, dict):
        return None
    if data.get("__typename") == "Team" and data.get("slug"):
        return Account("github", str(data["slug"]), str(data["slug"]))
    return _account(data)


def _review_kind(value: object) -> ReviewKind:
    text = str(value or "").upper()
    mapping = {
        "APPROVED": ReviewKind.APPROVED,
        "CHANGES_REQUESTED": ReviewKind.CHANGES_REQUESTED,
        "DISMISSED": ReviewKind.DISMISSED,
    }
    return mapping.get(text, ReviewKind.COMMENTED)


def _commit_oid(row: Mapping[str, object]) -> object:
    commit = row.get("commit")
    return commit.get("oid") if isinstance(commit, dict) else None


def _sha(value: object) -> CommitSha | None:
    return CommitSha(str(value)) if isinstance(value, str) and value else None


def _time(value: object) -> datetime:
    from dev_workbench.infra.forges.github.gateway import _time as parse

    return parse(value)
