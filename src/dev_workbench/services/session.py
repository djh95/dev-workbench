from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from dev_workbench.domain.ports import ForgeGateway
from dev_workbench.domain.repo_policy import RepositoryCatalog
from dev_workbench.domain.shared.values import RepoRef
from dev_workbench.domain.viewer import Viewer as Viewer


class SessionService(Protocol):
    def current_viewer(self) -> Viewer: ...


class LocalSessionService:
    def __init__(
        self,
        gateway: ForgeGateway,
        catalog: RepositoryCatalog,
        watched_paths: Mapping[RepoRef, tuple[str, ...]],
        keywords: Mapping[RepoRef, tuple[str, ...]],
    ) -> None:
        self._gateway = gateway
        self._catalog = catalog
        self._watched_paths = watched_paths
        self._keywords = keywords

    def current_viewer(self) -> Viewer:
        me = self._gateway.current_account()
        known = frozenset(self._catalog.repos())
        return Viewer(
            owner_id=me.id,
            me=me,
            watched_paths={repo: p for repo, p in self._watched_paths.items() if repo in known},
            keywords={repo: w for repo, w in self._keywords.items() if repo in known},
        )
