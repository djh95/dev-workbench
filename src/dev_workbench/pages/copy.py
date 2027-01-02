"""按页面包集中的界面文案。M1 先提供中文。"""

from __future__ import annotations

LAYOUT_COPY: dict[str, str] = {
    "layout.brand": "研发工作台",
    "layout.sync.title": "同步状态",
    "layout.sync.empty": "尚未同步。",
    "layout.sync.refresh": "刷新",
    "layout.sync.running": "进行中",
    "layout.sync.last": "上次成功",
    "layout.sync.retry": "限流重试",
}

LOGIN_COPY: dict[str, str] = {
    "login.required.title": "需要登录",
    "login.required.body": "会话无效或尚未登录。请在本机执行下面的命令后重新打开页面。",
    "login.required.command": "dev-workbench open",
}


def text(table: dict[str, str], key: str) -> str:
    """按键取文案。缺键时直接失败，避免页面露出键名。"""
    return table[key]
