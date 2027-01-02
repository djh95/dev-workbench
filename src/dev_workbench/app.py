"""组装对象、挂载页面，并提供 run/open 启动入口。"""

from __future__ import annotations

import json
import socket
import webbrowser
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from dev_workbench.domain.memory import (
    MemoryAgentSessionRepository,
    MemorySyncStateRepository,
    MemoryWorkItemRepository,
)
from dev_workbench.domain.memory_agents import MemoryLocalAgent
from dev_workbench.domain.memory_tracking import MemoryTrackingRepository
from dev_workbench.domain.ports import AgentEntry
from dev_workbench.domain.shared.enums import ItemKind, ItemState
from dev_workbench.domain.shared.errors import NotFoundError
from dev_workbench.domain.shared.parts import Fetched, ItemPatch, Summary
from dev_workbench.domain.shared.values import Account, ItemRef, RepoRef
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.catalog import ConfiguredCatalog
from dev_workbench.infra.clock import UtcClock
from dev_workbench.infra.config import LocalConfig, load_local_config
from dev_workbench.infra.db.connection import DatabaseError, ReadonlyDatabase
from dev_workbench.infra.db.tracking import SqliteTrackingRepository
from dev_workbench.infra.db.work_items import SqliteWorkItemRepository
from dev_workbench.infra.forges.github.gateway import GitHubGateway
from dev_workbench.infra.instance_lock import InstanceLock
from dev_workbench.infra.memory_forge import MemoryForgeGateway
from dev_workbench.infra.paths import config_file, data_dir, database_file, ensure_private_dir
from dev_workbench.infra.session_key import SessionKeyStore
from dev_workbench.pages.base import Page
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.inbox import InboxPage
from dev_workbench.pages.my_prs import MyPrsPage
from dev_workbench.pages.review_queue import ReviewQueuePage
from dev_workbench.pages.security import LoginCodes, attach_guard, current_csrf
from dev_workbench.pages.urls import https_url
from dev_workbench.services.detail_refresh import DetailRefreshScope
from dev_workbench.services.handoff import HandoffKind, LocalHandoffService
from dev_workbench.services.inbox import InboxService, LocalInboxService, default_inbox_sources
from dev_workbench.services.item_session import LocalItemSessionService, RepoSessionConfig
from dev_workbench.services.my_prs import (
    LocalMyPullRequestsService,
    MyPrActionFilter,
    MyPrQuery,
    MyPrScope,
    MyPullRequestsService,
)
from dev_workbench.services.review import MemoryReviewService, ReviewService
from dev_workbench.services.session import LocalSessionService, SessionService
from dev_workbench.services.sync import SyncService
from dev_workbench.services.tracking import MemoryTrackingService

_JSON_FORMAT_VERSION = 1

TEMPLATES = Jinja2Templates(
    directory=str(Path(__file__).parent / "pages" / "components" / "templates")
)
ALLOWED_HOSTS = frozenset({"127.0.0.1"})
DEFAULT_PORT = 8765
LOGIN_CODE_DIR = "login-codes"
_FAKE_ME = Account(forge="github", id="1", login="me")
_FAKE_REPO = RepoRef(forge="github", owner="octo", name="demo")
_FAKE_WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
_FAKE_ENTRIES = (
    AgentEntry(id="cursor-cli", can_restore=True, sends_to_external_model=True),
    AgentEntry(id="cursor-editor", can_restore=False, sends_to_external_model=True),
)


@dataclass(frozen=True)
class AssembledApp:
    app: FastAPI
    session: SessionService
    my_prs: MyPullRequestsService
    review: ReviewService
    inbox: InboxService
    catalog: ConfiguredCatalog
    lock: InstanceLock
    data_dir: Path


def create_app(data_dir: Path, pages: Sequence[Page] = ()) -> FastAPI:
    """创建本地网页应用。监听地址固定为 127.0.0.1。"""
    missing = data_dir / ".missing-config.toml"
    return assemble(data_dir=data_dir, config_path=missing, pages=pages).app


def assemble(
    *,
    data_dir: Path,
    config_path: Path | None = None,
    pages: Sequence[Page] = (),
) -> AssembledApp:
    ensure_private_dir(data_dir)
    config = load_local_config(config_path)
    catalog = ConfiguredCatalog(config)
    gateway, items = _fake_store(catalog)
    watched, words = _watched_paths(config, catalog), _keywords(config, catalog)
    session = LocalSessionService(gateway, catalog, watched, words)
    clock = UtcClock()
    sync_states = MemorySyncStateRepository()
    viewer = session.current_viewer()
    sync = SyncService(
        viewer,
        gateway,
        items,
        sync_states,
        clock,
        (DetailRefreshScope(viewer, items, clock),),
    )
    tracking = MemoryTrackingRepository()
    my_prs = LocalMyPullRequestsService(items, catalog, clock, tracking)
    tracking_service = MemoryTrackingService(tracking, items, clock)
    review = MemoryReviewService(items, tracking, catalog, clock, tracking_service)
    inbox = LocalInboxService(
        default_inbox_sources(items, tracking, catalog, my_prs, review),
        items,
        tracking,
        catalog,
        clock,
    )
    handoff = LocalHandoffService(items, catalog, clock, review)
    item_sessions = _item_sessions(data_dir, config, catalog, items, clock)
    chosen: dict[str, Page] = {}
    for page in (
        InboxPage(inbox, tracking_service, session, sync),
        MyPrsPage(my_prs, tracking_service, session, clock.now, item_sessions, handoff, sync),
        ReviewQueuePage(review, session, clock.now, item_sessions, handoff, sync),
        *pages,
    ):
        chosen[page.path] = page
    mounted = tuple(chosen.values())
    app = _build_web_app(data_dir, mounted)
    app.state.session_service = session
    app.state.my_prs = my_prs
    app.state.review = review
    app.state.inbox = inbox
    app.state.catalog = catalog
    app.state.sync = sync
    app.state.sync_states = sync_states
    return AssembledApp(
        app=app,
        session=session,
        my_prs=my_prs,
        review=review,
        inbox=inbox,
        catalog=catalog,
        lock=InstanceLock(data_dir),
        data_dir=data_dir,
    )


def run(*, open_browser: bool = True) -> int:
    assembled = assemble(data_dir=data_dir(), config_path=config_file())
    if not assembled.lock.acquire():
        return _open_existing(assembled, open_browser=True)
    try:
        port = _bindable_port(DEFAULT_PORT)
        if port is None:
            print(f"端口 {DEFAULT_PORT} 已被占用")
            return 1
        assembled.lock.write_port(port)
        if open_browser:
            code = assembled.app.state.issue_login_code()
            webbrowser.open(f"http://127.0.0.1:{port}/login?code={code}")
        uvicorn.run(assembled.app, host="127.0.0.1", port=port, log_level="warning")
        return 0
    finally:
        assembled.lock.release()


def open_existing() -> int:
    assembled = assemble(data_dir=data_dir(), config_path=config_file())
    if assembled.lock.acquire():
        assembled.lock.release()
        return run(open_browser=True)
    return _open_existing(assembled, open_browser=True)


def _build_web_app(storage: Path, pages: Sequence[Page]) -> FastAPI:
    signing_key = SessionKeyStore(storage).signing_key()
    code_dir = ensure_private_dir(storage / LOGIN_CODE_DIR)
    login_codes = LoginCodes(code_dir)
    app = FastAPI()
    static = Path(__file__).parent / "pages" / "components" / "static"
    app.mount("/static", StaticFiles(directory=str(static)), name="static")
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


def _item_sessions(
    storage: Path,
    config: LocalConfig,
    catalog: ConfiguredCatalog,
    items: MemoryWorkItemRepository,
    clock: UtcClock,
) -> LocalItemSessionService:
    by_name = {f"{repo.owner}/{repo.name}": repo for repo in catalog.repos()}
    repos = {
        by_name[scope.full_name]: RepoSessionConfig(
            scope.local_dir, scope.agent_entry, scope.allow_external_model
        )
        for scope in config.repositories
        if scope.full_name in by_name
    }
    target = catalog.repos()[0] if catalog.repos() else _FAKE_REPO
    current = repos.get(target, RepoSessionConfig())
    if current.local_dir == "":
        fake_dir = str(ensure_private_dir(storage / "work" / "fake"))
        repos[target] = RepoSessionConfig(fake_dir, current.agent_entry, True)
    agents = MemoryLocalAgent(entries=_FAKE_ENTRIES)
    sessions = MemoryAgentSessionRepository()
    entry = config.default_entry or "cursor-cli"
    return LocalItemSessionService(items, sessions, agents, clock, repos, entry)


def _fake_store(
    catalog: ConfiguredCatalog,
) -> tuple[MemoryForgeGateway, MemoryWorkItemRepository]:
    gateway = MemoryForgeGateway(me=_FAKE_ME)
    items = MemoryWorkItemRepository()
    repo = catalog.repos()[0] if catalog.repos() else _FAKE_REPO
    ref = ItemRef(repo=repo, kind=ItemKind.PULL_REQUEST, number=1)
    patch = ItemPatch(
        ref=ref,
        summary=Fetched(
            Summary(
                title="假数据 PR",
                body="用于启动",
                url="https://example.com/octo/demo/pull/1",
                author=_FAKE_ME,
                state=ItemState.OPEN,
                created_at=_FAKE_WHEN,
                updated_at=_FAKE_WHEN,
            ),
            _FAKE_WHEN,
        ),
    )
    gateway.put_item(patch)
    items.apply((patch,))
    return gateway, items


def _watched_paths(
    config: LocalConfig, catalog: ConfiguredCatalog
) -> dict[RepoRef, tuple[str, ...]]:
    repos = {f"{repo.owner}/{repo.name}": repo for repo in catalog.repos()}
    return {
        repos[scope.full_name]: scope.paths
        for scope in config.repositories
        if scope.full_name in repos
    }


def _keywords(config: LocalConfig, catalog: ConfiguredCatalog) -> dict[RepoRef, tuple[str, ...]]:
    if not config.keywords_enabled:
        return {}
    return dict.fromkeys(catalog.repos(), config.keywords)


def _bindable_port(port: int) -> int | None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return None
    return port


def default_cli_paths() -> tuple[Path, Path]:
    """返回命令行使用的数据目录和配置文件。"""
    return data_dir(), config_file()


def query_my_prs_json(
    *,
    data_dir: Path,
    config_path: Path | None = None,
    database_path: Path | None = None,
    scope: str = MyPrScope.ALL.value,
    action: str | None = None,
    viewer: Viewer | None = None,
) -> str:
    """只读打开本地库，经 MyPullRequestsService 输出 JSON。不执行同步。"""
    assembled = _assemble_readonly(
        data_dir=data_dir, config_path=config_path, database_path=database_path, viewer=viewer
    )
    try:
        query = MyPrQuery(scope=_scope(scope), action=_action(action))
        cards = assembled.my_prs.list(assembled.viewer, query)
        payload = {
            "format_version": _JSON_FORMAT_VERSION,
            "items": [
                {
                    "repo": f"{card.ref.repo.owner}/{card.ref.repo.name}",
                    "number": card.ref.number,
                    "title": card.title,
                    "url": https_url(card.url),
                    "status": card.status,
                    "turn": card.turn.value,
                    "reasons": [reason.code for reason in card.reasons],
                    "since": card.since.isoformat(),
                    "updated_at": card.updated_at.isoformat(),
                    "is_draft": card.is_draft,
                    "head_sha": None if card.head_sha is None else str(card.head_sha),
                    "needs_review_remind": card.needs_review_remind,
                }
                for card in cards
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    finally:
        assembled.close()


def query_review_queue_json(
    *,
    data_dir: Path,
    config_path: Path | None = None,
    database_path: Path | None = None,
    only_mine: bool = True,
    include_drafts: bool = False,
    viewer: Viewer | None = None,
) -> str:
    """只读打开本地库，经 ReviewService 输出检视队列 JSON。不执行同步。"""
    assembled = _assemble_readonly(
        data_dir=data_dir, config_path=config_path, database_path=database_path, viewer=viewer
    )
    try:
        rows = assembled.review.queue(
            assembled.viewer, only_mine=only_mine, include_drafts=include_drafts
        )
        payload = {
            "format_version": _JSON_FORMAT_VERSION,
            "items": [
                {
                    "repo": f"{row.card.ref.repo.owner}/{row.card.ref.repo.name}",
                    "number": row.card.ref.number,
                    "title": row.card.title,
                    "url": https_url(row.card.url),
                    "status": row.card.status,
                    "turn": row.card.turn.value,
                    "matched_files": [changed.path for changed in row.matched_files],
                    "change_lines": row.change_lines,
                    "checks": None if row.checks is None else row.checks.value,
                    "since": row.card.since.isoformat(),
                    "head_sha": None if row.card.head_sha is None else row.card.head_sha.value,
                    "last_reviewed_sha": row.last_reviewed_sha,
                }
                for row in rows
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    finally:
        assembled.close()


def render_push_handoff(
    *,
    data_dir: Path,
    repo: str,
    number: int,
    config_path: Path | None = None,
    database_path: Path | None = None,
    viewer: Viewer | None = None,
) -> str:
    """只读打开本地库，生成推进我的 PR 交接文本。"""
    assembled = _assemble_readonly(
        data_dir=data_dir, config_path=config_path, database_path=database_path, viewer=viewer
    )
    try:
        owner, name = repo.split("/", 1)
        ref = ItemRef(
            repo=RepoRef(forge="github", owner=owner, name=name),
            kind=ItemKind.PULL_REQUEST,
            number=number,
        )
        return assembled.handoff.render(assembled.viewer, ref, HandoffKind.PUSH_MY_PR)
    except NotFoundError as err:
        raise ValueError(str(err)) from err
    finally:
        assembled.close()


def render_review_handoff(
    *,
    data_dir: Path,
    repo: str,
    number: int,
    config_path: Path | None = None,
    database_path: Path | None = None,
    viewer: Viewer | None = None,
) -> str:
    """只读打开本地库，生成检视这个 PR 交接文本。"""
    assembled = _assemble_readonly(
        data_dir=data_dir, config_path=config_path, database_path=database_path, viewer=viewer
    )
    try:
        owner, name = repo.split("/", 1)
        ref = ItemRef(
            repo=RepoRef(forge="github", owner=owner, name=name),
            kind=ItemKind.PULL_REQUEST,
            number=number,
        )
        return assembled.handoff.render(assembled.viewer, ref, HandoffKind.REVIEW_PR)
    except NotFoundError as err:
        raise ValueError(str(err)) from err
    finally:
        assembled.close()


@dataclass(frozen=True)
class _ReadonlyApp:
    my_prs: LocalMyPullRequestsService
    review: MemoryReviewService
    handoff: LocalHandoffService
    viewer: Viewer
    database: ReadonlyDatabase

    def close(self) -> None:
        self.database.close()


def _assemble_readonly(
    *,
    data_dir: Path,
    config_path: Path | None,
    database_path: Path | None,
    viewer: Viewer | None,
) -> _ReadonlyApp:
    path = database_file() if database_path is None else database_path
    try:
        database = ReadonlyDatabase(path)
    except DatabaseError as err:
        raise FileNotFoundError(f"本地数据库不存在：{path}") from err
    config = load_local_config(config_path)
    catalog = ConfiguredCatalog(config)
    clock = UtcClock()
    items = SqliteWorkItemRepository(database)
    tracking = SqliteTrackingRepository(database)
    review = MemoryReviewService(items, tracking, catalog, clock)
    resolved = (
        viewer
        or LocalSessionService(
            GitHubGateway(clock=clock),
            catalog,
            _watched_paths(config, catalog),
            _keywords(config, catalog),
        ).current_viewer()
    )
    return _ReadonlyApp(
        my_prs=LocalMyPullRequestsService(items, catalog, clock, tracking),
        review=review,
        handoff=LocalHandoffService(items, catalog, clock, review),
        viewer=resolved,
        database=database,
    )


def _scope(value: str) -> MyPrScope:
    try:
        return MyPrScope(value)
    except ValueError as err:
        raise ValueError(f"unknown scope: {value}") from err


def _action(value: str | None) -> MyPrActionFilter | None:
    if value is None or value == "":
        return None
    try:
        return MyPrActionFilter(value)
    except ValueError as err:
        raise ValueError(f"unknown action: {value}") from err


def _open_existing(assembled: AssembledApp, *, open_browser: bool) -> int:
    port = assembled.lock.read_port() or DEFAULT_PORT
    if open_browser:
        code = assembled.app.state.issue_login_code()
        webbrowser.open(f"http://127.0.0.1:{port}/login?code={code}")
    print(f"已有实例在 http://127.0.0.1:{port}")
    return 0
