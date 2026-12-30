"""外部链接只允许 https。"""

from __future__ import annotations

from urllib.parse import urlparse


def https_url(value: str) -> str | None:
    """合法 https 链接原样返回，否则视为不可用。"""
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return value
