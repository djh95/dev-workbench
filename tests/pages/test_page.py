"""Page 挂载约定。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.testclient import TestClient

from dev_workbench.app import create_app
from dev_workbench.pages.base import Page


class _SamplePage(Page):
    path = "/sample"
    title_key = "sample.title"
    order = 1
    required_capability = None

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/")
        def sample() -> dict[str, str]:
            return {"page": "sample"}

        return router


def test_page_declares_mount_fields() -> None:
    page = _SamplePage()
    assert page.path == "/sample"
    assert page.title_key == "sample.title"
    assert page.required_capability is None
    assert isinstance(page.router(), APIRouter)


def test_create_app_mounts_page_router(tmp_path: Path) -> None:
    app = create_app(tmp_path, pages=(_SamplePage(),))
    client = TestClient(app, base_url="http://127.0.0.1")
    code = app.state.issue_login_code()
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303
    response = client.get("/sample/")
    assert response.status_code == 200
    assert response.json() == {"page": "sample"}
