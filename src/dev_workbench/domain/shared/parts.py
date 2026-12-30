"""ForgeGateway 与仓储之间传递的分块数据。None 表示尚未获取。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from dev_workbench.domain.shared.enums import (
    UNKNOWN,
    ActivityKind,
    CheckState,
    ItemState,
    LinkKind,
    Mergeable,
    ReviewKind,
    Unknown,
)
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import (
    Account,
    CommitSha,
    ItemRef,
    optional_utc,
    require_utc,
)

_TERMINAL_STATES = frozenset({CheckState.PASSED, CheckState.FAILED})


@dataclass(frozen=True)
class Summary:
    title: str
    body: str
    url: str
    author: Account | None
    state: ItemState
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    labels: tuple[str, ...] = ()
    assignees: tuple[Account, ...] = ()
    is_draft: bool = False
    head_sha: CommitSha | None = None
    head_committed_at: datetime | None = None
    is_private: bool | Unknown = UNKNOWN

    def __post_init__(self) -> None:
        object.__setattr__(self, "created_at", require_utc(self.created_at, "summary.created_at"))
        object.__setattr__(self, "updated_at", require_utc(self.updated_at, "summary.updated_at"))
        object.__setattr__(self, "closed_at", optional_utc(self.closed_at, "summary.closed_at"))
        object.__setattr__(
            self,
            "head_committed_at",
            optional_utc(self.head_committed_at, "summary.head_committed_at"),
        )


@dataclass(frozen=True)
class ChangedFile:
    path: str
    additions: int
    deletions: int


@dataclass(frozen=True)
class Files:
    files: tuple[ChangedFile, ...]
    complete: bool = True
    total_count: int | None = None


@dataclass(frozen=True)
class FailedCheck:
    name: str
    url: str | None = None


@dataclass(frozen=True)
class Checks:
    state: CheckState
    mergeable: Mergeable | Unknown
    failed: tuple[FailedCheck, ...] = ()
    last_terminal_state: CheckState | None = None
    terminal_changed_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.last_terminal_state not in {None, CheckState.PASSED, CheckState.FAILED}:
            raise InvalidInputError("last_terminal_state must be PASSED, FAILED or None")
        object.__setattr__(
            self,
            "terminal_changed_at",
            optional_utc(self.terminal_changed_at, "checks.terminal_changed_at"),
        )

    def with_previous(self, previous: Checks | None, at: datetime) -> Checks:
        """维护 PASSED 与 FAILED 之间的终态翻转，中间的 PENDING 不丢上次终态。"""
        moment = require_utc(at, "checks.with_previous.at")
        if self.state in _TERMINAL_STATES:
            changed_at: datetime | None = moment
            if previous is not None and previous.last_terminal_state == self.state:
                changed_at = previous.terminal_changed_at
            return replace(self, last_terminal_state=self.state, terminal_changed_at=changed_at)
        if previous is None:
            return replace(self, last_terminal_state=None, terminal_changed_at=None)
        return replace(
            self,
            last_terminal_state=previous.last_terminal_state,
            terminal_changed_at=previous.terminal_changed_at,
        )


@dataclass(frozen=True)
class Review:
    id: str
    author: Account | None
    kind: ReviewKind
    commit_sha: CommitSha | None
    submitted_at: datetime
    body: str = ""
    url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "submitted_at", require_utc(self.submitted_at, "review.submitted_at")
        )


@dataclass(frozen=True)
class ThreadComment:
    author: Account | None
    at: datetime
    body: str = ""
    url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", require_utc(self.at, "thread_comment.at"))


@dataclass(frozen=True)
class Thread:
    id: str
    path: str | None
    resolved: bool
    comments: tuple[ThreadComment, ...]
    url: str


@dataclass(frozen=True)
class Reviews:
    reviews: tuple[Review, ...]
    threads: tuple[Thread, ...] = ()
    requested: tuple[Account, ...] = ()


@dataclass(frozen=True)
class Activity:
    id: str
    kind: ActivityKind
    actor: Account | None
    at: datetime
    body: str = ""
    url: str | None = None
    target: Account | None = None
    commit_sha: CommitSha | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", require_utc(self.at, "activity.at"))


@dataclass(frozen=True)
class Activities:
    items: tuple[Activity, ...]
    complete: bool = True


@dataclass(frozen=True)
class Link:
    """有向关联边。仓储按 source 或 target 双向查询。"""

    kind: LinkKind
    source: ItemRef
    target: ItemRef


@dataclass(frozen=True)
class Links:
    items: tuple[Link, ...]


type PartData = Summary | Files | Checks | Reviews | Activities | Links


@dataclass(frozen=True)
class Fetched[T: PartData]:
    data: T
    fetched_at: datetime
    head_sha: CommitSha | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fetched_at", require_utc(self.fetched_at, "fetched_at"))


@dataclass(frozen=True)
class PartStamp:
    fetched_at: datetime
    head_sha: CommitSha | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fetched_at", require_utc(self.fetched_at, "fetched_at"))


@dataclass(frozen=True)
class ItemPatch:
    """None 表示本次没有取这一块，仓储必须保留原值。"""

    ref: ItemRef
    summary: Fetched[Summary] | None = None
    files: Fetched[Files] | None = None
    checks: Fetched[Checks] | None = None
    reviews: Fetched[Reviews] | None = None
    activities: Fetched[Activities] | None = None
    links: Fetched[Links] | None = None
