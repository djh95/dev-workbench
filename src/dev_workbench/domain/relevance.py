"""收件箱相关性信号。每种信号命中时给出稳定理由。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy, RepositoryCatalog
from dev_workbench.domain.shared.enums import ActivityKind, ItemState
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import Files
from dev_workbench.domain.shared.values import Account, ItemRef, Reason, RepoRef, freeze_map
from dev_workbench.domain.viewer import Viewer
from dev_workbench.domain.work_item import WorkItem

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
_PARTICIPATION_ACTIVITIES = frozenset({ActivityKind.COMMENT, ActivityKind.REVIEW})
_PUBLIC_FILES = frozenset(
    {
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "uv.lock",
        "poetry.lock",
        "Cargo.lock",
        "go.mod",
        "go.sum",
        "requirements.txt",
        "Pipfile.lock",
        "composer.lock",
    }
)


@dataclass(frozen=True)
class RelevanceContext:
    """跨条目相关性判断所需的个人上下文。

    评估我的开放 PR 的同文件信号时，调用方必须填按条目的 `my_open_pr_files`。
    """

    my_items: frozenset[ItemRef]
    my_open_files: Mapping[RepoRef, frozenset[str]]
    followed: frozenset[ItemRef]
    catalog: RepositoryCatalog
    my_open_pr_files: Mapping[ItemRef, frozenset[str]] = freeze_map({})

    def __post_init__(self) -> None:
        object.__setattr__(self, "my_open_files", freeze_map(self.my_open_files))
        object.__setattr__(self, "my_open_pr_files", freeze_map(self.my_open_pr_files))


class RelevanceSignal(Protocol):
    """一种相关性信号。未命中时返回 None。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None: ...


def default_relevance_signals() -> tuple[RelevanceSignal, ...]:
    """返回收件箱使用的七种相关性信号。"""
    return (
        ParticipatedSignal(),
        MentionedSignal(),
        ReferencedSignal(),
        WatchedPathSignal(),
        SameFileSignal(),
        KeywordSignal(),
        FollowedSignal(),
    )


class ParticipatedSignal:
    """我创建、评论或评审过。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None:
        ctx.catalog.policy(item.ref.repo)
        if viewer.owns(item.summary.author):
            return Reason("participated")
        if item.activities is not None and any(
            activity.kind in _PARTICIPATION_ACTIVITIES and viewer.owns(activity.actor)
            for activity in item.activities.items
        ):
            return Reason("participated")
        if isinstance(item, PullRequest) and item.reviews is not None:
            if any(viewer.owns(review.author) for review in item.reviews.reviews):
                return Reason("participated")
            if any(
                viewer.owns(comment.author)
                for thread in item.reviews.threads
                for comment in thread.comments
            ):
                return Reason("participated")
        return None


class MentionedSignal:
    """正文或评论提到我的账号。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None:
        policy = ctx.catalog.policy(item.ref.repo)
        if _human_mentions(item.summary.author, item.summary.body, viewer, policy):
            return Reason("mentioned")
        if item.activities is not None and any(
            _human_mentions(activity.actor, activity.body, viewer, policy)
            for activity in item.activities.items
        ):
            return Reason("mentioned")
        if isinstance(item, PullRequest) and item.reviews is not None:
            if any(
                _human_mentions(review.author, review.body, viewer, policy)
                for review in item.reviews.reviews
            ):
                return Reason("mentioned")
            if any(
                _human_mentions(comment.author, comment.body, viewer, policy)
                for thread in item.reviews.threads
                for comment in thread.comments
            ):
                return Reason("mentioned")
        return None


class ReferencedSignal:
    """其他条目链接到我创建的 PR 或 Issue。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None:
        del viewer
        ctx.catalog.policy(item.ref.repo)
        if item.links is None:
            return None
        if item.ref in ctx.my_items:
            return None
        if any(link.target in ctx.my_items for link in item.links.items):
            return Reason("referenced")
        return None


class WatchedPathSignal:
    """变更文件命中负责路径。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None:
        ctx.catalog.policy(item.ref.repo)
        files = _files(item)
        if files is None:
            return None
        if viewer.matched_paths(item.ref.repo, files):
            return Reason("watched_path")
        return None


class SameFileSignal:
    """与我的开放 PR 改了同一文件。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None:
        policy = ctx.catalog.policy(item.ref.repo)
        files = _files(item)
        if files is None:
            return None
        mine = _other_open_files(item, viewer, ctx)
        shared = {
            changed.path
            for changed in files.files
            if changed.path in mine and not _public_file(changed.path, policy)
        }
        if shared:
            return Reason("same_file")
        return None


class KeywordSignal:
    """标题或正文命中配置词。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None:
        ctx.catalog.policy(item.ref.repo)
        words = viewer.keywords.get(item.ref.repo, ())
        text = f"{item.summary.title}\n{item.summary.body}"
        if any(_keyword_hit(text, word) for word in words):
            return Reason("keyword")
        return None


class FollowedSignal:
    """我主动关注。"""

    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None:
        del viewer
        ctx.catalog.policy(item.ref.repo)
        if item.ref in ctx.followed:
            return Reason("followed")
        return None


def _files(item: WorkItem) -> Files | None:
    return item.files if isinstance(item, PullRequest) else None


def _is_my_open_pr(item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> bool:
    return (
        isinstance(item, PullRequest)
        and item.summary.state is ItemState.OPEN
        and (item.ref in ctx.my_items or viewer.owns(item.summary.author))
    )


def _other_open_files(item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> frozenset[str]:
    if not _is_my_open_pr(item, viewer, ctx):
        return ctx.my_open_files.get(item.ref.repo, frozenset())
    if not ctx.my_open_pr_files:
        raise InvalidInputError("my_open_pr_files is required when evaluating my open pull request")
    others: set[str] = set()
    for ref, paths in ctx.my_open_pr_files.items():
        if ref != item.ref and ref.repo == item.ref.repo:
            others.update(paths)
    return frozenset(others)


def _human_mentions(author: Account | None, body: str, viewer: Viewer, policy: RepoPolicy) -> bool:
    return not policy.is_bot(author) and viewer.mentions(body)


def _public_file(path: str, policy: RepoPolicy) -> bool:
    name = path.rsplit("/", 1)[-1]
    if name in _PUBLIC_FILES:
        return True
    return any(
        path == ignored or path.startswith(f"{ignored.rstrip('/')}/")
        for ignored in policy.ignored_paths
    )


def _keyword_hit(text: str, word: str) -> bool:
    if word == "":
        return False
    if _CJK_RE.search(word):
        return word in text
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])"
    return re.search(pattern, text, re.I) is not None
