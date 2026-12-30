"""Page 挂载约定。"""

from __future__ import annotations

from fastapi import APIRouter

from dev_workbench.pages.base import Page


class _SamplePage(Page):
    path = "/sample"
    title_key = "sample.title"
    order = 1
    required_capability = None

    def router(self) -> APIRouter:
        return APIRouter()


def test_page_declares_mount_fields() -> None:
    page = _SamplePage()
    assert page.path == "/sample"
    assert page.title_key == "sample.title"
    assert page.required_capability is None
    assert isinstance(page.router(), APIRouter)
