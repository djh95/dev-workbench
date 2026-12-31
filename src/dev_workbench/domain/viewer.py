"""本机使用者的跨仓库视角。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from pathspec import PathSpec

from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import ChangedFile, Files
from dev_workbench.domain.shared.values import Account, RepoRef, freeze_map

_GLOB_MARKERS = frozenset("*?[")
_MENTION_RE = re.compile(r"(?<![A-Za-z0-9._-])@([A-Za-z0-9._-]+)(?![A-Za-z0-9._-])")


def _no_paths() -> Mapping[RepoRef, tuple[str, ...]]:
    return {}


@dataclass(frozen=True)
class Viewer:
    """本机使用者的跨仓库视角。owner_id 是个人数据的归属键。"""

    owner_id: str
    me: Account
    aliases: tuple[Account, ...] = ()
    watched_paths: Mapping[RepoRef, tuple[str, ...]] = field(default_factory=_no_paths)
    keywords: Mapping[RepoRef, tuple[str, ...]] = field(default_factory=_no_paths)

    def __post_init__(self) -> None:
        if not self.owner_id or self.owner_id.strip() != self.owner_id:
            raise InvalidInputError(f"invalid owner_id: {self.owner_id!r}")
        object.__setattr__(self, "watched_paths", freeze_map(self.watched_paths))
        object.__setattr__(self, "keywords", freeze_map(self.keywords))

    @property
    def all_accounts(self) -> frozenset[Account]:
        return frozenset((self.me, *self.aliases))

    def owns(self, account: Account | None) -> bool:
        return account is not None and account in self.all_accounts

    def mentions(self, text: str) -> bool:
        logins = {account.login.casefold() for account in self.all_accounts}
        return any(match.group(1).casefold() in logins for match in _MENTION_RE.finditer(text))

    def matched_paths(self, repo: RepoRef, files: Files) -> tuple[ChangedFile, ...]:
        patterns = self.watched_paths.get(repo, ())
        if not patterns:
            return ()
        prefixes, globs = _split_patterns(patterns)
        glob_spec = PathSpec.from_lines("gitignore", globs) if globs else None
        return tuple(
            changed
            for changed in files.files
            if _matches_prefix(changed.path, prefixes)
            or (glob_spec is not None and glob_spec.match_file(changed.path))
        )


def _split_patterns(patterns: tuple[str, ...]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    prefixes: list[str] = []
    globs: list[str] = []
    for pattern in patterns:
        if not pattern:
            raise InvalidInputError("watched path must not be empty")
        if any(marker in pattern for marker in _GLOB_MARKERS):
            globs.append(pattern)
        else:
            prefixes.append(pattern.rstrip("/"))
    return tuple(prefixes), tuple(globs)


def _matches_prefix(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in prefixes)
