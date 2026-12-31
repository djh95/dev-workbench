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
    PullRequest,
    RepoPolicy,
    RepositoryCatalog,
    SyncStatus,
    Viewer,
    WorkItem,
)
from dev_workbench.domain.shared import (
    ChangedFile,
    CheckState,
    CommitSha,
    InvalidInputError,
    IssueType,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Part,
    PartStamp,
    Reason,
    RepoRef,
    ReviewMark,
    ReviewStatus,
    ScopeName,
    Turn,
    UndoToken,
)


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

# ---------- 领域对象（只列跨模块使用的成员） ----------


@dataclass(frozen=True)
class Issue(WorkItem):
    @property
    def kind(self) -> ItemKind:
        return ItemKind.ISSUE

    def classify(self, policy: RepoPolicy) -> IssueType:
        raise NotImplementedError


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


# ---------- 个人状态 ----------


@dataclass(frozen=True)
class Snooze:
    until: datetime | None  # None 表示等到有新动静
    since: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "until", _optional_utc(self.until, "snooze.until"))
        object.__setattr__(self, "since", _require_utc(self.since, "snooze.since"))


@dataclass(frozen=True)
class UserTracking:
    """个人状态。收件箱忽略与检视队列忽略、关注与手动入队彼此独立。"""

    owner_id: str
    ref: ItemRef
    seen_at: datetime | None = None
    snooze: Snooze | None = None
    inbox_dismissed_at: datetime | None = None
    inbox_dismissed_while_draft: bool = (
        False  # 草稿态隐藏；PR 转正后由 is_visible 在读取时判定为不再隐藏
    )
    review_dismissed_at: datetime | None = None
    followed: bool = False  # 收件箱手动关注
    review_pinned: bool = False  # 检视队列手动加入
    review_mark: ReviewMark | None = None
    marked_sha: CommitSha | None = None
    marked_at: datetime | None = None
    false_positives: tuple[str, ...] = ()  # 被标为「无关」的信号代码

    def __post_init__(self) -> None:
        object.__setattr__(self, "seen_at", _optional_utc(self.seen_at, "tracking.seen_at"))
        object.__setattr__(
            self,
            "inbox_dismissed_at",
            _optional_utc(self.inbox_dismissed_at, "tracking.inbox_dismissed_at"),
        )
        object.__setattr__(
            self,
            "review_dismissed_at",
            _optional_utc(self.review_dismissed_at, "tracking.review_dismissed_at"),
        )
        object.__setattr__(self, "marked_at", _optional_utc(self.marked_at, "tracking.marked_at"))

    def mark_seen(self, at: datetime) -> UserTracking:
        raise NotImplementedError

    def snooze_until(self, until: datetime | None, since: datetime) -> UserTracking:
        raise NotImplementedError

    def dismiss_inbox(
        self,
        at: datetime,
        irrelevant_signals: Sequence[str] = (),
        *,
        while_draft: bool = False,
    ) -> UserTracking:
        raise NotImplementedError

    def restore_inbox(self) -> UserTracking:
        """手动恢复被隐藏/忽略或延后的条目。"""
        raise NotImplementedError

    def dismiss_review(self, at: datetime) -> UserTracking:
        raise NotImplementedError

    def restore_review(self) -> UserTracking:
        """手动恢复在检视队列中被忽略的条目。"""
        raise NotImplementedError

    def set_followed(self, on: bool) -> UserTracking:
        raise NotImplementedError

    def set_review_pinned(self, on: bool) -> UserTracking:
        raise NotImplementedError

    def set_review_mark(
        self, mark: ReviewMark, head_sha: CommitSha | None, at: datetime
    ) -> UserTracking:
        raise NotImplementedError

    def is_visible(self, item: WorkItem, viewer: Viewer, policy: RepoPolicy, now: datetime) -> bool:
        raise NotImplementedError


@dataclass(frozen=True)
class ReviewProgress:
    status: ReviewStatus
    my_turn: bool
    since: datetime
    last_reviewed_sha: CommitSha | None = None
    matched_files: tuple[ChangedFile, ...] = ()
    possible_match: bool = False  # 文件列表不完整且未命中已知文件时为 True
    syncing: bool = False  # 缺块时保持上次状态，并提示同步中

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", _require_utc(self.since, "review_progress.since"))

    @classmethod
    def of(
        cls,
        pr: PullRequest,
        viewer: Viewer,
        tracking: UserTracking,
        policy: RepoPolicy,
        now: datetime,
        *,
        previous: ReviewProgress | None = None,
        scopes: frozenset[ScopeName] = frozenset(),
    ) -> ReviewProgress | None:
        """不在队列中时返回 None。reviews 未获取时用 previous 保持上次状态。"""
        raise NotImplementedError


# ---------- 基础设施接口 ----------
# F4 已落地：Clock、Batch、ForgeGateway、SearchQuery、FetchResult、ItemFilter、WorkItemRepository。


class TrackingRepository(Protocol):
    def get(self, owner_id: str, ref: ItemRef) -> UserTracking:
        """没有记录时返回默认值。"""
        ...

    def all(self, owner_id: str) -> Mapping[ItemRef, UserTracking]: ...
    def save(self, tracking: UserTracking) -> None: ...


# ---------- 同步 ----------
# F4 已落地：SyncState、SyncStatus、SyncStateRepository。


class UsageLog(Protocol):
    """本机指标记录。surface 为页面或分组标识（如 "my_prs"、"inbox:watch"）。"""

    def record_visit(self, at: datetime) -> None: ...
    def record_sync(self, status: SyncStatus) -> None: ...
    def record_lag(self, scope: ScopeName, lag: timedelta) -> None: ...
    def record_shown(self, ref: ItemRef, surface: str, at: datetime) -> None: ...
    def record_irrelevant(
        self,
        ref: ItemRef,
        surface: str,
        signal_codes: Sequence[str],
        at: datetime,
    ) -> None: ...
    def record_acted(self, ref: ItemRef, surface: str, wait: timedelta, at: datetime) -> None: ...
    def export(self) -> str: ...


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
class ItemCard:
    ref: ItemRef
    title: str
    url: str
    status: str  # 稳定状态码
    turn: Turn
    reasons: tuple[Reason, ...]
    since: datetime
    updated_at: datetime
    is_draft: bool = False
    head_sha: CommitSha | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", _require_utc(self.since, "card.since"))
        object.__setattr__(self, "updated_at", _require_utc(self.updated_at, "card.updated_at"))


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


class SessionService(Protocol):
    def current_viewer(self) -> Viewer: ...


class MyPrScope(StrEnum):
    """我的 PR 顶层筛选。"""

    ALL = "all"
    NEEDS_ME = "needs_me"
    WAITING_OTHERS = "waiting_others"


class MyPrActionFilter(StrEnum):
    """我的 PR 按动作细筛，与 my-prs 规格中的阻塞原因对应。"""

    CODE_CHANGE = "code_change"  # 改代码总桶：回复评论、CI 失败、冲突/需更新
    REPLY_COMMENT = "reply_comment"  # 回复评论改代码
    CI_FAILED = "ci_failed"  # CI 失败改代码
    CONFLICT_OR_BEHIND = "conflict_or_behind"  # 冲突 / 需更新分支
    PENDING_VERIFY = "pending_verify"  # 待验证：需触发 CI、检查中
    NEED_REVIEW = "need_review"  # 找人检视：等评审、等维护者
    NEED_REVIEW_REMIND = "need_review_remind"  # 找人检视（超时需催办）
    NEED_MERGE = "need_merge"  # 找人合入：可合入


@dataclass(frozen=True)
class MyPrQuery:
    scope: MyPrScope = MyPrScope.ALL
    action: MyPrActionFilter | None = None
    include_drafts: bool = True
    only_hidden: bool = False


class MyPullRequestsService(Protocol):
    def list(self, viewer: Viewer, query: MyPrQuery | None = None) -> Sequence[ItemCard]: ...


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
