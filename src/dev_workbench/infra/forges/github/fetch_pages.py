"""取完 GitHub 检查与评审连接。取不完时抛错，避免把第一页当成完整块。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from dev_workbench.domain.ports import Clock
from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.errors import ForgeUnavailableError
from dev_workbench.domain.shared.parts import Fetched, ItemPatch
from dev_workbench.domain.shared.values import ItemRef

_ACTOR = "login databaseId __typename"
_FILE_PAGE = 100
FILE_LIMIT = 3000  # GitHub 单个 PR 文件列表上限


def drain_files(api: object, ref: ItemRef, node: dict[str, object]) -> int:
    from dev_workbench.infra.forges.github.gateway import GhApi

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    block = node.get("files")
    if not isinstance(block, dict):
        return 0
    cost = 0
    while True:
        rows = block.get("nodes")
        count = len(rows) if isinstance(rows, list) else 0
        if count >= FILE_LIMIT:
            return cost
        cursor = _next(block)
        if cursor is None:
            return cost
        data = api.graphql(
            "query($owner:String!,$name:String!,$n:Int!,$after:String){"
            "repository(owner:$owner,name:$name){pullRequest(number:$n){"
            f"files(first:{_FILE_PAGE},after:$after)"
            "{pageInfo{hasNextPage endCursor} nodes{path additions deletions}}}}}"
            " rateLimit{cost}}",
            {"owner": ref.repo.owner, "name": ref.repo.name, "n": ref.number, "after": cursor},
        )
        cost += _cost(data)
        _extend(block, _pr(data).get("files"))


def attach_list_files(
    api: object, clock: Clock, patches: Sequence[ItemPatch]
) -> tuple[tuple[ItemPatch, ...], int]:
    """给仓库列表里的 PR 同批附上文件列表。"""
    from dev_workbench.infra.forges.github.fetch import _files
    from dev_workbench.infra.forges.github.gateway import GhApi

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    refs = tuple(patch.ref for patch in patches if patch.ref.kind == ItemKind.PULL_REQUEST)
    if not refs:
        return tuple(patches), 0
    aliases = " ".join(
        f"p{ref.number}:pullRequest(number:{ref.number})"
        "{changedFiles files(first:100){pageInfo{hasNextPage endCursor} "
        "nodes{path additions deletions}}}"
        for ref in refs
    )
    data = api.graphql(
        "query($owner:String!,$name:String!){repository(owner:$owner,name:$name){"
        f"{aliases}}} rateLimit{{cost}}}}",
        {"owner": refs[0].repo.owner, "name": refs[0].repo.name},
    )
    repo = data.get("repository")
    nodes = repo if isinstance(repo, dict) else {}
    cost = _cost(data)
    now = clock.now()
    filled: dict[ItemRef, ItemPatch] = {}
    for patch in patches:
        if patch.ref.kind != ItemKind.PULL_REQUEST:
            continue
        raw = nodes.get(f"p{patch.ref.number}")
        if not isinstance(raw, dict):
            continue
        node = dict(raw)
        cost += drain_files(api, patch.ref, node)
        head = patch.summary.data.head_sha if patch.summary else None
        filled[patch.ref] = ItemPatch(patch.ref, patch.summary, Fetched(_files(node), now, head))
    return tuple(filled.get(patch.ref, patch) for patch in patches), cost


def drain_checks(api: object, ref: ItemRef, node: dict[str, object]) -> int:
    from dev_workbench.infra.forges.github.gateway import GhApi

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    rollup = _rollup(node)
    contexts = rollup.get("contexts") if isinstance(rollup, dict) else None
    if not isinstance(contexts, dict):
        return 0
    cost = 0
    while True:
        cursor = _next(contexts)
        if cursor is None:
            return cost
        data = api.graphql(
            "query($owner:String!,$name:String!,$n:Int!,$after:String){"
            "repository(owner:$owner,name:$name){pullRequest(number:$n){"
            "commits(last:1){nodes{commit{statusCheckRollup{contexts(first:100,after:$after){"
            "pageInfo{hasNextPage endCursor} nodes{__typename "
            "... on CheckRun{name conclusion detailsUrl} "
            "... on StatusContext{context state targetUrl}}}}}}}}}"
            " rateLimit{cost}}",
            {"owner": ref.repo.owner, "name": ref.repo.name, "n": ref.number, "after": cursor},
        )
        cost += _cost(data)
        nxt = _rollup(_pr(data))
        page = nxt.get("contexts") if isinstance(nxt, dict) else None
        _extend(contexts, page)


def drain_reviews(api: object, ref: ItemRef, node: dict[str, object]) -> int:
    cost = _drain_conn(
        api,
        ref,
        node,
        "reviews",
        100,
        "id state body url submittedAt commit{oid} author{" + _ACTOR + "}",
    )
    cost += _drain_conn(
        api,
        ref,
        node,
        "reviewRequests",
        100,
        "requestedReviewer{__typename ... on User{"
        + _ACTOR
        + "} ... on Bot{"
        + _ACTOR
        + "} ... on Team{slug}}",
    )
    cost += _drain_conn(
        api,
        ref,
        node,
        "reviewThreads",
        50,
        "id isResolved path comments(first:20){pageInfo{hasNextPage endCursor} nodes{author{"
        + _ACTOR
        + "} createdAt body url}}",
    )
    for thread in _nodes(node.get("reviewThreads")):
        if isinstance(thread, dict):
            cost += _drain_thread(api, thread)
    return cost


def _drain_conn(
    api: object, ref: ItemRef, node: dict[str, object], field: str, size: int, selection: str
) -> int:
    from dev_workbench.infra.forges.github.gateway import GhApi

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    block = node.get(field)
    if not isinstance(block, dict):
        return 0
    cost = 0
    while True:
        cursor = _next(block)
        if cursor is None:
            return cost
        data = api.graphql(
            "query($owner:String!,$name:String!,$n:Int!,$after:String){"
            "repository(owner:$owner,name:$name){pullRequest(number:$n){"
            f"{field}(first:{size},after:$after)"
            f"{{pageInfo{{hasNextPage endCursor}} nodes{{{selection}}}}}"
            "}} rateLimit{cost}}",
            {"owner": ref.repo.owner, "name": ref.repo.name, "n": ref.number, "after": cursor},
        )
        cost += _cost(data)
        _extend(block, _pr(data).get(field))


def _drain_thread(api: object, thread: dict[str, object]) -> int:
    from dev_workbench.infra.forges.github.gateway import GhApi

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    comments = thread.get("comments")
    ident = thread.get("id")
    if not isinstance(comments, dict) or not isinstance(ident, str):
        return 0
    cost = 0
    while True:
        cursor = _next(comments)
        if cursor is None:
            return cost
        data = api.graphql(
            "query($id:ID!,$after:String){node(id:$id){... on PullRequestReviewThread{"
            "comments(first:20,after:$after){pageInfo{hasNextPage endCursor} "
            f"nodes{{author{{{_ACTOR}}} createdAt body url}}}}}} rateLimit{{cost}}}}",
            {"id": ident, "after": cursor},
        )
        cost += _cost(data)
        payload = data.get("node")
        _extend(comments, payload.get("comments") if isinstance(payload, dict) else None)


def _next(block: Mapping[str, object]) -> str | None:
    page = block.get("pageInfo")
    if not isinstance(page, dict) or not page.get("hasNextPage"):
        return None
    cursor = page.get("endCursor")
    if not isinstance(cursor, str) or not cursor:
        raise ForgeUnavailableError("github page cursor missing")
    return cursor


def _extend(target: dict[str, object], page: object) -> None:
    if not isinstance(page, dict):
        raise ForgeUnavailableError("github page missing")
    rows = target.get("nodes")
    extra = page.get("nodes")
    merged = list(rows) if isinstance(rows, list) else []
    if isinstance(extra, list):
        merged.extend(extra)
    target["nodes"] = merged
    target["pageInfo"] = page.get("pageInfo")


def _pr(data: Mapping[str, object]) -> dict[str, object]:
    repo = data.get("repository")
    node = repo.get("pullRequest") if isinstance(repo, dict) else None
    if not isinstance(node, dict):
        raise ForgeUnavailableError("github pull request missing")
    return node


def _cost(data: Mapping[str, object]) -> int:
    rate = data.get("rateLimit")
    return int(rate["cost"]) if isinstance(rate, dict) and isinstance(rate.get("cost"), int) else 1


def _rollup(node: Mapping[str, object]) -> Mapping[str, object] | None:
    commits = node.get("commits")
    nodes = commits.get("nodes") if isinstance(commits, dict) else None
    first = nodes[0] if isinstance(nodes, list) and nodes else None
    commit = first.get("commit") if isinstance(first, dict) else None
    rollup = commit.get("statusCheckRollup") if isinstance(commit, dict) else None
    return rollup if isinstance(rollup, dict) else None


def _nodes(block: object) -> list[Mapping[str, object]]:
    rows = block.get("nodes") if isinstance(block, dict) else None
    return [row for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)]
