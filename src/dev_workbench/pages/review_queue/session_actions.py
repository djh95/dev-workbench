"""待我检视页的会话动作。只调用条目会话服务和交接服务。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.review_queue.copy import REVIEW_QUEUE_COPY
from dev_workbench.pages.security import current_csrf
from dev_workbench.services.handoff import HandoffKind, HandoffService
from dev_workbench.services.item_session import ItemRef, ItemSessionService, OpenResult, OpenStatus
from dev_workbench.services.session import Viewer

_TEMPLATES = Jinja2Templates(
    directory=[
        str(Path(__file__).parent / "templates"),
        str(Path(__file__).parent.parent / "components" / "templates"),
    ]
)
_STATUS_KEYS = {
    OpenStatus.OPENED: "review_queue.session.opened",
    OpenStatus.RESTORED: "review_queue.session.restored",
    OpenStatus.ALREADY_RUNNING: "review_queue.session.already_running",
    OpenStatus.NEEDS_ENTRY: "review_queue.session.needs_entry",
    OpenStatus.NEEDS_WORK_DIR: "review_queue.session.needs_work_dir",
    OpenStatus.ENTRY_MISSING: "review_queue.session.entry_missing",
    OpenStatus.RESTORE_FAILED: "review_queue.session.restore_failed",
    OpenStatus.EXTERNAL_MODEL_DENIED: "review_queue.session.external_model_denied",
    OpenStatus.NEEDS_SWITCH_CONFIRM: "review_queue.session.needs_switch_confirm",
    OpenStatus.NEEDS_CLOSE_OLD: "review_queue.session.needs_close_old",
    OpenStatus.CANCELLED: "review_queue.session.cancelled",
    OpenStatus.HISTORY: "review_queue.session.history_title",
}


def session_page(
    request: Request,
    sessions: ItemSessionService,
    handoff: HandoffService,
    viewer: Viewer,
    form: Mapping[str, str],
) -> HTMLResponse:
    repo = form.get("repo", "")
    number_text = form.get("number", "")
    action = form.get("action", "")
    if "/" not in repo or not number_text.isdigit():
        return result_html(request, repo, 0, action, None, invalid=True)
    number = int(number_text)
    ref = sessions.pull_request_ref(repo, number)
    if action == "register_work_dir":
        return _register(request, sessions, handoff, viewer, ref, repo, number, form)
    result = run_action(sessions, viewer, ref, action, form)
    if result is None:
        return result_html(request, repo, number, action, None, invalid=True)
    return result_html(
        request,
        repo,
        number,
        action,
        result,
        form=form,
        handoff_text=_review_handoff(handoff, viewer, ref, result),
    )


def _register(
    request: Request,
    sessions: ItemSessionService,
    handoff: HandoffService,
    viewer: Viewer,
    ref: ItemRef,
    repo: str,
    number: int,
    form: Mapping[str, str],
) -> HTMLResponse:
    work_dir = form.get("work_dir", "")
    path = Path(work_dir)
    retry = form.get("retry_action") or "open"
    if not path.is_absolute() or not path.is_dir():
        return result_html(
            request, repo, number, retry, OpenResult(OpenStatus.NEEDS_WORK_DIR), form=form
        )
    sessions.register_work_dir(ref, work_dir)
    retry_form = dict(form)
    retry_form["action"] = retry
    result = run_action(sessions, viewer, ref, retry, retry_form)
    if result is None:
        return result_html(request, repo, number, retry, None, invalid=True)
    return result_html(
        request,
        repo,
        number,
        retry,
        result,
        form=retry_form,
        handoff_text=_review_handoff(handoff, viewer, ref, result),
    )


def _review_handoff(
    handoff: HandoffService, viewer: Viewer, ref: ItemRef, result: OpenResult
) -> str:
    if result.status is not OpenStatus.RESTORE_FAILED:
        return ""
    return handoff.render(viewer, ref, HandoffKind.REVIEW_PR)


def run_action(
    sessions: ItemSessionService,
    viewer: Viewer,
    ref: ItemRef,
    action: str,
    form: Mapping[str, str],
) -> OpenResult | None:
    entry = form.get("entry") or None
    close_old = form.get("close_old") == "1"
    if action == "open":
        return sessions.open(viewer, ref, entry, form.get("decision") or None, close_old=close_old)
    if action in {"create_new", "create_new_other"}:
        return sessions.create_new(viewer, ref, entry, close_old=close_old)
    if action == "continue_with":
        if entry is None:
            return None
        return sessions.continue_with(viewer, ref, entry, close_old=close_old)
    if action == "history":
        return sessions.history(viewer, ref)
    if action == "restore_history":
        session_id = form.get("session_id", "")
        if entry is None or session_id == "":
            return None
        return sessions.restore_history(viewer, ref, entry, session_id, close_old=close_old)
    return None


def result_html(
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
    message = text(REVIEW_QUEUE_COPY, "review_queue.session.invalid")
    if not invalid and status is not None:
        message = text(REVIEW_QUEUE_COPY, _STATUS_KEYS[status])
    html = _TEMPLATES.get_template("session.html").render(
        {
            "request": request,
            "title": text(REVIEW_QUEUE_COPY, "review_queue.title"),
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
            "labels": {
                key: text(REVIEW_QUEUE_COPY, key) for key in REVIEW_QUEUE_COPY if "session" in key
            },
        }
    )
    return HTMLResponse(html)
