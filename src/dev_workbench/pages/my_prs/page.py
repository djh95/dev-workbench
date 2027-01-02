"""我的 PR 页面。只通过应用服务取数据。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.pages.base import Page
from dev_workbench.pages.components.sync_bar import build_sync_bar
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.my_prs.copy import MY_PRS_COPY
from dev_workbench.pages.my_prs.view_model import build_view
from dev_workbench.pages.security import current_csrf
from dev_workbench.services.handoff import HandoffKind, HandoffService
from dev_workbench.services.item_session import ItemRef, ItemSessionService, OpenResult, OpenStatus
from dev_workbench.services.my_prs import (
    MyPrActionFilter,
    MyPrQuery,
    MyPrScope,
    MyPullRequestsService,
)
from dev_workbench.services.session import SessionService, Viewer
from dev_workbench.services.sync import SyncStatusReader
from dev_workbench.services.tracking import ItemKind, RepoRef, TrackingService, UndoToken

_TEMPLATES = Jinja2Templates(
    directory=[
        str(Path(__file__).parent / "templates"),
        str(Path(__file__).parent.parent / "components" / "templates"),
    ]
)
_SCOPES = {scope.value: scope for scope in MyPrScope}
_ACTIONS = {action.value: action for action in MyPrActionFilter}
_STATUS_KEYS = {
    OpenStatus.OPENED: "my_prs.session.opened",
    OpenStatus.RESTORED: "my_prs.session.restored",
    OpenStatus.ALREADY_RUNNING: "my_prs.session.already_running",
    OpenStatus.NEEDS_ENTRY: "my_prs.session.needs_entry",
    OpenStatus.NEEDS_WORK_DIR: "my_prs.session.needs_work_dir",
    OpenStatus.ENTRY_MISSING: "my_prs.session.entry_missing",
    OpenStatus.RESTORE_FAILED: "my_prs.session.restore_failed",
    OpenStatus.EXTERNAL_MODEL_DENIED: "my_prs.session.external_model_denied",
    OpenStatus.NEEDS_SWITCH_CONFIRM: "my_prs.session.needs_switch_confirm",
    OpenStatus.NEEDS_CLOSE_OLD: "my_prs.session.needs_close_old",
    OpenStatus.CANCELLED: "my_prs.session.cancelled",
    OpenStatus.HISTORY: "my_prs.session.history_title",
}


class MyPrsPage(Page):
    path = "/my-prs"
    title_key = "my_prs.title"
    order = 10
    required_capability = None

    def __init__(
        self,
        service: MyPullRequestsService,
        tracking: TrackingService,
        session: SessionService,
        now: Callable[[], datetime],
        item_sessions: ItemSessionService,
        handoff: HandoffService,
        sync: SyncStatusReader,
    ) -> None:
        self._service = service
        self._tracking = tracking
        self._session = session
        self._now = now
        self._item_sessions = item_sessions
        self._handoff = handoff
        self._sync = sync

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/", response_class=HTMLResponse)
        def listing(request: Request) -> HTMLResponse:
            return self._list_page(request)

        @router.post("/session", response_class=HTMLResponse)
        async def session_action(request: Request) -> HTMLResponse:
            form = await request.form()
            return self._session_page(request, {key: str(value) for key, value in form.items()})

        @router.post("/hide")
        def hide(
            request: Request,
            forge: str = Form(),
            owner: str = Form(),
            name: str = Form(),
            kind: str = Form(),
            number: int = Form(),
        ) -> RedirectResponse:
            token = self._tracking.dismiss_inbox(
                self._session.current_viewer(), _ref(forge, owner, name, kind, number)
            )
            return _back(request, token)

        @router.post("/restore")
        def restore(
            request: Request,
            forge: str = Form(),
            owner: str = Form(),
            name: str = Form(),
            kind: str = Form(),
            number: int = Form(),
        ) -> RedirectResponse:
            token = self._tracking.restore_inbox(
                self._session.current_viewer(), _ref(forge, owner, name, kind, number)
            )
            return _back(request, token)

        @router.post("/undo")
        def undo(request: Request, token: str = Form()) -> RedirectResponse:
            self._tracking.undo(self._session.current_viewer(), UndoToken(token))
            return _back(request, None)

        return router

    def _list_page(self, request: Request) -> HTMLResponse:
        query = _query_from_request(request)
        viewer = self._session.current_viewer()
        cards = self._service.list(viewer, query)
        others = {
            (f"{card.ref.repo.owner}/{card.ref.repo.name}", card.ref.number): tuple(
                self._item_sessions.other_entries(viewer, card.ref)
            )
            for card in cards
        }
        view = build_view(
            cards,
            query,
            self._now(),
            others,
            undo_token=request.query_params.get("undo", ""),
        )
        html = _TEMPLATES.get_template("list.html").render(
            {
                "request": request,
                "title": view.title,
                "brand": text(LAYOUT_COPY, "layout.brand"),
                "csrf_token": current_csrf(request),
                "view": view,
                "query": query,
                "sync_bar": build_sync_bar(self._sync.status()),
            }
        )
        return HTMLResponse(html)

    def _session_page(self, request: Request, form: Mapping[str, str]) -> HTMLResponse:
        repo = form.get("repo", "")
        number_text = form.get("number", "")
        action = form.get("action", "")
        if "/" not in repo or not number_text.isdigit():
            return self._result_html(request, repo, 0, action, None, invalid=True)
        number = int(number_text)
        viewer = self._session.current_viewer()
        ref = self._item_sessions.pull_request_ref(repo, number)
        if action == "register_work_dir":
            work_dir = form.get("work_dir", "")
            path = Path(work_dir)
            if not path.is_absolute() or not path.is_dir():
                retry = form.get("retry_action") or "open"
                return self._result_html(
                    request,
                    repo,
                    number,
                    retry,
                    OpenResult(OpenStatus.NEEDS_WORK_DIR),
                    form=form,
                )
            self._item_sessions.register_work_dir(ref, work_dir)
            retry = form.get("retry_action") or "open"
            retry_form = dict(form)
            retry_form["action"] = retry
            result = self._run_action(viewer, ref, retry, retry_form)
            if result is None:
                return self._result_html(request, repo, number, retry, None, invalid=True)
            return self._result_html(request, repo, number, retry, result, form=retry_form)
        result = self._run_action(viewer, ref, action, form)
        if result is None:
            return self._result_html(request, repo, number, action, None, invalid=True)
        handoff_text = ""
        if result.status is OpenStatus.RESTORE_FAILED:
            handoff_text = self._handoff.render(viewer, ref, HandoffKind.PUSH_MY_PR)
        return self._result_html(
            request, repo, number, action, result, form=form, handoff_text=handoff_text
        )

    def _run_action(
        self, viewer: Viewer, ref: ItemRef, action: str, form: Mapping[str, str]
    ) -> OpenResult | None:
        entry = form.get("entry") or None
        close_old = form.get("close_old") == "1"
        if action == "open":
            return self._item_sessions.open(
                viewer, ref, entry, form.get("decision") or None, close_old=close_old
            )
        if action == "create_new":
            return self._item_sessions.create_new(viewer, ref, entry, close_old=close_old)
        if action == "create_new_other":
            return self._item_sessions.create_new(viewer, ref, entry, close_old=close_old)
        if action == "continue_with":
            if entry is None:
                return None
            return self._item_sessions.continue_with(viewer, ref, entry, close_old=close_old)
        if action == "history":
            return self._item_sessions.history(viewer, ref)
        if action == "restore_history":
            session_id = form.get("session_id", "")
            if entry is None or session_id == "":
                return None
            return self._item_sessions.restore_history(
                viewer, ref, entry, session_id, close_old=close_old
            )
        return None

    def _result_html(
        self,
        request: Request,
        repo: str,
        number: int,
        action: str,
        result: OpenResult | None,
        *,
        invalid: bool = False,
        form: Mapping[str, str] | None = None,
        handoff_text: str = "",
    ) -> HTMLResponse:
        status = None if result is None else result.status
        message = text(MY_PRS_COPY, "my_prs.session.invalid")
        if not invalid and status is not None:
            message = text(MY_PRS_COPY, _STATUS_KEYS[status])
        html = _TEMPLATES.get_template("session.html").render(
            {
                "request": request,
                "title": text(MY_PRS_COPY, "my_prs.title"),
                "brand": text(LAYOUT_COPY, "layout.brand"),
                "csrf_token": current_csrf(request),
                "repo": repo,
                "number": number,
                "action": action,
                "entry": "" if form is None else form.get("entry", ""),
                "session_id": "" if form is None else form.get("session_id", ""),
                "decision": "" if form is None else form.get("decision", ""),
                "close_old": "" if form is None else form.get("close_old", ""),
                "message": message,
                "status": "" if status is None else status.value,
                "installed": () if result is None else result.installed,
                "history": () if result is None else result.history,
                "previous_path": "" if result is None else result.previous_path,
                "shared": False if result is None else result.shared_work_dir,
                "handoff_text": handoff_text,
                "labels": {key: text(MY_PRS_COPY, key) for key in MY_PRS_COPY if "session" in key},
            }
        )
        return HTMLResponse(html)


def _query_from_request(request: Request) -> MyPrQuery:
    scope = _SCOPES.get(request.query_params.get("scope", MyPrScope.ALL.value), MyPrScope.ALL)
    action = _ACTIONS.get(request.query_params.get("action", ""))
    return MyPrQuery(
        scope=scope,
        action=action,
        only_hidden=request.query_params.get("hidden") == "1",
    )


def _ref(forge: str, owner: str, name: str, kind: str, number: int) -> ItemRef:
    return ItemRef(
        repo=RepoRef(forge=forge, owner=owner, name=name),
        kind=ItemKind(kind),
        number=number,
    )


def _back(request: Request, token: UndoToken | None) -> RedirectResponse:
    parsed = urlparse(request.headers.get("referer", ""))
    host = request.headers.get("host", "")
    if parsed.netloc and parsed.netloc != host:
        path, query = "/my-prs/", ""
    else:
        path = parsed.path if parsed.path.startswith("/my-prs") else "/my-prs/"
        query = parsed.query
    if token is not None:
        kept = [part for part in query.split("&") if part and not part.startswith("undo=")]
        kept.append(f"undo={token.value}")
        query = "&".join(kept)
    target = f"{path}?{query}" if query else path
    return RedirectResponse(target, status_code=303)
