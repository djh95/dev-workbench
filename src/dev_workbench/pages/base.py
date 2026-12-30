"""页面挂载约定。每个功能页面声明路径、标题、顺序和所需能力。"""

from __future__ import annotations

from abc import ABC, abstractmethod

from fastapi import APIRouter


class Page(ABC):
    path: str
    title_key: str
    order: int
    required_capability: str | None = None

    @abstractmethod
    def router(self) -> APIRouter:
        """返回本页路由。页面包之间不互相导入。"""
