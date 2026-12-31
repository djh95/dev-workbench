"""领域与跨模块错误。平台异常不得穿过这一层。"""

from __future__ import annotations

from datetime import UTC, datetime


class WorkbenchError(Exception):
    """工作台稳定错误的基类。"""


class NotFoundError(WorkbenchError):
    """按标识取单个对象时不存在。"""


class InvalidInputError(WorkbenchError):
    """调用方给出的值不满足不变量。"""


class AuthExpiredError(WorkbenchError):
    """平台认证已失效。"""


class ForgeUnavailableError(WorkbenchError):
    """代码平台暂时不可用。"""


class RequestTooLargeError(ForgeUnavailableError):
    """单次请求超过平台上限。"""


class CursorExpiredError(WorkbenchError):
    """分页游标过期或失效，同步器应清除断点并重启本轮。"""


class RateLimitedError(WorkbenchError):
    """触及平台限流。"""

    def __init__(self, retry_at: datetime) -> None:
        if retry_at.tzinfo is None or retry_at.tzinfo.utcoffset(retry_at) is None:
            raise InvalidInputError("retry_at must be timezone-aware UTC")
        retry_at = retry_at.astimezone(UTC)
        super().__init__(f"rate limited until {retry_at.isoformat()}")
        self.retry_at = retry_at
