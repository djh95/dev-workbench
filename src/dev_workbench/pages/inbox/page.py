"""收件箱页面。只通过 InboxService 与 TrackingService 取数和改状态。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.pages.base import Page
from dev_workbench.pages.components.sync_bar import build_sync_bar
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.inbox.view_model import build_view
from dev_workbench.pages.security import current_csrf
from dev_workbench.services.inbox import InboxService
from dev_workbench.services.session import SessionService
from dev_workbench.services.sync import SyncStatusReader
from dev_workbench.services.tracking import ItemKind, ItemRef, RepoRef, TrackingService, UndoToken

_TEMPLATES = Jinja2Templates(
    directory=[
        str(Path(__file__).parent / "templates"),
        str(Path(__file__).parent.parent / "components" / "templates"),
    ]
)
_ACTIONS = ("seen", "snooze", "dismiss", "irrelevant", "restore")


class InboxPage(Page):
    path = "/inbox"
    title_key = "inbox.title"
    order = 0
    required_capability = None

    def __init__(
        self,
        inbox: InboxService,
        tracking: TrackingService,
        session: SessionService,
        sync: SyncStatusReader,
    ) -> None:
        self._inbox = inbox
        self._tracking = tracking
        self._session = session
        self._sync = sync

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/", response_class=HTMLResponse)
        def listing(request: Request) -> HTMLResponse:
            hidden = request.query_params.get("hidden") == "1"
            view = build_view(
                self._inbox.inbox(self._session.current_viewer(), only_hidden=hidden),
                hidden=hidden,
                undo_token=request.query_params.get("undo", ""),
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

        @router.post("/refresh")
        def refresh(request: Request) -> RedirectResponse:
            self._sync.request_run()
            return _back(request, None)

        for action in _ACTIONS:
            router.add_api_route(f"/{action}", self._handler(action), methods=["POST"])

        @router.post("/undo")
        def undo(request: Request, token: str = Form()) -> RedirectResponse:
            self._tracking.undo(self._session.current_viewer(), UndoToken(token))
            return _back(request, None)

        return router

    def _handler(self, name: str) -> Callable[[Request], Awaitable[RedirectResponse]]:
        async def handle(request: Request) -> RedirectResponse:
            form = await request.form()
            item = _ref(
                str(form["forge"]),
                str(form["owner"]),
                str(form["name"]),
                str(form["kind"]),
                int(str(form["number"])),
            )
            viewer = self._session.current_viewer()
            if name == "seen":
                token = self._tracking.mark_seen(viewer, item)
            elif name == "snooze":
                token = self._tracking.snooze(viewer, item, _until(str(form.get("until", ""))))
            elif name == "dismiss":
                token = self._tracking.dismiss_inbox(viewer, item)
            elif name == "irrelevant":
                codes = tuple(part for part in str(form.get("signals", "")).split(",") if part)
                token = self._tracking.dismiss_inbox(viewer, item, codes)
            else:
                token = self._tracking.restore_inbox(viewer, item)
            return _back(request, token)

        return handle


def _ref(forge: str, owner: str, name: str, kind: str, number: int) -> ItemRef:
    return ItemRef(
        repo=RepoRef(forge=forge, owner=owner, name=name),
        kind=ItemKind(kind),
        number=number,
    )


def _until(value: str) -> datetime | None:
    if value == "":
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _back(request: Request, token: UndoToken | None) -> RedirectResponse:
    parsed = urlparse(request.headers.get("referer", ""))
    host = request.headers.get("host", "")
    if parsed.netloc and parsed.netloc != host:
        path, query = "/inbox/", ""
    else:
        path = parsed.path if parsed.path.startswith("/inbox") else "/inbox/"
        query = parsed.query
    if token is not None:
        kept = [part for part in query.split("&") if part and not part.startswith("undo=")]
        kept.append(f"undo={token.value}")
        query = "&".join(kept)
    target = f"{path}?{query}" if query else path
    return RedirectResponse(target, status_code=303)
