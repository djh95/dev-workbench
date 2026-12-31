"""我的 PR 页面。只通过应用服务取数据。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.pages.base import Page
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.my_prs.view_model import build_view
from dev_workbench.pages.security import current_csrf
from dev_workbench.services.my_prs import (
    MyPrActionFilter,
    MyPrQuery,
    MyPrScope,
    MyPullRequestsService,
)
from dev_workbench.services.session import SessionService

_TEMPLATES = Jinja2Templates(
    directory=[
        str(Path(__file__).parent / "templates"),
        str(Path(__file__).parent.parent / "components" / "templates"),
    ]
)
_SCOPES = {scope.value: scope for scope in MyPrScope}
_ACTIONS = {action.value: action for action in MyPrActionFilter}


class MyPrsPage(Page):
    path = "/my-prs"
    title_key = "my_prs.title"
    order = 10
    required_capability = None

    def __init__(
        self,
        service: MyPullRequestsService,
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
            query = _query_from_request(request)
            viewer = self._session.current_viewer()
            cards = self._service.list(viewer, query)
            view = build_view(cards, query, self._now())
            html = _TEMPLATES.get_template("list.html").render(
                {
                    "request": request,
                    "title": view.title,
                    "brand": text(LAYOUT_COPY, "layout.brand"),
                    "csrf_token": current_csrf(request),
                    "view": view,
                    "query": query,
                }
            )
            return HTMLResponse(html)

        return router


def _query_from_request(request: Request) -> MyPrQuery:
    scope = _SCOPES.get(request.query_params.get("scope", MyPrScope.ALL.value), MyPrScope.ALL)
    action = _ACTIONS.get(request.query_params.get("action", ""))
    return MyPrQuery(scope=scope, action=action)
