"""本地网页的 Host、登录会话和 CSRF 校验。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import RequestResponseEndpoint

from dev_workbench.pages.copy import LAYOUT_COPY, LOGIN_COPY, text

SESSION_COOKIE = "dw_session"
CSRF_HEADER = "x-csrf-token"
LOGIN_PATH = "/login"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "components" / "templates"))


class LoginCodes:
    """一次性登录码。兑换成功后立即失效。"""

    def __init__(self, store_dir: Path) -> None:
        self._store_dir = store_dir
        self._lock = threading.Lock()

    def issue(self) -> str:
        code = secrets.token_urlsafe(24)
        with self._lock:
            (self._store_dir / code).write_text("", encoding="utf-8")
        return code

    def consume(self, code: str) -> bool:
        with self._lock:
            if not code or "/" in code or "\\" in code or code in {".", ".."}:
                return False
            path = self._store_dir / code
            if not path.is_file():
                return False
            path.unlink()
            return True


def attach_guard(
    app: FastAPI,
    *,
    signing_key: bytes,
    login_codes: LoginCodes,
    allowed_hosts: frozenset[str],
) -> None:
    """拒绝非法 Host、未登录访问和缺少 CSRF 的改状态请求。"""

    @app.middleware("http")
    async def guard(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if not _host_allowed(request.headers.get("host", ""), allowed_hosts):
            return Response("invalid host", status_code=400)
        if request.url.path == LOGIN_PATH:
            if request.method != "GET":
                return Response("method not allowed", status_code=405)
            return _exchange_login_code(request, login_codes, signing_key)
        session = _read_session(request, signing_key)
        if session is None:
            return _login_required(request)
        request.state.session = session
        request.state.csrf_token = session
        if request.method not in SAFE_METHODS and not _csrf_ok(request, session):
            return Response("csrf rejected", status_code=403)
        response = await call_next(request)
        _apply_browser_headers(response)
        return response


def _safe_next_path(target: str) -> str:
    """只允许本站相对路径；会离开本站的写法回到首页。"""

    if "\\" in target or "://" in target:
        return "/"
    if not target.startswith("/") or target.startswith("//"):
        return "/"
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc:
        return "/"
    return target


def _host_allowed(host_header: str, allowed_hosts: frozenset[str]) -> bool:
    host = host_header.split("%", 1)[0]
    hostname = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return hostname in allowed_hosts


def _exchange_login_code(request: Request, login_codes: LoginCodes, signing_key: bytes) -> Response:
    code = request.query_params.get("code", "")
    if not login_codes.consume(code):
        return _login_required(request)
    target = _safe_next_path(request.query_params.get("next", "/"))
    response = RedirectResponse(target, status_code=303)
    token = secrets.token_urlsafe(32)
    response.set_cookie(
        SESSION_COOKIE,
        _sign(token, signing_key),
        httponly=True,
        samesite="strict",
        path="/",
    )
    _apply_browser_headers(response)
    return response


def _read_session(request: Request, signing_key: bytes) -> str | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if raw is None:
        return None
    return _unsign(raw, signing_key)


def _csrf_ok(request: Request, session: str) -> bool:
    origin = request.headers.get("origin", "")
    host = request.headers.get("host", "")
    if not origin or urlparse(origin).netloc != host:
        return False
    sent = request.headers.get(CSRF_HEADER, "")
    return hmac.compare_digest(sent, session)


def _login_required(request: Request) -> HTMLResponse:
    html = TEMPLATES.get_template("login_required.html").render(
        {
            "request": request,
            "title": text(LOGIN_COPY, "login.required.title"),
            "brand": text(LAYOUT_COPY, "layout.brand"),
            "heading": text(LOGIN_COPY, "login.required.title"),
            "body": text(LOGIN_COPY, "login.required.body"),
            "command": text(LOGIN_COPY, "login.required.command"),
            "csrf_token": "",
        }
    )
    response = HTMLResponse(html, status_code=401)
    _apply_browser_headers(response)
    return response


def _apply_browser_headers(response: Response) -> None:
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "object-src 'none'; base-uri 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"


def _sign(token: str, signing_key: bytes) -> str:
    digest = hmac.new(signing_key, token.encode(), hashlib.sha256).hexdigest()
    return f"{token}.{digest}"


def _unsign(value: str, signing_key: bytes) -> str | None:
    token, separator, digest = value.partition(".")
    if separator != "." or not token or not digest:
        return None
    expected = hmac.new(signing_key, token.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(digest, expected):
        return None
    return token


def current_csrf(request: Request) -> str:
    csrf = getattr(request.state, "csrf_token", "")
    return csrf if isinstance(csrf, str) else ""
