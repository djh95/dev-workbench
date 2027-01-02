"""待我检视页面。只通过应用服务取数据和做本地标记。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.pages.base import Page
from dev_workbench.pages.components.sync_bar import build_sync_bar
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.review_queue.session_actions import session_page
from dev_workbench.pages.review_queue.view_model import build_view
from dev_workbench.pages.security import current_csrf
from dev_workbench.services.handoff import HandoffService
from dev_workbench.services.item_session import ItemSessionService
from dev_workbench.services.review import ReviewService
from dev_workbench.services.session import SessionService
from dev_workbench.services.sync import SyncStatusReader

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
        item_sessions: ItemSessionService,
        handoff: HandoffService,
        sync: SyncStatusReader,
    ) -> None:
        self._service = service
        self._session = session
        self._now = now
        self._item_sessions = item_sessions
        self._handoff = handoff
        self._sync = sync

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/", response_class=HTMLResponse)
        def listing(request: Request) -> HTMLResponse:
            only_mine = request.query_params.get("scope", "mine") != "all"
            include_drafts = request.query_params.get("drafts") == "1"
            viewer = self._session.current_viewer()
            rows = self._service.queue(viewer, only_mine=only_mine, include_drafts=include_drafts)
            others = {
                (f"{row.card.ref.repo.owner}/{row.card.ref.repo.name}", row.card.ref.number): tuple(
                    self._item_sessions.other_entries(viewer, row.card.ref)
                )
                for row in rows
            }
            view = build_view(
                rows,
                only_mine=only_mine,
                include_drafts=include_drafts,
                now=self._now(),
                other_entries=others,
            )
            html = _TEMPLATES.get_template("list.html").render(
                {
                    "request": request,
                    "title": view.title,
                    "brand": text(LAYOUT_COPY, "layout.brand"),
                    "csrf_token": current_csrf(request),
                    "view": view,
                    "sync_bar": build_sync_bar(self._sync.status()),
                }
            )
            return HTMLResponse(html)

        @router.post("/session", response_class=HTMLResponse)
        async def session_action(request: Request) -> HTMLResponse:
            form = await request.form()
            return session_page(
                request,
                self._item_sessions,
                self._handoff,
                self._session.current_viewer(),
                {key: str(value) for key, value in form.items()},
            )

        @router.post("/mark")
        def mark(
            request: Request,
            forge: str = Form(),
            owner: str = Form(),
            name: str = Form(),
            number: int = Form(),
            mark: str = Form(),
        ) -> RedirectResponse:
            self._service.mark_review(
                self._session.current_viewer(),
                forge=forge,
                owner=owner,
                name=name,
                number=number,
                mark=mark,
            )
            return _back(request)

        @router.post("/dismiss")
        def dismiss(
            request: Request,
            forge: str = Form(),
            owner: str = Form(),
            name: str = Form(),
            number: int = Form(),
        ) -> RedirectResponse:
            self._service.dismiss_review(
                self._session.current_viewer(),
                forge=forge,
                owner=owner,
                name=name,
                number=number,
            )
            return _back(request)

        @router.post("/restore")
        def restore(
            request: Request,
            forge: str = Form(),
            owner: str = Form(),
            name: str = Form(),
            number: int = Form(),
        ) -> RedirectResponse:
            self._service.restore_review(
                self._session.current_viewer(),
                forge=forge,
                owner=owner,
                name=name,
                number=number,
            )
            return _back(request)

        @router.post("/pin")
        def pin(
            request: Request,
            forge: str = Form(),
            owner: str = Form(),
            name: str = Form(),
            number: int = Form(),
            on: str = Form(),
        ) -> RedirectResponse:
            self._service.pin_review(
                self._session.current_viewer(),
                forge=forge,
                owner=owner,
                name=name,
                number=number,
                on=on == "1",
            )
            return _back(request)

        return router


def _back(request: Request) -> RedirectResponse:
    parsed = urlparse(request.headers.get("referer", ""))
    host = request.headers.get("host", "")
    if parsed.netloc and parsed.netloc != host:
        return RedirectResponse("/review-queue/", status_code=303)
    path = parsed.path if parsed.path.startswith("/review-queue") else "/review-queue/"
    target = f"{path}?{parsed.query}" if parsed.query else path
    return RedirectResponse(target, status_code=303)
