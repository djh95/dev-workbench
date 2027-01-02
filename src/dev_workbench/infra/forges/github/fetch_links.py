"""取完交叉引用时间线并映射为 Links。字段对照 cli/cli api/query_builder.go（MIT）。"""

from __future__ import annotations

from collections.abc import Mapping

from dev_workbench.domain.shared.enums import ItemKind, LinkKind
from dev_workbench.domain.shared.errors import ForgeUnavailableError
from dev_workbench.domain.shared.parts import Link, Links
from dev_workbench.domain.shared.values import ItemRef, RepoRef

_PAGE = 100
_SOURCE = (
    "... on Issue{__typename number repository{nameWithOwner}} "
    "... on PullRequest{__typename number repository{nameWithOwner}}"
)
TIMELINE = (
    f"timelineItems(first:{_PAGE},itemTypes:[CROSS_REFERENCED_EVENT,CONNECTED_EVENT,"
    "MARKED_AS_DUPLICATE_EVENT]){pageInfo{hasNextPage endCursor} nodes{__typename "
    "... on CrossReferencedEvent{willCloseTarget source{" + _SOURCE + "}} "
    "... on ConnectedEvent{subject{" + _SOURCE + "}} "
    "... on MarkedAsDuplicateEvent{canonical{" + _SOURCE + "}}}}"
)


def drain_links(api: object, ref: ItemRef, node: dict[str, object]) -> int:
    from dev_workbench.infra.forges.github.gateway import GhApi

    if not isinstance(api, GhApi):
        raise TypeError("api must be GhApi")
    block = node.get("timelineItems")
    if not isinstance(block, dict):
        return 0
    cost = 0
    field = "pullRequest" if ref.kind == ItemKind.PULL_REQUEST else "issue"
    while True:
        cursor = _next(block)
        if cursor is None:
            return cost
        data = api.graphql(
            "query($owner:String!,$name:String!,$n:Int!,$after:String){"
            "repository(owner:$owner,name:$name){"
            f"{field}(number:$n){{timelineItems(first:{_PAGE},after:$after,"
            "itemTypes:[CROSS_REFERENCED_EVENT,CONNECTED_EVENT,MARKED_AS_DUPLICATE_EVENT]){"
            "pageInfo{hasNextPage endCursor} nodes{__typename "
            "... on CrossReferencedEvent{willCloseTarget source{" + _SOURCE + "}} "
            "... on ConnectedEvent{subject{" + _SOURCE + "}} "
            "... on MarkedAsDuplicateEvent{canonical{" + _SOURCE + "}}}}}}}"
            " rateLimit{cost}}",
            {"owner": ref.repo.owner, "name": ref.repo.name, "n": ref.number, "after": cursor},
        )
        cost += _cost(data)
        _extend(block, _item(data, field).get("timelineItems"))


def links_of(ref: ItemRef, node: Mapping[str, object]) -> Links:
    block = node.get("timelineItems")
    rows = block.get("nodes") if isinstance(block, dict) else None
    found: list[Link] = []
    seen: set[tuple[LinkKind, ItemRef, ItemRef]] = set()
    for row in rows if isinstance(rows, list) else []:
        link = _link(ref, row)
        if link is None:
            continue
        key = (link.kind, link.source, link.target)
        if key in seen:
            continue
        seen.add(key)
        found.append(link)
    return Links(tuple(found))


def _link(ref: ItemRef, row: object) -> Link | None:
    if not isinstance(row, dict):
        return None
    kind_name = str(row.get("__typename") or "")
    if kind_name == "CrossReferencedEvent":
        other = _ref(row.get("source"))
        if other is None:
            return None
        kind = LinkKind.FIXES if row.get("willCloseTarget") else LinkKind.REFERENCES
        return Link(kind, other, ref)
    if kind_name == "ConnectedEvent":
        other = _ref(row.get("subject"))
        if other is None:
            return None
        source, target = (ref, other) if ref.kind == ItemKind.PULL_REQUEST else (other, ref)
        return Link(LinkKind.FIXES, source, target)
    if kind_name == "MarkedAsDuplicateEvent":
        other = _ref(row.get("canonical"))
        return None if other is None else Link(LinkKind.DUPLICATES, ref, other)
    return None


def _ref(value: object) -> ItemRef | None:
    if not isinstance(value, dict):
        return None
    number = value.get("number")
    raw = value.get("repository")
    info = raw if isinstance(raw, dict) else {}
    owner, _, name = str(info.get("nameWithOwner") or "").partition("/")
    if not isinstance(number, int) or not owner or not name:
        return None
    typename = str(value.get("__typename") or "")
    if typename == "PullRequest":
        kind = ItemKind.PULL_REQUEST
    elif typename == "Issue":
        kind = ItemKind.ISSUE
    else:
        return None
    return ItemRef(RepoRef("github", owner, name), kind, number)


def _next(block: Mapping[str, object]) -> str | None:
    page = block.get("pageInfo")
    if not isinstance(page, dict) or not page.get("hasNextPage"):
        return None
    cursor = page.get("endCursor")
    if not isinstance(cursor, str) or not cursor:
        raise ForgeUnavailableError("cursor missing")
    return cursor


def _extend(block: dict[str, object], page: object) -> None:
    if not isinstance(page, dict):
        raise ForgeUnavailableError("cursor missing")
    current = block.get("nodes")
    extra = page.get("nodes")
    nodes = list(current) if isinstance(current, list) else []
    nodes.extend(extra if isinstance(extra, list) else [])
    block["nodes"] = nodes
    block["pageInfo"] = page.get("pageInfo")


def _item(data: Mapping[str, object], field: str) -> dict[str, object]:
    repo = data.get("repository")
    node = repo.get(field) if isinstance(repo, dict) else None
    return node if isinstance(node, dict) else {}


def _cost(data: Mapping[str, object]) -> int:
    rate = data.get("rateLimit")
    return int(rate["cost"]) if isinstance(rate, dict) and isinstance(rate.get("cost"), int) else 1
