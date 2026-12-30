"""个人核心（M1–M3）模块间接口草案 v0。

仅用于评审。F2–F7 实现时拆入 workbench/ 对应的层，之后删除本文件。
约定见 docs/interfaces.md。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum, StrEnum
from typing import Generic, Protocol, TypeVar


class Unknown(Enum):
    UNKNOWN = "unknown"


UNKNOWN = Unknown.UNKNOWN


# ---------- 错误 ----------


class WorkbenchError(Exception): ...


class NotFound(WorkbenchError): ...


class InvalidInput(WorkbenchError): ...


class AuthExpired(WorkbenchError): ...


class ForgeUnavailable(WorkbenchError): ...


class RequestTooLarge(ForgeUnavailable): ...


class RateLimited(WorkbenchError):
    def __init__(self, retry_at: datetime) -> None:
        super().__init__(f"rate limited until {retry_at.isoformat()}")
        self.retry_at = retry_at


# ---------- 值对象 ----------


@dataclass(frozen=True)
class RepoRef:
    forge: str
    owner: str
    name: str


@dataclass(frozen=True)
class ItemRef:
    repo: RepoRef
    number: int


@dataclass(frozen=True)
class Account:
    """按平台和稳定 ID 判等，改名不影响。"""

    forge: str
    id: str
    login: str = field(compare=False)
    is_bot: bool = field(default=False, compare=False)


class ItemKind(StrEnum):
    PULL_REQUEST = "pull_request"
    ISSUE = "issue"


class ItemState(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    MERGED = "merged"


class Mergeable(StrEnum):
    CLEAN = "clean"  # 满足平台合并条件
    CONFLICT = "conflict"
    BEHIND = "behind"
    BLOCKED = "blocked"  # 无冲突，但合并条件未满足


class CheckState(StrEnum):
    NONE = "none"
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"


class ReviewKind(StrEnum):
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    COMMENTED = "commented"
    DISMISSED = "dismissed"


class ActivityKind(StrEnum):
    COMMENT = "comment"
    REVIEW = "review"
    PUSH = "push"
    ASSIGNED = "assigned"
    REVIEW_REQUESTED = "review_requested"
    STATE_CHANGED = "state_changed"


class LinkKind(StrEnum):
    FIXES = "fixes"
    REFERENCES = "references"
    DUPLICATES = "duplicates"


class Turn(StrEnum):
    ME = "me"
    AUTHOR = "author"
    REVIEWER = "reviewer"
    MAINTAINER = "maintainer"
    NOBODY = "nobody"


class ReviewMark(StrEnum):
    PARTIAL = "partial"
    WAITING_AUTHOR = "waiting_author"
    DONE = "done"


# ---------- 分块数据（ForgeGateway 与仓储之间传递） ----------


@dataclass(frozen=True)
class Summary:
    kind: ItemKind
    title: str
    body: str
    url: str
    author: Account | None  # 账号已删除时为 None
    state: ItemState
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    labels: tuple[str, ...] = ()
    assignees: tuple[Account, ...] = ()
    is_draft: bool = False
    head_sha: str | None = None


@dataclass(frozen=True)
class ChangedFile:
    path: str
    additions: int
    deletions: int


@dataclass(frozen=True)
class Files:
    files: tuple[ChangedFile, ...]
    complete: bool = True


@dataclass(frozen=True)
class Checks:
    state: CheckState
    mergeable: Mergeable | Unknown
    failed: tuple[str, ...] = ()
    changed_at: datetime | None = None  # 由仓储在 state 翻转时填写


@dataclass(frozen=True)
class Review:
    author: Account | None
    kind: ReviewKind
    commit_sha: str | None
    submitted_at: datetime


@dataclass(frozen=True)
class Thread:
    id: str
    path: str | None
    resolved: bool
    participants: tuple[Account | None, ...]  # 每条发言一项，首个为发起人
    last_at: datetime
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
    target: Account | None = None  # 被指派或被请求评审的人
    commit_sha: str | None = None  # PUSH 之后的头提交


@dataclass(frozen=True)
class Activities:
    items: tuple[Activity, ...]  # 时间升序
    complete: bool = True


@dataclass(frozen=True)
class Link:
    """source 修复、引用或重复 target。两端的 Links 都包含它。"""

    kind: LinkKind
    source: ItemRef
    target: ItemRef


@dataclass(frozen=True)
class Links:
    items: tuple[Link, ...]


PartData = Summary | Files | Checks | Reviews | Activities | Links
P = TypeVar("P", bound=PartData)
T = TypeVar("T")


class Part(StrEnum):
    SUMMARY = "summary"
    FILES = "files"
    CHECKS = "checks"
    REVIEWS = "reviews"
    ACTIVITIES = "activities"
    LINKS = "links"


@dataclass(frozen=True)
class Fetched(Generic[P]):
    data: P
    fetched_at: datetime
    head_sha: str | None = None


@dataclass(frozen=True)
class PartStamp:
    fetched_at: datetime
    head_sha: str | None = None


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


# ---------- 领域对象（只列跨模块使用的成员） ----------


@dataclass(frozen=True)
class Viewer:
    """本机使用者的视角。owner_id 是个人数据的归属键。"""

    owner_id: str
    me: Account
    aliases: tuple[Account, ...] = ()
    watched_paths: Mapping[RepoRef, tuple[str, ...]] = field(default_factory=dict)
    keywords: Mapping[RepoRef, tuple[str, ...]] = field(default_factory=dict)

    def owns(self, account: Account | None) -> bool:
        raise NotImplementedError

    def matched_paths(self, repo: RepoRef, files: Files) -> tuple[ChangedFile, ...]:
        raise NotImplementedError


@dataclass(frozen=True)
class RepoPolicy:
    ci_trigger: str | None = None
    require_up_to_date: bool = False
    maintainer_labels: frozenset[str] = frozenset()
    bot_logins: frozenset[str] = frozenset()
    stale_review_after: timedelta = timedelta(days=5)
    ignored_paths: tuple[str, ...] = ()  # 不参与「改同一文件」判断
    issue_types: Mapping[str, IssueType] = field(default_factory=dict)


class RepositoryCatalog(Protocol):
    """由配置构建。未配置的仓库返回默认 RepoPolicy。"""

    def repos(self) -> Sequence[RepoRef]: ...
    def policy(self, repo: RepoRef) -> RepoPolicy: ...


@dataclass(frozen=True)
class Reason:
    code: str  # 稳定标识，如 "conflict"、"mentioned"
    params: Mapping[str, str] = field(default_factory=dict)  # 文案由入口层渲染
    evidence_url: str | None = None


@dataclass(frozen=True)
class Blocker:
    reason: Reason
    turn: Turn
    since: datetime


@dataclass(frozen=True)
class WorkItem(ABC):
    """各块为 None 表示尚未获取。"""

    ref: ItemRef
    summary: Summary
    activities: Activities | None = None
    links: Links | None = None

    @property
    @abstractmethod
    def kind(self) -> ItemKind: ...

    def involves(self, viewer: Viewer) -> bool:
        raise NotImplementedError

    def mentions(self, viewer: Viewer) -> Activity | None:
        """最近一次 @ 我的活动；正文提及也折算为一条。"""
        raise NotImplementedError

    def last_human_activity(self, policy: RepoPolicy) -> Activity | None:
        raise NotImplementedError


class IssueType(StrEnum):
    BUG = "bug"
    DESIGN = "design"
    FEATURE = "feature"
    TRACKING = "tracking"
    OTHER = "other"


@dataclass(frozen=True)
class Issue(WorkItem):
    @property
    def kind(self) -> ItemKind:
        return ItemKind.ISSUE

    def classify(self, policy: RepoPolicy) -> IssueType:
        raise NotImplementedError


@dataclass(frozen=True)
class PullRequest(WorkItem):
    files: Files | None = None
    checks: Checks | None = None
    reviews: Reviews | None = None

    @property
    def kind(self) -> ItemKind:
        return ItemKind.PULL_REQUEST

    def blockers(
        self,
        viewer: Viewer,
        policy: RepoPolicy,
        rules: Sequence[BlockerRule],
        now: datetime,
    ) -> tuple[Blocker, ...]:
        """按 rules 的顺序返回命中项，至少一条。"""
        raise NotImplementedError

    def reviews_by(self, viewer: Viewer) -> tuple[Review, ...]:
        raise NotImplementedError


class BlockerRule(Protocol):
    def evaluate(
        self, pr: PullRequest, viewer: Viewer, policy: RepoPolicy, now: datetime
    ) -> Blocker | None: ...


@dataclass(frozen=True)
class RelevanceContext:
    my_items: frozenset[ItemRef]
    my_open_files: Mapping[RepoRef, frozenset[str]]
    followed: frozenset[ItemRef]
    policy: RepoPolicy


class RelevanceSignal(Protocol):
    def match(
        self, item: WorkItem, viewer: Viewer, ctx: RelevanceContext
    ) -> Reason | None: ...


# ---------- 个人状态 ----------


@dataclass(frozen=True)
class Snooze:
    until: datetime | None  # None 表示等到有新动静
    since: datetime


@dataclass(frozen=True)
class UserTracking:
    owner_id: str
    ref: ItemRef
    seen_at: datetime | None = None
    snooze: Snooze | None = None
    dismissed_at: datetime | None = None
    followed: bool = False
    review_mark: ReviewMark | None = None
    marked_sha: str | None = None
    marked_at: datetime | None = None
    false_positives: tuple[str, ...] = ()  # 被标为「无关」的信号代码

    # 状态变更方法返回新实例，由 B1 实现。
    def is_visible(self, item: WorkItem, viewer: Viewer, now: datetime) -> bool:
        raise NotImplementedError


@dataclass(frozen=True)
class ReviewProgress:
    status: str
    my_turn: bool
    since: datetime
    last_reviewed_sha: str | None = None
    matched_files: tuple[ChangedFile, ...] = ()

    @classmethod
    def of(
        cls, pr: PullRequest, viewer: Viewer, tracking: UserTracking, now: datetime
    ) -> ReviewProgress | None:
        """不在队列中时返回 None。"""
        raise NotImplementedError


# ---------- 基础设施接口 ----------


class Clock(Protocol):
    def now(self) -> datetime: ...


@dataclass(frozen=True)
class Batch(Generic[T]):
    items: tuple[T, ...]
    next_cursor: str | None  # None 表示已到末尾
    cost: int = 0


class ForgeGateway(Protocol):
    def current_account(self) -> Account: ...

    def authored(
        self, kind: ItemKind, closed_since: datetime | None, cursor: str | None
    ) -> Batch[ItemPatch]:
        """closed_since 为 None 时列出开放条目，否则列出该时刻后关闭或合并的条目。"""
        ...

    def search(self, query: SearchQuery, cursor: str | None) -> Batch[ItemPatch]:
        """只搜索开放条目。"""
        ...

    def updated_in_repo(
        self, repo: RepoRef, kind: ItemKind, since: datetime | None, cursor: str | None
    ) -> Batch[ItemPatch]:
        """按更新时间倒序。since 为 None 时只列开放条目，否则也含之后关闭的条目。"""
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
    involves: Account | None = None
    how: frozenset[Involvement] = frozenset()  # 空表示全部
    repo: RepoRef | None = None
    kind: ItemKind | None = None
    keyword: str | None = None
    updated_since: datetime | None = None


@dataclass(frozen=True)
class FetchResult:
    patches: tuple[ItemPatch, ...]
    missing: tuple[ItemRef, ...] = ()  # 已删除、转移或无权访问
    cost: int = 0


@dataclass(frozen=True)
class ItemFilter:
    repos: frozenset[RepoRef] = frozenset()  # 空表示不限
    kind: ItemKind | None = None
    states: frozenset[ItemState] = frozenset({ItemState.OPEN})
    scope: str | None = None
    author: Account | None = None
    closed_since: datetime | None = None


class WorkItemRepository(Protocol):
    def apply(self, patches: Sequence[ItemPatch]) -> None:
        """原子、幂等；逐块比较 fetched_at，旧数据不覆盖新数据。
        新条目必须带 SUMMARY，否则抛 InvalidInput。"""
        ...

    def get(self, ref: ItemRef) -> WorkItem | None: ...
    def stamps(
        self, refs: Sequence[ItemRef]
    ) -> Mapping[ItemRef, Mapping[Part, PartStamp]]: ...
    def forget(self, refs: Sequence[ItemRef]) -> None: ...
    def query(self, flt: ItemFilter) -> Sequence[WorkItem]: ...
    def set_scope(self, scope: str, refs: frozenset[ItemRef]) -> None: ...
    def add_to_scope(self, scope: str, refs: frozenset[ItemRef]) -> None: ...
    def scopes_of(self, ref: ItemRef) -> frozenset[str]: ...
    def purge_closed(self, before: datetime, keep: frozenset[ItemRef]) -> int: ...


class TrackingRepository(Protocol):
    def get(self, owner_id: str, ref: ItemRef) -> UserTracking:
        """没有记录时返回默认值。"""
        ...

    def all(self, owner_id: str) -> Mapping[ItemRef, UserTracking]: ...
    def save(self, tracking: UserTracking) -> None: ...


# ---------- 同步 ----------


@dataclass(frozen=True)
class SyncState:
    watermark: datetime | None = None
    resume_cursor: str | None = None
    run_started_at: datetime | None = None
    last_reconciled_at: datetime | None = None
    seen_in_run: frozenset[ItemRef] = frozenset()  # 全量轮次续传时保留已见成员


@dataclass(frozen=True)
class SyncStatus:
    scope: str
    last_success_at: datetime | None
    duration: timedelta | None = None
    fetched: int = 0
    cost: int = 0
    error_code: str | None = None
    running: bool = False


class UsageLog(Protocol):
    def record_visit(self, at: datetime) -> None: ...
    def record_sync(self, status: SyncStatus) -> None: ...
    def record_lag(self, scope: str, lag: timedelta) -> None: ...
    def record_shown(self, ref: ItemRef, group: InboxGroup, at: datetime) -> None: ...
    def export(self) -> str: ...


class SyncStateRepository(Protocol):
    def load(self, scope: str) -> SyncState: ...
    def save(self, scope: str, state: SyncState) -> None: ...
    def record(self, status: SyncStatus) -> None: ...
    def statuses(self) -> Sequence[SyncStatus]: ...


@dataclass(frozen=True)
class ScopeBatch:
    batch: Batch[ItemPatch]
    members: frozenset[ItemRef]  # 本批应归入该来源的条目
    missing: tuple[ItemRef, ...] = ()


class SyncScope(Protocol):
    """需要读缓存的实现通过构造函数接收仓储。"""

    @property
    def name(self) -> str: ...
    @property
    def interval(self) -> timedelta: ...
    @property
    def enumerates_all(self) -> bool:
        """为 True 时，一轮结束后用结果整体替换成员。"""
        ...

    def next_batch(
        self, gateway: ForgeGateway, since: datetime | None, cursor: str | None
    ) -> ScopeBatch: ...


# ---------- 应用服务（供页面和命令行使用） ----------


@dataclass(frozen=True)
class ItemCard:
    ref: ItemRef
    kind: ItemKind
    title: str
    url: str
    status: str  # 稳定状态码
    turn: Turn
    reasons: tuple[Reason, ...]
    since: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ReviewRow:
    card: ItemCard
    matched_files: tuple[ChangedFile, ...]
    files_complete: bool
    checks: CheckState | None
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
class Diagnosis:
    ref: ItemRef
    found: bool
    scopes: frozenset[str]
    matched: tuple[Reason, ...]
    excluded_by: tuple[Reason, ...]


class HandoffKind(StrEnum):
    PUSH_MY_PR = "push_my_pr"
    REVIEW_PR = "review_pr"


class SessionService(Protocol):
    def current_viewer(self) -> Viewer: ...


class MyPullRequestsService(Protocol):
    def list(self, viewer: Viewer) -> Sequence[ItemCard]: ...


class ReviewService(Protocol):
    def queue(
        self, viewer: Viewer, only_mine: bool = True, include_drafts: bool = False
    ) -> Sequence[ReviewRow]: ...


class InboxService(Protocol):
    def inbox(self, viewer: Viewer) -> Sequence[InboxEntry]: ...


class DetailService(Protocol):
    def detail(self, viewer: Viewer, ref: ItemRef) -> WorkItem: ...
    def related(self, viewer: Viewer, ref: ItemRef) -> Sequence[Relation]: ...


class DiagnosisService(Protocol):
    def diagnose(self, viewer: Viewer, url: str) -> Diagnosis: ...


class HandoffService(Protocol):
    def render(self, viewer: Viewer, ref: ItemRef, kind: HandoffKind) -> str: ...


class TrackingService(Protocol):
    """每个修改都返回修改前的状态，供撤销使用。"""

    def mark_seen(self, viewer: Viewer, ref: ItemRef) -> UserTracking: ...
    def snooze(
        self, viewer: Viewer, ref: ItemRef, until: datetime | None
    ) -> UserTracking: ...
    def dismiss(
        self, viewer: Viewer, ref: ItemRef, irrelevant: bool = False
    ) -> UserTracking: ...
    def follow(self, viewer: Viewer, ref: ItemRef, on: bool) -> UserTracking: ...
    def mark_review(
        self, viewer: Viewer, ref: ItemRef, mark: ReviewMark
    ) -> UserTracking: ...
    def restore(self, viewer: Viewer, previous: UserTracking) -> None:
        """previous.owner_id 与 viewer 不符时抛 InvalidInput。"""
        ...


class SyncService(Protocol):
    def request_run(self, scope: str | None = None) -> bool:
        """非阻塞；已在运行时返回 False。"""
        ...

    def status(self) -> Sequence[SyncStatus]: ...


# ---------- 页面挂载 ----------


class Page(ABC):
    path: str
    title_key: str
    order: int

    @abstractmethod
    def router(self) -> object:
        """实现时收窄为 fastapi.APIRouter。"""
