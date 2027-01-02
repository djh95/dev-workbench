"""按条目计算关联列表。同一目标只保留最靠前的一类。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from dev_workbench.domain.ports import WorkItemRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.shared.enums import ItemKind, LinkKind
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import ItemRef, Reason, RepoRef
from dev_workbench.domain.work_item import WorkItem

_SHARED_FILE_LIMIT = 5
_URL_RE = re.compile(
    r"https://[^/\s]+/([A-Za-z0-9._][A-Za-z0-9._-]*)/"
    r"([A-Za-z0-9._][A-Za-z0-9._-]*)/(issues|pull)/([1-9][0-9]*)"
)
_REPO_HASH_RE = re.compile(
    r"(?<![A-Za-z0-9._-])([A-Za-z0-9._][A-Za-z0-9._-]*)/"
    r"([A-Za-z0-9._][A-Za-z0-9._-]*)#([1-9][0-9]*)\b"
)
_HASH_RE = re.compile(r"(?<![A-Za-z0-9_/])#([1-9][0-9]*)\b")
_LINK_REASONS = {
    LinkKind.FIXES: "related.explicit.fixes",
    LinkKind.REFERENCES: "related.explicit.references",
    LinkKind.DUPLICATES: "related.explicit.duplicates",
}


class RelationKind(StrEnum):
    EXPLICIT = "explicit"
    MENTION = "mention"
    SHARED_FILES = "shared_files"


@dataclass(frozen=True)
class Relation:
    """一条关联。本地没有对端缓存时 title 为 None。"""

    kind: RelationKind
    ref: ItemRef
    title: str | None
    reason: Reason


_KIND_RANK = {
    RelationKind.EXPLICIT: 0,
    RelationKind.MENTION: 1,
    RelationKind.SHARED_FILES: 2,
}


@dataclass(frozen=True)
class _MentionHit:
    repo: RepoRef
    number: int
    kind: ItemKind | None


def related_of(item: WorkItem, items: WorkItemRepository) -> tuple[Relation, ...]:
    """计算三类关联并按目标去重。共享文件走仓储索引，最多 5 条。"""
    found: list[Relation] = []
    found.extend(_explicit(item, items))
    found.extend(_mentions(item, items))
    found.extend(_shared_files(item, items))
    return _dedupe(found)


def _explicit(item: WorkItem, items: WorkItemRepository) -> tuple[Relation, ...]:
    found: list[Relation] = []
    for edge in items.links_of(item.ref):
        other = edge.target if edge.source == item.ref else edge.source
        if other == item.ref:
            continue
        found.append(
            _relation(
                RelationKind.EXPLICIT,
                other,
                items,
                Reason(code=_LINK_REASONS[edge.kind], params={"link": edge.kind.value}),
            )
        )
    return tuple(found)


def _mentions(item: WorkItem, items: WorkItemRepository) -> tuple[Relation, ...]:
    found: list[Relation] = []
    seen: set[ItemRef] = set()
    for hit in _mention_hits(item):
        for ref in _resolve_mention(hit, items):
            if ref in seen or _is_self(item.ref, ref, hit.kind):
                continue
            seen.add(ref)
            found.append(
                _relation(
                    RelationKind.MENTION,
                    ref,
                    items,
                    Reason(code="related.mention", params={"number": ref.number}),
                )
            )
    return tuple(found)


def _shared_files(item: WorkItem, items: WorkItemRepository) -> tuple[Relation, ...]:
    if not isinstance(item, PullRequest) or item.files is None:
        return ()
    paths = frozenset(changed.path for changed in item.files.files)
    if not paths:
        return ()
    found: list[Relation] = []
    for other in items.find_open_by_files(
        item.ref.repo, paths, exclude=item.ref, limit=_SHARED_FILE_LIMIT
    ):
        found.append(
            _relation(
                RelationKind.SHARED_FILES,
                other.ref,
                items,
                Reason(code="related.shared_files"),
            )
        )
    return tuple(found)


def _mention_hits(item: WorkItem) -> tuple[_MentionHit, ...]:
    hits: list[_MentionHit] = []
    for text in _texts(item):
        hits.extend(_parse_mentions(text, item.ref.repo))
    return tuple(hits)


def _texts(item: WorkItem) -> tuple[str, ...]:
    texts = [item.summary.title, item.summary.body]
    if item.activities is not None:
        texts.extend(activity.body for activity in item.activities.items)
    if isinstance(item, PullRequest) and item.reviews is not None:
        texts.extend(review.body for review in item.reviews.reviews)
        texts.extend(comment.body for thread in item.reviews.threads for comment in thread.comments)
    return tuple(texts)


def _parse_mentions(text: str, current: RepoRef) -> tuple[_MentionHit, ...]:
    hits: list[_MentionHit] = []
    remaining = text
    for match in _URL_RE.finditer(text):
        repo = _repo(current.forge, match.group(1), match.group(2))
        if repo is None:
            continue
        hits.append(
            _MentionHit(
                repo=repo,
                number=int(match.group(4)),
                kind=ItemKind.PULL_REQUEST if match.group(3) == "pull" else None,
            )
        )
    remaining = _URL_RE.sub(" ", remaining)
    for match in _REPO_HASH_RE.finditer(remaining):
        repo = _repo(current.forge, match.group(1), match.group(2))
        if repo is None:
            continue
        hits.append(_MentionHit(repo=repo, number=int(match.group(3)), kind=None))
    remaining = _REPO_HASH_RE.sub(" ", remaining)
    for match in _HASH_RE.finditer(remaining):
        hits.append(_MentionHit(repo=current, number=int(match.group(1)), kind=None))
    return tuple(hits)


def _repo(forge: str, owner: str, name: str) -> RepoRef | None:
    try:
        return RepoRef(forge=forge, owner=owner, name=name)
    except InvalidInputError:
        return None


def _resolve_mention(hit: _MentionHit, items: WorkItemRepository) -> tuple[ItemRef, ...]:
    kinds = (hit.kind,) if hit.kind is not None else (ItemKind.ISSUE, ItemKind.PULL_REQUEST)
    cached = tuple(
        ref
        for kind in kinds
        if items.get(ref := ItemRef(repo=hit.repo, kind=kind, number=hit.number)) is not None
    )
    if cached:
        return cached
    if hit.kind is not None:
        return (ItemRef(repo=hit.repo, kind=hit.kind, number=hit.number),)
    # 未缓存且种类未知时先按 Issue 占位，标题保持未知。
    return (ItemRef(repo=hit.repo, kind=ItemKind.ISSUE, number=hit.number),)


def _is_self(current: ItemRef, found: ItemRef, mentioned_kind: ItemKind | None) -> bool:
    if found == current:
        return True
    return mentioned_kind is None and found.repo == current.repo and found.number == current.number


def _relation(
    kind: RelationKind, ref: ItemRef, items: WorkItemRepository, reason: Reason
) -> Relation:
    cached = items.get(ref)
    title = None if cached is None else cached.summary.title
    return Relation(kind=kind, ref=ref, title=title, reason=reason)


def _dedupe(relations: list[Relation]) -> tuple[Relation, ...]:
    kept: dict[ItemRef, Relation] = {}
    for relation in relations:
        current = kept.get(relation.ref)
        if current is None or _KIND_RANK[relation.kind] < _KIND_RANK[current.kind]:
            kept[relation.ref] = relation
    return tuple(kept.values())
