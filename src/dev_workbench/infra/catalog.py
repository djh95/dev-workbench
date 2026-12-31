from __future__ import annotations

from collections.abc import Sequence

from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.values import RepoRef
from dev_workbench.infra.config import LocalConfig

_DEFAULT_FORGE = "github"
_DEFAULT_POLICY = RepoPolicy()


class ConfiguredCatalog:
    def __init__(self, config: LocalConfig, *, forge: str = _DEFAULT_FORGE) -> None:
        repos: list[RepoRef] = []
        for scope in config.repositories:
            owner, name = scope.full_name.split("/", 1)
            repos.append(RepoRef(forge=forge, owner=owner, name=name))
        self._repos = tuple(repos)

    def repos(self) -> Sequence[RepoRef]:
        return self._repos

    def policy(self, repo: RepoRef) -> RepoPolicy:
        return _DEFAULT_POLICY
