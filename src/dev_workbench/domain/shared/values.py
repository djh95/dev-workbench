"""不可变值对象，创建时校验不变量。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType

from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.errors import InvalidInputError

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]*$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


def freeze_map[K, V](value: Mapping[K, V]) -> Mapping[K, V]:
    if isinstance(value, MappingProxyType):
        return value
    return MappingProxyType(dict(value))


def require_utc(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise InvalidInputError(f"{label} must be timezone-aware UTC")
    return value.astimezone(UTC)


def optional_utc(value: datetime | None, label: str) -> datetime | None:
    if value is None:
        return None
    return require_utc(value, label)


def _no_params() -> Mapping[str, str | int]:
    return MappingProxyType({})


@dataclass(frozen=True)
class CommitSha:
    """经校验的提交号，供传参给子进程和状态比较使用。"""

    value: str

    def __post_init__(self) -> None:
        normalized = self.value.lower()
        if not _COMMIT_SHA_RE.fullmatch(normalized):
            raise InvalidInputError(f"invalid commit sha: {self.value!r}")
        if normalized != self.value:
            object.__setattr__(self, "value", normalized)


@dataclass(frozen=True)
class RepoRef:
    forge: str
    owner: str
    name: str

    def __post_init__(self) -> None:
        for label, part in (
            ("forge", self.forge),
            ("owner", self.owner),
            ("name", self.name),
        ):
            if not _SAFE_SEGMENT_RE.fullmatch(part) or part in {".", ".."}:
                raise InvalidInputError(f"invalid repo {label}: {part!r}")


@dataclass(frozen=True)
class ItemRef:
    """包含 kind 以兼容 PR/MR 与 Issue 编号独立的平台。"""

    repo: RepoRef
    kind: ItemKind
    number: int

    def __post_init__(self) -> None:
        if isinstance(self.number, bool) or not isinstance(self.number, int) or self.number <= 0:
            raise InvalidInputError(f"invalid item number: {self.number}")


@dataclass(frozen=True)
class Account:
    """按平台和稳定 ID 判等，改名不影响。"""

    forge: str
    id: str
    login: str = field(compare=False)
    is_bot: bool = field(default=False, compare=False)

    def __post_init__(self) -> None:
        for label, part in (("forge", self.forge), ("id", self.id), ("login", self.login)):
            if (
                not part
                or part.startswith("-")
                or part.strip() != part
                or any(ch.isspace() or ch == "/" for ch in part)
            ):
                raise InvalidInputError(f"invalid account {label}: {part!r}")


@dataclass(frozen=True)
class Mention:
    """一次 @ 我的证据（可能来自正文、评论、评审或线程回复）。"""

    at: datetime
    url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", require_utc(self.at, "mention.at"))


@dataclass(frozen=True)
class UndoToken:
    """服务端颁发的短期撤销令牌，供无状态 HTTP 请求撤销操作。"""

    value: str


@dataclass(frozen=True)
class Reason:
    """稳定原因代码。显示文案由入口层翻译。"""

    code: str
    params: Mapping[str, str | int] = field(default_factory=_no_params)
    evidence_url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", freeze_map(self.params))
