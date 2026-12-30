"""个人核心（M1–M3）模块间接口草案 v0。

仅用于评审。各任务落地某一段后，在同一次改动里把这一段换成从 dev_workbench 导入，
草案只保留尚未落地的部分；全部落地后删除本文件。
约定见 docs/interfaces.md。
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import Protocol

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]*$")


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


_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


class Unknown(Enum):
    UNKNOWN = "unknown"


UNKNOWN = Unknown.UNKNOWN


# ---------- 错误 ----------


class WorkbenchError(Exception): ...


class NotFoundError(WorkbenchError): ...


class InvalidInputError(WorkbenchError): ...


class AuthExpiredError(WorkbenchError): ...


class ForgeUnavailableError(WorkbenchError): ...


class RequestTooLargeError(ForgeUnavailableError): ...


class CursorExpiredError(WorkbenchError):
    """分页游标过期或失效，同步器应清除断点并重启本轮。"""


class RateLimitedError(WorkbenchError):
    def __init__(self, retry_at: datetime) -> None:
        retry_at = _require_utc(retry_at, "retry_at")
        super().__init__(f"rate limited until {retry_at.isoformat()}")
        self.retry_at = retry_at


# ---------- 值对象 ----------


class ItemKind(StrEnum):
    PULL_REQUEST = "pull_request"
    ISSUE = "issue"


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
    """包含 kind 以兼容 PR/MR 与 Issue 编号独立的平台（如 GitLab）。"""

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


class ReviewStatus(StrEnum):
    CLOSED = "closed"
    IGNORED = "ignored"
    UNREVIEWED = "unreviewed"
    NEEDS_REREVIEW = "needs_rereview"
    NEW_REPLY = "new_reply"
    APPROVED = "approved"
    WAITING_AUTHOR = "waiting_author"
    DONE = "done"
    PARTIAL = "partial"


@dataclass(frozen=True)
class Mention:
    """一次 @ 我的证据（可能来自正文、评论、评审或线程回复）。"""

    at: datetime
    url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", _require_utc(self.at, "mention.at"))


@dataclass(frozen=True)
class UndoToken:
    """服务端颁发的短期撤销令牌，供无状态 HTTP 请求撤销操作。"""

    value: str


# ---------- 分块数据（ForgeGateway 与仓储之间传递） ----------


@dataclass(frozen=True)
class Summary:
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
    head_sha: CommitSha | None = None
    head_committed_at: datetime | None = None  # 头提交推送时间；平台未给时回退到提交时间
    is_private: bool | Unknown = UNKNOWN  # 未知按私有处理

    def __post_init__(self) -> None:
        object.__setattr__(self, "created_at", _require_utc(self.created_at, "summary.created_at"))
        object.__setattr__(self, "updated_at", _require_utc(self.updated_at, "summary.updated_at"))
        object.__setattr__(self, "closed_at", _optional_utc(self.closed_at, "summary.closed_at"))
        object.__setattr__(
            self,
            "head_committed_at",
            _optional_utc(self.head_committed_at, "summary.head_committed_at"),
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
    total_count: int | None = None  # 平台报告的总变更文件数，用于判断大范围重构


@dataclass(frozen=True)
class FailedCheck:
    name: str
    url: str | None = None


@dataclass(frozen=True)
class Checks:
    state: CheckState
    mergeable: Mergeable | Unknown
    failed: tuple[FailedCheck, ...] = ()
    last_terminal_state: CheckState | None = None  # 最近一次 PASSED 或 FAILED
    terminal_changed_at: datetime | None = None  # PASSED <-> FAILED 翻转时刻

    def __post_init__(self) -> None:
        if self.last_terminal_state not in {None, CheckState.PASSED, CheckState.FAILED}:
            raise InvalidInputError("last_terminal_state must be PASSED, FAILED or None")
        object.__setattr__(
            self,
            "terminal_changed_at",
            _optional_utc(self.terminal_changed_at, "checks.terminal_changed_at"),
        )

    def with_previous(self, previous: Checks | None, at: datetime) -> Checks:
        """由领域层维护终态翻转，跨中间 PENDING 也不漏报。

        由应用层（SyncService）在写入仓储前读取已有 Checks 并调用本方法。
        """
        _require_utc(at, "checks.with_previous.at")
        raise NotImplementedError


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
            self, "submitted_at", _require_utc(self.submitted_at, "review.submitted_at")
        )


@dataclass(frozen=True)
class ThreadComment:
    author: Account | None
    at: datetime
    body: str = ""
    url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", _require_utc(self.at, "thread_comment.at"))


@dataclass(frozen=True)
class Thread:
    id: str
    path: str | None
    resolved: bool
    comments: tuple[ThreadComment, ...]  # 时间升序，首条为发起人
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
    commit_sha: CommitSha | None = None  # PUSH 之后的头提交

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", _require_utc(self.at, "activity.at"))


@dataclass(frozen=True)
class Activities:
    items: tuple[Activity, ...]  # 时间升序
    complete: bool = True


@dataclass(frozen=True)
class Link:
    """有向关联边：source 修复、引用或重复 target。

    仓储以独立边表保存，按 source 或 target 双向查询，不要求对端条目已存在缓存中。
    """

    kind: LinkKind
    source: ItemRef
    target: ItemRef


@dataclass(frozen=True)
class Links:
    items: tuple[Link, ...]


type PartData = Summary | Files | Checks | Reviews | Activities | Links


class Part(StrEnum):
    SUMMARY = "summary"
    FILES = "files"
    CHECKS = "checks"
    REVIEWS = "reviews"
    ACTIVITIES = "activities"
    LINKS = "links"


@dataclass(frozen=True)
class Fetched[T: PartData]:
    data: T
    fetched_at: datetime
    head_sha: CommitSha | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fetched_at", _require_utc(self.fetched_at, "fetched_at"))


@dataclass(frozen=True)
class PartStamp:
    fetched_at: datetime
    head_sha: CommitSha | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fetched_at", _require_utc(self.fetched_at, "fetched_at"))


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


def _no_paths() -> Mapping[RepoRef, tuple[str, ...]]:
    return MappingProxyType({})


@dataclass(frozen=True)
class Viewer:
    """本机使用者的跨仓库视角。owner_id 是个人数据的归属键。"""

    owner_id: str
    me: Account
    aliases: tuple[Account, ...] = ()
    watched_paths: Mapping[RepoRef, tuple[str, ...]] = field(default_factory=_no_paths)
    keywords: Mapping[RepoRef, tuple[str, ...]] = field(default_factory=_no_paths)

    def __post_init__(self) -> None:
        object.__setattr__(self, "watched_paths", _freeze_map(self.watched_paths))
        object.__setattr__(self, "keywords", _freeze_map(self.keywords))

    @property
    def all_accounts(self) -> frozenset[Account]:
        return frozenset((self.me, *self.aliases))

    def owns(self, account: Account | None) -> bool:
        raise NotImplementedError

    def matched_paths(self, repo: RepoRef, files: Files) -> tuple[ChangedFile, ...]:
        raise NotImplementedError


def _no_issue_types() -> Mapping[str, IssueType]:
    return MappingProxyType({})


@dataclass(frozen=True)
class RepoPolicy:
    ci_trigger_command: str | None = None  # 例如 "/ci run"（头提交后的人类评论）
    ci_prompt_pattern: str | None = None  # 可选：机器人提示需要触发 CI 的匹配文本
    require_up_to_date: bool = False
    maintainer_labels: frozenset[str] = frozenset()  # 命中表示等待维护者处理
    bot_logins: frozenset[str] = frozenset()
    stale_review_after: timedelta = timedelta(days=5)
    large_change_files: int = 50  # 超过该文件数在检视队列单独折叠
    ignored_paths: tuple[str, ...] = ()  # 不参与「改同一文件」判断
    issue_types: Mapping[str, IssueType] = field(default_factory=_no_issue_types)

    def __post_init__(self) -> None:
        object.__setattr__(self, "issue_types", _freeze_map(self.issue_types))

    def is_bot(self, account: Account | None) -> bool:
        raise NotImplementedError


class RepositoryCatalog(Protocol):
    """由配置构建。未配置的仓库返回默认 RepoPolicy。"""

    def repos(self) -> Sequence[RepoRef]: ...
    def policy(self, repo: RepoRef) -> RepoPolicy: ...


def _no_params() -> Mapping[str, str | int]:
    return MappingProxyType({})


@dataclass(frozen=True)
class Reason:
    code: str  # 稳定标识，如 "conflict"、"mentioned"
    params: Mapping[str, str | int] = field(
        default_factory=_no_params
    )  # 数值交给入口层按语言格式化
    evidence_url: str | None = None  # 平台未提供依据链接时为 None

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", _freeze_map(self.params))


@dataclass(frozen=True)
class Blocker:
    reason: Reason
    turn: Turn
    since: datetime  # 该原因依据事件的时间，取法见 my-prs 规格的「停留天数」

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", _require_utc(self.since, "blocker.since"))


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

    def last_mention(self, viewer: Viewer, policy: RepoPolicy) -> Mention | None:
        """最近一次人类 @ 我的位置（含正文、评论、评审和线程回复）。"""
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


class Clock(Protocol):
    def now(self) -> datetime:
        """必须返回带时区的 UTC。"""
        ...


@dataclass(frozen=True)
class Batch[T]:
    items: tuple[T, ...]
    next_cursor: str | None  # None 表示已到末尾
    total_count: int | None = None  # 平台可提供时填写，用于进度显示
    cost: int = 0  # 主限流消耗（GraphQL 点数或 REST 次数）；搜索消耗的点数计入此处
    search_requests: int = 0  # 本批实际发出的搜索请求次数，含重试；非搜索调用为 0


class ForgeGateway(Protocol):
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
    involves: Account | None = None
    how: Involvement | None = None  # 单种参与方式；需要多种时由调用方拆分查询
    repo: RepoRef | None = None
    kind: ItemKind | None = None
    keyword: str | None = None
    updated_since: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "updated_since", _optional_utc(self.updated_since, "search.updated_since")
        )


class ScopeName(StrEnum):
    """同步范围的稳定标识，用于过滤、状态、诊断和命令行输出。"""

    AUTHORED = "authored"  # 我创建的
    INVOLVING_ME = "involving_me"  # 涉及我的
    REFERENCES = "references"  # 引用
    PATH_SCAN = "path_scan"  # 路径扫描
    KEYWORDS = "keywords"  # 关注动态
    DETAIL_REFRESH = "detail_refresh"  # 详情刷新
    COMMUNITY = "community"  # 社区范围（M5）


@dataclass(frozen=True)
class FetchResult:
    patches: tuple[ItemPatch, ...]
    gone: tuple[ItemRef, ...] = ()  # 确认已删除或转移；仅凭平台未找到不能归入此处
    inaccessible: tuple[ItemRef, ...] = ()  # 无权访问或无法确认；保留缓存并告警，不得 forget
    cost: int = 0  # 主限流消耗


@dataclass(frozen=True)
class ItemFilter:
    repos: frozenset[RepoRef] = frozenset()  # 空表示不限
    kind: ItemKind | None = None
    states: frozenset[ItemState] = frozenset({ItemState.OPEN})
    scope: ScopeName | None = None
    authors: frozenset[Account] = frozenset()  # 空表示不限，支持 me + aliases
    closed_since: datetime | None = None
    mergeable_unknown_only: bool = False
    missing_parts: frozenset[Part] = frozenset()
    pending_checks_only: bool = False
    stale_parts: frozenset[Part] = frozenset()  # 与 stale_before 一起使用；空表示不按过期筛
    stale_before: datetime | None = None  # stale_parts 中任一块的 fetched_at 早于此则入选
    outdated_parts: frozenset[Part] = frozenset()  # 摘要 updated_at 晚于该块 fetched_at 则入选

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "closed_since", _optional_utc(self.closed_since, "filter.closed_since")
        )
        object.__setattr__(
            self, "stale_before", _optional_utc(self.stale_before, "filter.stale_before")
        )


class WorkItemRepository(Protocol):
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
    run_id: str | None = None  # 全量轮次暂存成员标识
    run_started_at: datetime | None = None
    last_reconciled_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "watermark", _optional_utc(self.watermark, "sync.watermark"))
        object.__setattr__(
            self, "run_started_at", _optional_utc(self.run_started_at, "sync.run_started_at")
        )
        object.__setattr__(
            self,
            "last_reconciled_at",
            _optional_utc(self.last_reconciled_at, "sync.last_reconciled_at"),
        )


@dataclass(frozen=True)
class SyncStatus:
    scope: ScopeName
    last_success_at: datetime | None
    duration: timedelta | None = None
    fetched: int = 0
    progress_total: int | None = None  # 平台可提供时填写；None 表示未知
    cost: int = 0  # 主限流消耗
    search_requests: int = 0  # 搜索请求次数，有单独的每分钟限额
    error_code: str | None = None  # 成功时为 None
    retry_at: datetime | None = None
    running: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "last_success_at", _optional_utc(self.last_success_at, "status.last_success_at")
        )
        object.__setattr__(self, "retry_at", _optional_utc(self.retry_at, "status.retry_at"))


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


class SyncStateRepository(Protocol):
    def load(self, owner_id: str, scope: ScopeName) -> SyncState: ...
    def save(self, owner_id: str, scope: ScopeName, state: SyncState) -> None: ...
    def record(self, owner_id: str, status: SyncStatus) -> None: ...
    def statuses(self, owner_id: str) -> Sequence[SyncStatus]: ...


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
