"""仓库策略与目录接口。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Protocol

from dev_workbench.domain.shared.enums import IssueType
from dev_workbench.domain.shared.values import Account, RepoRef, freeze_map


def _no_issue_types() -> Mapping[str, IssueType]:
    return {}


@dataclass(frozen=True)
class RepoPolicy:
    """各仓库的 CI 触发、合入要求、机器人名单和大改动阈值。"""

    ci_trigger_command: str | None = None
    ci_prompt_pattern: str | None = None
    require_up_to_date: bool = False
    maintainer_labels: frozenset[str] = frozenset()
    bot_logins: frozenset[str] = frozenset()
    stale_review_after: timedelta = timedelta(days=5)
    large_change_files: int = 50
    ignored_paths: tuple[str, ...] = ()
    issue_types: Mapping[str, IssueType] = field(default_factory=_no_issue_types)

    def __post_init__(self) -> None:
        object.__setattr__(self, "issue_types", freeze_map(self.issue_types))

    def is_bot(self, account: Account | None) -> bool:
        if account is None:
            return False
        if account.is_bot:
            return True
        listed = {login.casefold() for login in self.bot_logins}
        return account.login.casefold() in listed


class RepositoryCatalog(Protocol):
    """由配置构建。未配置的仓库返回默认 RepoPolicy。"""

    def repos(self) -> Sequence[RepoRef]: ...

    def policy(self, repo: RepoRef) -> RepoPolicy: ...
