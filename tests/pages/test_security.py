"""本地网页的 Host、登录和 CSRF。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dev_workbench.app import create_app
from dev_workbench.pages.urls import https_url


def _app(tmp_path: Path) -> FastAPI:
    app = create_app(tmp_path)

    @app.post("/session/ping")
    def ping() -> dict[str, str]:
        return {"status": "ok"}

    return app


def _client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1")


def _login(client: TestClient, app: FastAPI) -> None:
    code = app.state.issue_login_code()
    response = client.get(f"/login?code={code}", follow_redirects=False)
    assert response.status_code == 303
    assert "dw_session" in response.cookies


def test_rejects_unknown_host(tmp_path: Path) -> None:
    client = _client(_app(tmp_path))
    response = client.get("/", headers={"host": "evil.example"})
    assert response.status_code == 400


def test_unauthenticated_page_asks_to_open(tmp_path: Path) -> None:
    client = _client(_app(tmp_path))
    response = client.get("/")
    assert response.status_code == 401
    assert "dev-workbench open" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_login_code_is_one_time_and_sets_strict_cookie(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = _client(app)
    code = app.state.issue_login_code()
    first = client.get(f"/login?code={code}", follow_redirects=False)
    cookie = first.headers["set-cookie"]
    assert first.status_code == 303
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    second = client.get(f"/login?code={code}", follow_redirects=False)
    assert second.status_code == 401


def test_login_keeps_same_site_next(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = _client(app)
    code = app.state.issue_login_code()
    response = client.get(
        "/login", params={"code": code, "next": "/my-prs"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/my-prs"


@pytest.mark.parametrize(
    "next_value",
    [
        "/\\evil.example",
        "//evil.example",
        "https://evil.example",
        "\\evil.example",
        "/\\\\evil.example",
    ],
)
def test_login_rejects_offsite_next(tmp_path: Path, next_value: str) -> None:
    app = _app(tmp_path)
    client = _client(app)
    code = app.state.issue_login_code()
    response = client.get(
        "/login", params={"code": code, "next": next_value}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_login_rejects_non_get(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = _client(app)
    code = app.state.issue_login_code()
    response = client.post(f"/login?code={code}", follow_redirects=False)
    assert response.status_code == 405
    retry = client.get(f"/login?code={code}", follow_redirects=False)
    assert retry.status_code == 303


def test_post_without_csrf_is_rejected(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = _client(app)
    _login(client, app)
    response = client.post("/session/ping", headers={"origin": "http://127.0.0.1"})
    assert response.status_code == 403


def test_post_with_csrf_and_origin_succeeds(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = _client(app)
    _login(client, app)
    home = client.get("/")
    token = home.text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
    response = client.post(
        "/session/ping",
        headers={"origin": "http://127.0.0.1", "x-csrf-token": token},
    )
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_https_url_rejects_other_schemes() -> None:
    assert https_url("https://example.com/a") == "https://example.com/a"
    assert https_url("http://example.com/a") is None
    assert https_url("javascript:alert(1)") is None
