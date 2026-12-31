"""领域枚举。未知取值用 Unknown，不用 None。"""

from __future__ import annotations

from enum import Enum, StrEnum


class Unknown(Enum):
    UNKNOWN = "unknown"


UNKNOWN = Unknown.UNKNOWN


class ItemKind(StrEnum):
    PULL_REQUEST = "pull_request"
    ISSUE = "issue"


class ItemState(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    MERGED = "merged"


class Mergeable(StrEnum):
    CLEAN = "clean"
    CONFLICT = "conflict"
    BEHIND = "behind"
    BLOCKED = "blocked"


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


class IssueType(StrEnum):
    BUG = "bug"
    DESIGN = "design"
    FEATURE = "feature"
    TRACKING = "tracking"
    OTHER = "other"


class Part(StrEnum):
    SUMMARY = "summary"
    FILES = "files"
    CHECKS = "checks"
    REVIEWS = "reviews"
    ACTIVITIES = "activities"
    LINKS = "links"


class ScopeName(StrEnum):
    """同步范围的稳定标识，用于过滤、状态、诊断和命令行输出。"""

    AUTHORED = "authored"
    INVOLVING_ME = "involving_me"
    REFERENCES = "references"
    PATH_SCAN = "path_scan"
    KEYWORDS = "keywords"
    DETAIL_REFRESH = "detail_refresh"
    COMMUNITY = "community"
