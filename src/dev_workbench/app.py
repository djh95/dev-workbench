"""组装对象、挂载页面，并提供 run/open 启动入口。"""

from __future__ import annotations

import socket
import webbrowser
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from dev_workbench.domain.memory import MemoryWorkItemRepository
from dev_workbench.domain.shared.enums import ItemKind, ItemState
from dev_workbench.domain.shared.parts import Fetched, ItemPatch, Summary
from dev_workbench.domain.shared.values import Account, ItemRef, RepoRef
from dev_workbench.infra.catalog import ConfiguredCatalog
from dev_workbench.infra.clock import UtcClock
from dev_workbench.infra.config import LocalConfig, load_local_config
from dev_workbench.infra.instance_lock import InstanceLock
from dev_workbench.infra.memory_forge import MemoryForgeGateway
from dev_workbench.infra.paths import config_file, data_dir, ensure_private_dir
from dev_workbench.infra.session_key import SessionKeyStore
from dev_workbench.pages.base import Page
from dev_workbench.pages.copy import LAYOUT_COPY, text
from dev_workbench.pages.my_prs import MyPrsPage
from dev_workbench.pages.security import LoginCodes, attach_guard, current_csrf
from dev_workbench.services.my_prs import LocalMyPullRequestsService, MyPullRequestsService
from dev_workbench.services.session import LocalSessionService, SessionService

TEMPLATES = Jinja2Templates(
    directory=str(Path(__file__).parent / "pages" / "components" / "templates")
)
ALLOWED_HOSTS = frozenset({"127.0.0.1"})
DEFAULT_PORT = 8765
LOGIN_CODE_DIR = "login-codes"
_FAKE_ME = Account(forge="github", id="1", login="me")
_FAKE_REPO = RepoRef(forge="github", owner="octo", name="demo")
_FAKE_WHEN = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)


@dataclass(frozen=True)
class AssembledApp:
    app: FastAPI
    session: SessionService
    my_prs: MyPullRequestsService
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
    session = LocalSessionService(
        gateway,
        catalog,
        _watched_paths(config, catalog),
        _keywords(config, catalog),
    )
    clock = UtcClock()
    my_prs = LocalMyPullRequestsService(items, catalog, clock)
    mounted = (MyPrsPage(my_prs, session, clock.now), *pages)
    app = _build_web_app(data_dir, mounted)
    app.state.session_service = session
    app.state.my_prs = my_prs
    app.state.catalog = catalog
    return AssembledApp(
        app=app,
        session=session,
        my_prs=my_prs,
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


def _open_existing(assembled: AssembledApp, *, open_browser: bool) -> int:
    port = assembled.lock.read_port() or DEFAULT_PORT
    if open_browser:
        code = assembled.app.state.issue_login_code()
        webbrowser.open(f"http://127.0.0.1:{port}/login?code={code}")
    print(f"已有实例在 http://127.0.0.1:{port}")
    return 0
