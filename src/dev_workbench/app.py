"""组装对象并挂载页面。F6 提供可测试的网页入口，F7 再接命令行启动。"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.infra.session_key import SessionKeyStore
from dev_workbench.pages.base import Page
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.security import LoginCodes, attach_guard, current_csrf

TEMPLATES = Jinja2Templates(
    directory=str(Path(__file__).parent / "pages" / "components" / "templates")
)
ALLOWED_HOSTS = frozenset({"127.0.0.1"})


def create_app(data_dir: Path, pages: Sequence[Page] = ()) -> FastAPI:
    """创建本地网页应用。监听地址由后续启动命令固定为 127.0.0.1。"""
    signing_key = SessionKeyStore(data_dir).signing_key()
    login_codes = LoginCodes()
    app = FastAPI()
    app.state.issue_login_code = login_codes.issue
    attach_guard(
        app,
        signing_key=signing_key,
        login_codes=login_codes,
        allowed_hosts=ALLOWED_HOSTS,
    )

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        html = TEMPLATES.get_template("layout.html").render(
            {
                "request": request,
                "title": text(LAYOUT_COPY, "layout.brand"),
                "brand": text(LAYOUT_COPY, "layout.brand"),
                "csrf_token": current_csrf(request),
            }
        )
        return HTMLResponse(html)

    for page in sorted(pages, key=lambda item: item.order):
        app.include_router(page.router(), prefix=page.path)

    return app
