"""仓储、平台与时钟接口。假实现由后续任务落地。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from dev_workbench.domain.agent_session import AgentSession
from dev_workbench.domain.shared.enums import ItemKind, ItemState, Part, ScopeName
from dev_workbench.domain.shared.parts import ItemPatch, Link, PartStamp
from dev_workbench.domain.shared.values import Account, ItemRef, RepoRef, optional_utc
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.work_item import WorkItem


class Clock(Protocol):
    """提供当前时间。"""

    def now(self) -> datetime:
        """必须返回带时区的 UTC。"""
        ...


@dataclass(frozen=True)
class Batch[T]:
    """一页平台结果。next_cursor 为 None 表示已到末尾。"""

    items: tuple[T, ...]
    next_cursor: str | None
    total_count: int | None = None
    cost: int = 0
    search_requests: int = 0


class ForgeGateway(Protocol):
    """读取平台数据并返回分块补丁。"""

    def current_account(self) -> Account: ...

    def resolve_account(self, login: str) -> Account | None:
        """将配置中的账号登录名解析为带稳定 ID 的 Account。"""
        ...

    def authored(
        self,
        account: Account,
        kind: ItemKind,
        repos: frozenset[RepoRef],
        closed_since: datetime | None,
        cursor: str | None,
    ) -> Batch[ItemPatch]:
        """closed_since 为 None 时列出开放条目，否则列出该时刻后关闭或合并的条目。
        repos 为空表示不限仓库。"""
        ...

    def search(self, query: SearchQuery, cursor: str | None) -> Batch[ItemPatch]:
        """只搜索开放条目。
        传入 updated_since 时，结果全部早于它之后即结束，next_cursor 为 None。"""
        ...

    def updated_in_repo(
        self,
        repo: RepoRef,
        kind: ItemKind,
        since: datetime | None,
        cursor: str | None,
        parts: frozenset[Part] = frozenset({Part.SUMMARY}),
    ) -> Batch[ItemPatch]:
        """按更新时间倒序。since 为 None 时只列开放条目，否则也含之后关闭的条目。
        parts 至少包含 SUMMARY，路径扫描可传 {SUMMARY, FILES} 以单次批量拉取。
        传入 since 时，批次内条目全部早于它即结束，next_cursor 为 None，不要求翻到末尾。"""
        ...

    def fetch(self, refs: Sequence[ItemRef], parts: frozenset[Part]) -> FetchResult: ...

    def codeowners(self, repo: RepoRef) -> str | None: ...


class Involvement(StrEnum):
    PARTICIPATED = "participated"
    MENTIONED = "mentioned"
    ASSIGNED = "assigned"
    REVIEW_REQUESTED = "review_requested"


@dataclass(frozen=True)
class SearchQuery:
    """平台搜索条件。updated_since 创建时归一为 UTC。"""

    involves: Account | None = None
    how: Involvement | None = None
    repo: RepoRef | None = None
    kind: ItemKind | None = None
    keyword: str | None = None
    updated_since: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "updated_since", optional_utc(self.updated_since, "search.updated_since")
        )


@dataclass(frozen=True)
class FetchResult:
    """按标识取回的补丁。gone 仅用于确认删除或转移。"""

    patches: tuple[ItemPatch, ...]
    gone: tuple[ItemRef, ...] = ()
    inaccessible: tuple[ItemRef, ...] = ()
    cost: int = 0


@dataclass(frozen=True)
class ItemFilter:
    """仓储查询条件。时间字段创建时归一为 UTC。"""

    repos: frozenset[RepoRef] = frozenset()
    kind: ItemKind | None = None
    states: frozenset[ItemState] = frozenset({ItemState.OPEN})
    scope: ScopeName | None = None
    authors: frozenset[Account] = frozenset()
    closed_since: datetime | None = None
    mergeable_unknown_only: bool = False
    missing_parts: frozenset[Part] = frozenset()
    pending_checks_only: bool = False
    stale_parts: frozenset[Part] = frozenset()
    stale_before: datetime | None = None
    outdated_parts: frozenset[Part] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "closed_since", optional_utc(self.closed_since, "filter.closed_since")
        )
        object.__setattr__(
            self, "stale_before", optional_utc(self.stale_before, "filter.stale_before")
        )


class WorkItemRepository(Protocol):
    """条目缓存与来源成员。forget 只清缓存与索引。"""

    def apply(self, patches: Sequence[ItemPatch]) -> None:
        """原子、幂等；逐块比较 fetched_at，旧数据不覆盖新数据。
        新条目必须带 SUMMARY，否则抛 InvalidInputError。
        LINKS 写入独立有向边表，不要求对端条目已存在。
        FILES 与 CHECKS 归属于头提交：头提交改变后旧块保留，
        但不得覆盖与当前摘要头提交一致的块。"""
        ...

    def get(self, ref: ItemRef, parts: frozenset[Part] | None = None) -> WorkItem | None:
        """parts 为 None 时加载全部已有块；否则仅加载 SUMMARY 与指定块。
        头提交落后于当前摘要的 FILES、CHECKS 按 None 返回，stamps 仍可查到。"""
        ...

    def stamps(self, refs: Sequence[ItemRef]) -> Mapping[ItemRef, Mapping[Part, PartStamp]]: ...

    def forget(self, refs: Sequence[ItemRef]) -> None:
        """仅删除条目缓存与索引，不得删除 UserTracking 等个人数据。"""
        ...

    def query(self, flt: ItemFilter, parts: frozenset[Part] | None = None) -> Sequence[WorkItem]:
        """按块加载和头提交规则与 get 相同。"""
        ...

    def find_open_by_files(
        self,
        repo: RepoRef,
        paths: frozenset[str],
        exclude: ItemRef | None = None,
        limit: int = 5,
    ) -> Sequence[WorkItem]:
        """利用文件路径索引表查询改了相同文件的开放 PR。
        头提交落后于当前摘要的文件索引不参与命中。"""
        ...

    def links_of(self, ref: ItemRef) -> tuple[Link, ...]:
        """返回以 ref 为 source 或 target 的全部有向边。"""
        ...

    def add_to_scope(self, scope: ScopeName, refs: frozenset[ItemRef]) -> None: ...

    def stage_scope_members(self, scope: ScopeName, run_id: str, refs: frozenset[ItemRef]) -> None:
        """全量轮次每批追加暂存成员，避免整包序列化 O(N^2) 写放大。"""
        ...

    def commit_scope_run(self, scope: ScopeName, run_id: str) -> frozenset[ItemRef]:
        """原子地用该 run_id 的暂存成员替换 scope 成员，并清理该来源的全部暂存行。
        返回上一轮在该来源中、本轮已不在成员里的条目，供详情刷新复核。"""
        ...

    def scopes_of(self, ref: ItemRef) -> frozenset[ScopeName]: ...

    def purge_closed(self, before: datetime, keep: frozenset[ItemRef]) -> int: ...

    def purge_stale_files(self, before: datetime, keep: frozenset[ItemRef]) -> int:
        """清理超过保留期且不在 keep 中的文件列表块。"""
        ...


@dataclass(frozen=True)
class SyncState:
    """某一归属键、某一来源的同步断点。时间字段创建时归一为 UTC。"""

    watermark: datetime | None = None
    resume_cursor: str | None = None
    run_id: str | None = None
    run_started_at: datetime | None = None
    last_reconciled_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "watermark", optional_utc(self.watermark, "sync.watermark"))
        object.__setattr__(
            self, "run_started_at", optional_utc(self.run_started_at, "sync.run_started_at")
        )
        object.__setattr__(
            self,
            "last_reconciled_at",
            optional_utc(self.last_reconciled_at, "sync.last_reconciled_at"),
        )


@dataclass(frozen=True)
class SyncStatus:
    """一轮同步的结果。时间字段创建时归一为 UTC。"""

    scope: ScopeName
    last_success_at: datetime | None
    duration: timedelta | None = None
    fetched: int = 0
    progress_total: int | None = None
    cost: int = 0
    search_requests: int = 0
    error_code: str | None = None
    retry_at: datetime | None = None
    running: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "last_success_at", optional_utc(self.last_success_at, "status.last_success_at")
        )
        object.__setattr__(self, "retry_at", optional_utc(self.retry_at, "status.retry_at"))


class SyncStateRepository(Protocol):
    """同步水位和状态按 owner_id 分开保存。"""

    def load(self, owner_id: str, scope: ScopeName) -> SyncState: ...
    def save(self, owner_id: str, scope: ScopeName, state: SyncState) -> None: ...
    def record(self, owner_id: str, status: SyncStatus) -> None: ...
    def statuses(self, owner_id: str) -> Sequence[SyncStatus]: ...


class AgentSessionRepository(Protocol):
    """条目会话绑定与仓库前缀 prompt。forget 不得删除这些个人数据。"""

    def current(self, owner_id: str, ref: ItemRef) -> AgentSession | None:
        """没有当前会话时返回 None。"""
        ...

    def history(self, owner_id: str, ref: ItemRef) -> Sequence[AgentSession]:
        """含当前会话，按最后打开时间从新到旧。"""
        ...

    def save(self, session: AgentSession) -> None:
        """按归属、条目、入口和会话 ID 幂等写入。
        写入当前会话时，同一条目上其余会话改为非当前。"""
        ...

    def prefix_prompt(self, owner_id: str, repo: RepoRef) -> str:
        """没有保存过时返回空字符串。"""
        ...

    def save_prefix_prompt(self, owner_id: str, repo: RepoRef, prompt: str) -> None:
        """按归属和仓库保存一份前缀 prompt。空字符串表示清空。"""
        ...


@dataclass(frozen=True)
class AgentEntry:
    """一个本机编码代理入口。Cursor 编辑器与 CLI 使用不同 id。"""

    id: str
    can_restore: bool
    sends_to_external_model: bool


class LocalAgent(Protocol):
    """检测本机入口，并按会话 ID 创建或恢复。"""

    def installed_entries(self) -> Sequence[AgentEntry]:
        """只返回当前已安装的入口。"""
        ...

    def create(self, entry: str, work_dir: str, name: str, prompt: str) -> str:
        """在已登记工作目录创建会话，返回会话 ID。"""
        ...

    def restore(self, entry: str, session_id: str, work_dir: str, prompt: str) -> None:
        """按 ID 恢复。工具不支持或本机没有该会话时抛出 InvalidInputError。"""
        ...

    def session_exists(self, entry: str, session_id: str, work_dir: str) -> bool:
        """本机是否仍有该会话记录。"""
        ...

    def is_running(self, entry: str, session_id: str) -> bool:
        """该会话是否已有写入方在运行。"""
        ...

    def focus(self, entry: str, session_id: str, work_dir: str) -> None:
        """回到已在运行的会话窗口，不另开第二个写入方。"""
        ...

    def session_record_path(self, entry: str, session_id: str, work_dir: str) -> str:
        """返回该会话本机记录路径，供新工具读取。找不到时仍给出可定位的本机路径。"""
        ...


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


class TrackingRepository(Protocol):
    """个人跟踪状态。forget 条目缓存时不得删除这些记录。"""

    def get(self, owner_id: str, ref: ItemRef) -> UserTracking:
        """没有记录时返回默认值。"""
        ...

    def all(self, owner_id: str) -> Mapping[ItemRef, UserTracking]: ...
    def save(self, tracking: UserTracking) -> None: ...
