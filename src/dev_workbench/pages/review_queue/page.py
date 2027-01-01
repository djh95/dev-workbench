"""待我检视页面。只通过应用服务取数据。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.pages.base import Page
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.review_queue.view_model import build_view
from dev_workbench.pages.security import current_csrf
from dev_workbench.services.review import ReviewService
from dev_workbench.services.session import SessionService

_TEMPLATES = Jinja2Templates(
    directory=[
        str(Path(__file__).parent / "templates"),
        str(Path(__file__).parent.parent / "components" / "templates"),
    ]
)


class ReviewQueuePage(Page):
    path = "/review-queue"
    title_key = "review_queue.title"
    order = 20
    required_capability = None

    def __init__(
        self,
        service: ReviewService,
        session: SessionService,
        now: Callable[[], datetime],
    ) -> None:
        self._service = service
        self._session = session
        self._now = now

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/", response_class=HTMLResponse)
        def listing(request: Request) -> HTMLResponse:
            only_mine = request.query_params.get("scope", "mine") != "all"
            include_drafts = request.query_params.get("drafts") == "1"
            viewer = self._session.current_viewer()
            rows = self._service.queue(viewer, only_mine=only_mine, include_drafts=include_drafts)
            view = build_view(
                rows, only_mine=only_mine, include_drafts=include_drafts, now=self._now()
            )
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
