"""收件箱页面。只通过 InboxService 取数。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.pages.base import Page
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.inbox.view_model import build_view
from dev_workbench.pages.security import current_csrf
from dev_workbench.services.inbox import InboxService
from dev_workbench.services.session import SessionService

_TEMPLATES = Jinja2Templates(
    directory=[
        str(Path(__file__).parent / "templates"),
        str(Path(__file__).parent.parent / "components" / "templates"),
    ]
)


class InboxPage(Page):
    path = "/inbox"
    title_key = "inbox.title"
    order = 0
    required_capability = None

    def __init__(self, inbox: InboxService, session: SessionService) -> None:
        self._inbox = inbox
        self._session = session

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/", response_class=HTMLResponse)
        def listing(request: Request) -> HTMLResponse:
            view = build_view(self._inbox.inbox(self._session.current_viewer()))
            html = _TEMPLATES.get_template("list.html").render(
                {
                    "request": request,
                    "title": view.title,
                    "brand": text(LAYOUT_COPY, "layout.brand"),
                    "csrf_token": current_csrf(request),
                    "view": view,
                }
            )
            return HTMLResponse(html)

        return router
