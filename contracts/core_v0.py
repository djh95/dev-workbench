"""个人核心（M1–M3）模块间接口草案 v0。

仅用于评审。各任务落地某一段后，在同一次改动里把这一段换成从 dev_workbench 导入，
草案只保留尚未落地的部分；全部落地后删除本文件。
约定见 docs/interfaces.md。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from dev_workbench.domain import (
    Batch,
    ForgeGateway,
    Issue,  # noqa: F401  # C1 落地后草案改为从正式代码导入
    PullRequest,  # noqa: F401  # 已落地，草案改为从正式代码导入
    RepoPolicy,  # noqa: F401  # 已落地，草案改为从正式代码导入
    RepositoryCatalog,
    ReviewProgress,  # noqa: F401  # B1 落地后草案改为从正式代码导入
    SyncStatus,
    TrackingRepository,  # noqa: F401  # B1 落地后草案改为从正式代码导入
    UserTracking,
    Viewer,
    WorkItem,
)
from dev_workbench.domain.shared import (
    ChangedFile,
    CheckState,
    InvalidInputError,
    ItemPatch,
    ItemRef,
    ItemState,
    Part,
    PartStamp,
    Reason,
    RepoRef,
    ReviewMark,
    ScopeName,
    Turn,
    UndoToken,
)
from dev_workbench.services.my_prs import ItemCard


def _freeze_map[K, V](value: Mapping[K, V]) -> Mapping[K, V]:
    if isinstance(value, MappingProxyType):
        return value
    return MappingProxyType(dict(value))


def _require_utc(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise InvalidInputError(f"{label} must be timezone-aware UTC")
    return value.astimezone(UTC)


def _optional_utc(value: datetime | None, label: str) -> datetime | None:
    if value is None:
        return None
    return _require_utc(value, label)


# F8 已落地：错误、枚举与值对象。F9 已落地：分块数据。F2 已落地：WorkItem、PullRequest。
# F3 已落地：Viewer、RepoPolicy、RepositoryCatalog、Blocker、BlockerRule。
# F4 已落地：Clock、Batch、ForgeGateway、SearchQuery、FetchResult、ItemFilter、
# WorkItemRepository、SyncState、SyncStatus、SyncStateRepository 及配套类型。
# F7 已落地：SessionService、ItemCard、MyPrQuery、MyPullRequestsService。
# A12 已落地：AgentSession、AgentSessionRepository。
# C1 已落地：Issue。
# B1 已落地：Snooze、UserTracking、ReviewProgress、TrackingRepository。从正式代码导入。
# B12 尚未落地：ReviewRow、ReviewService、TrackingService。

# ---------- 领域对象（只列跨模块使用的成员） ----------


@dataclass(frozen=True)
class RelevanceContext:
    my_items: frozenset[ItemRef]
    my_open_files: Mapping[RepoRef, frozenset[str]]
    followed: frozenset[ItemRef]
    catalog: RepositoryCatalog

    def __post_init__(self) -> None:
        object.__setattr__(self, "my_open_files", _freeze_map(self.my_open_files))


class RelevanceSignal(Protocol):
    def match(self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext) -> Reason | None: ...


# ---------- 基础设施接口 ----------
# F4 已落地：Clock、Batch、ForgeGateway、SearchQuery、FetchResult、ItemFilter、WorkItemRepository。
# A12 已落地：AgentSession、AgentSessionRepository。从 dev_workbench.domain 导入。
# A9 已落地：UsageLog。从 dev_workbench.domain 导入。
# B1 已落地：TrackingRepository。从 dev_workbench.domain 导入。


# ---------- 同步 ----------
# F4 已落地：SyncState、SyncStatus、SyncStateRepository。


@dataclass(frozen=True)
class ScopeBatch:
    batch: Batch[ItemPatch]
    members: frozenset[ItemRef]  # 本批应归入该来源的条目
    gone: tuple[ItemRef, ...] = ()  # 确认已删除或转移
    inaccessible: tuple[ItemRef, ...] = ()  # 无权访问，保留缓存不得 forget


class SyncScope(Protocol):
    """需要读缓存的实现通过构造函数接收仓储。"""

    @property
    def name(self) -> ScopeName: ...
    @property
    def interval(self) -> timedelta: ...
    @property
    def enumerates_all(self) -> bool:
        """为 True 时，一轮结束后用暂存成员整体替换来源成员。"""
        ...

    def next_batch(
        self, gateway: ForgeGateway, since: datetime | None, cursor: str | None
    ) -> ScopeBatch: ...


# ---------- 应用服务（供页面和命令行使用） ----------


@dataclass(frozen=True)
class ReviewRow:
    card: ItemCard
    matched_files: tuple[ChangedFile, ...]
    files_complete: bool
    checks: CheckState | None
    review_mark: ReviewMark | None = None
    large_change: bool = False


class InboxGroup(StrEnum):
    REPLY = "reply"
    MY_PRS = "my_prs"
    REVIEW = "review"
    WATCH = "watch"


@dataclass(frozen=True)
class InboxEntry:
    group: InboxGroup
    card: ItemCard


class InboxSource(Protocol):
    def entries(self, viewer: Viewer, now: datetime) -> Sequence[InboxEntry]: ...


class RelationKind(StrEnum):
    EXPLICIT = "explicit"
    MENTION = "mention"
    SHARED_FILES = "shared_files"


@dataclass(frozen=True)
class Relation:
    kind: RelationKind
    ref: ItemRef
    title: str | None  # 本地没有缓存时为 None
    reason: Reason


@dataclass(frozen=True)
class ItemDetail:
    item: WorkItem
    tracking: UserTracking
    status: str | None
    turn: Turn
    reasons: tuple[Reason, ...]


def _no_stamps() -> Mapping[Part, PartStamp]:
    return MappingProxyType({})


@dataclass(frozen=True)
class Diagnosis:
    ref: ItemRef
    found: bool
    title: str | None = None
    url: str | None = None
    state: ItemState | None = None
    scopes: frozenset[ScopeName] = frozenset()
    part_stamps: Mapping[Part, PartStamp] = field(default_factory=_no_stamps)
    matched: tuple[Reason, ...] = ()
    unmatched: tuple[Reason, ...] = ()
    excluded_by: tuple[Reason, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "part_stamps", _freeze_map(self.part_stamps))


class HandoffKind(StrEnum):
    PUSH_MY_PR = "push_my_pr"
    REVIEW_PR = "review_pr"


class ReviewService(Protocol):
    def queue(
        self, viewer: Viewer, only_mine: bool = True, include_drafts: bool = False
    ) -> Sequence[ReviewRow]: ...


class InboxService(Protocol):
    def inbox(self, viewer: Viewer, only_hidden: bool = False) -> Sequence[InboxEntry]: ...


class DetailService(Protocol):
    def detail(self, viewer: Viewer, ref: ItemRef) -> ItemDetail: ...
    def related(self, viewer: Viewer, ref: ItemRef) -> Sequence[Relation]: ...


class DiagnosisService(Protocol):
    def diagnose(self, viewer: Viewer, url: str) -> Diagnosis:
        """链接格式无效时抛 InvalidInputError。本地未找到时返回 found=False。"""
        ...


class HandoffService(Protocol):
    def render(self, viewer: Viewer, ref: ItemRef, kind: HandoffKind) -> str: ...


class TrackingService(Protocol):
    """每个修改都返回服务端颁发的撤销令牌，供无状态 HTTP 请求撤销。"""

    def mark_seen(self, viewer: Viewer, ref: ItemRef) -> UndoToken: ...
    def snooze(self, viewer: Viewer, ref: ItemRef, until: datetime | None) -> UndoToken: ...
    def dismiss_inbox(
        self,
        viewer: Viewer,
        ref: ItemRef,
        irrelevant_signals: Sequence[str] = (),
    ) -> UndoToken:
        """若当前条目为草稿 PR，自动记录草稿态隐藏以便转正时自动恢复。"""
        ...

    def restore_inbox(self, viewer: Viewer, ref: ItemRef) -> UndoToken:
        """从已隐藏/已忽略或已延后状态手动恢复条目。"""
        ...

    def dismiss_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken: ...
    def restore_review(self, viewer: Viewer, ref: ItemRef) -> UndoToken: ...
    def follow(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken: ...
    def pin_review(self, viewer: Viewer, ref: ItemRef, on: bool) -> UndoToken: ...
    def mark_review(self, viewer: Viewer, ref: ItemRef, mark: ReviewMark) -> UndoToken: ...
    def undo(self, viewer: Viewer, token: UndoToken) -> None:
        """令牌不存在、已过期或归属与 viewer 不符时抛 InvalidInputError。"""
        ...


class SyncService(Protocol):
    def request_run(self, scope: ScopeName | None = None) -> bool:
        """非阻塞。指定来源已在运行或已排队时返回 False，其余情况返回 True。
        scope 为 None 表示排入全部来源，只要有一个来源被排入就返回 True。"""
        ...

    def run_once(self, scope: ScopeName | None = None) -> Sequence[SyncStatus]:
        """阻塞执行一轮，供命令行与冒烟测试使用。"""
        ...

    def status(self) -> Sequence[SyncStatus]: ...


# ---------- 页面挂载 ----------


class Page(ABC):
    path: str
    title_key: str
    order: int
    required_capability: str | None = None

    @abstractmethod
    def router(self) -> object:
        """实现时收窄为 fastapi.APIRouter。"""
