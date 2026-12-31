"""Issue 实体。类型只用于筛选，判断不了时为其他。"""

from __future__ import annotations

from dataclasses import dataclass

from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import IssueType, ItemKind
from dev_workbench.domain.work_item import WorkItem

_DEFAULT_LABELS: dict[str, IssueType] = {
    "bug": IssueType.BUG,
    "defect": IssueType.BUG,
    "缺陷": IssueType.BUG,
    "rfc": IssueType.DESIGN,
    "design": IssueType.DESIGN,
    "设计": IssueType.DESIGN,
    "feature": IssueType.FEATURE,
    "enhancement": IssueType.FEATURE,
    "功能": IssueType.FEATURE,
    "tracking": IssueType.TRACKING,
    "epic": IssueType.TRACKING,
    "跟踪": IssueType.TRACKING,
}
_PREFIXES: tuple[tuple[str, IssueType], ...] = (
    ("bug", IssueType.BUG),
    ("缺陷", IssueType.BUG),
    ("rfc", IssueType.DESIGN),
    ("design", IssueType.DESIGN),
    ("设计", IssueType.DESIGN),
    ("feature", IssueType.FEATURE),
    ("feat", IssueType.FEATURE),
    ("功能", IssueType.FEATURE),
    ("tracking", IssueType.TRACKING),
    ("epic", IssueType.TRACKING),
    ("跟踪", IssueType.TRACKING),
)


@dataclass(frozen=True)
class Issue(WorkItem):
    """Issue 条目。标签来自摘要，类型由 classify 计算。"""

    @property
    def kind(self) -> ItemKind:
        return ItemKind.ISSUE

    def classify(self, policy: RepoPolicy) -> IssueType:
        """按仓库标签映射、默认标签和标题前缀归类。判断不了时返回 OTHER。"""
        mapped = _from_labels(self.summary.labels, policy)
        if mapped is not None:
            return mapped
        prefixed = _from_title(self.summary.title)
        if prefixed is not None:
            return prefixed
        return IssueType.OTHER


def _from_labels(labels: tuple[str, ...], policy: RepoPolicy) -> IssueType | None:
    policy_map = {key.casefold(): value for key, value in policy.issue_types.items()}
    for label in labels:
        found = policy_map.get(label.casefold())
        if found is not None:
            return found
    for label in labels:
        found = _DEFAULT_LABELS.get(label.casefold())
        if found is not None:
            return found
    return None


def _from_title(title: str) -> IssueType | None:
    text = title.strip().casefold()
    for prefix, issue_type in _PREFIXES:
        if _has_prefix(text, prefix.casefold()):
            return issue_type
    return None


def _has_prefix(title: str, prefix: str) -> bool:
    if title == prefix or title.startswith(f"{prefix}:") or title.startswith(f"{prefix} "):
        return True
    bracketed = f"[{prefix}]"
    if title == bracketed:
        return True
    return title.startswith(bracketed) and title[len(bracketed) : len(bracketed) + 1].isspace()
