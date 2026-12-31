"""系统时钟。返回带时区的 UTC。"""

from datetime import UTC, datetime


class UtcClock:
    """读取系统时钟并返回 UTC。"""

    def now(self) -> datetime:
        return datetime.now(UTC)
