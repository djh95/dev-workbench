import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from dev_workbench.app import assemble, create_app
from dev_workbench.domain.memory import (
    FrozenClock,
    MemoryAgentSessionRepository,
    MemoryWorkItemRepository,
)
from dev_workbench.domain.memory_agents import MemoryLocalAgent
from dev_workbench.domain.memory_tracking import MemoryTrackingRepository
from dev_workbench.domain.ports import AgentEntry
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared import (
    Account,
    Activities,
    ChangedFile,
    Checks,
    CheckState,
    CommitSha,
    Fetched,
    Files,
    ItemKind,
    ItemPatch,
    ItemRef,
    ItemState,
    Mergeable,
    RepoRef,
    Reviews,
    Summary,
)
from dev_workbench.domain.shared.enums import Turn
from dev_workbench.domain.viewer import Viewer
from dev_workbench.infra.paths import ensure_private_dir
from dev_workbench.pages.review_queue import ReviewQueuePage
from dev_workbench.pages.review_queue.view_model import build_view
from dev_workbench.services.handoff import LocalHandoffService
from dev_workbench.services.item_session import LocalItemSessionService, RepoSessionConfig
from dev_workbench.services.my_prs import ItemCard
from dev_workbench.services.review import MemoryReviewService, ReviewRow
from dev_workbench.services.sync import SyncStatus

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
NOW = WHEN + timedelta(hours=1)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")


class _Catalog:
    def repos(self) -> Sequence[RepoRef]:
        return (REPO,)

    def policy(self, repo: RepoRef) -> RepoPolicy:
        return RepoPolicy(large_change_files=1)


class _Session:
    def current_viewer(self) -> Viewer:
        return Viewer(owner_id="1", me=ME, watched_paths={REPO: ("src",)})


class _Sync:
    def status(self) -> Sequence[SyncStatus]:
        return ()

    def request_run(self) -> bool:
        return False


def _login(client: TestClient, app_state: object) -> None:
    code = app_state.issue_login_code()  # type: ignore[attr-defined]
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303


def test_review_queue_page_renders_empty_assemble(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app.state)
    page = client.get("/review-queue/")
    assert page.status_code == 200
    assert "待我检视" in page.text
    assert "当前没有符合条件的 PR。" in page.text
    assert 'action="/review-queue/pin"' in page.text
    assert 'name="owner"' in page.text
    css = client.get("/static/review-queue.css")
    assert css.status_code == 200


def _patch(
    *,
    files: int = 1,
    url: str = "https://example.com/1",
    number: int = 1,
    title: str = "review me",
    path_prefix: str = "src",
) -> ItemPatch:
    return ItemPatch(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number),
        summary=Fetched(
            Summary(
                title=title,
                body="body",
                url=url,
                author=OTHER,
                state=ItemState.OPEN,
                created_at=WHEN,
                updated_at=WHEN,
                head_sha=HEAD,
                head_committed_at=WHEN,
            ),
            WHEN,
            HEAD,
        ),
        files=Fetched(
            Files(
                files=tuple(
                    ChangedFile(path=f"{path_prefix}/f{index}.py", additions=1, deletions=0)
                    for index in range(files)
                )
            ),
            WHEN,
            HEAD,
        ),
        checks=Fetched(Checks(state=CheckState.FAILED, mergeable=Mergeable.CLEAN), WHEN, HEAD),
        reviews=Fetched(Reviews(reviews=()), WHEN),
        activities=Fetched(Activities(items=()), WHEN),
    )


def _client(
    tmp_path: Path, patch: ItemPatch, extra: ItemPatch | None = None
) -> tuple[TestClient, MemoryTrackingRepository]:
    client, tracking, _agents = _session_client(tmp_path, patch, extra)
    return client, tracking


def _session_client(
    tmp_path: Path, patch: ItemPatch, extra: ItemPatch | None = None
) -> tuple[TestClient, MemoryTrackingRepository, MemoryLocalAgent]:
    items = MemoryWorkItemRepository()
    items.apply((patch,) if extra is None else (patch, extra))
    tracking = MemoryTrackingRepository()
    service = MemoryReviewService(items, tracking, _Catalog(), FrozenClock(NOW))
    work = ensure_private_dir(tmp_path / "work")
    agents = MemoryLocalAgent(
        entries=(
            AgentEntry(id="cursor-cli", can_restore=True, sends_to_external_model=True),
            AgentEntry(id="cursor-editor", can_restore=False, sends_to_external_model=True),
        )
    )
    sessions = LocalItemSessionService(
        items,
        MemoryAgentSessionRepository(),
        agents,
        FrozenClock(NOW),
        {REPO: RepoSessionConfig(str(work), "", True)},
        "cursor-cli",
    )
    page = ReviewQueuePage(
        service,
        _Session(),
        FrozenClock(NOW).now,
        sessions,
        LocalHandoffService(items, _Catalog(), FrozenClock(NOW), service),
        _Sync(),
    )
    app = create_app(tmp_path / "data", pages=[page])
    client = TestClient(app, base_url="http://127.0.0.1")
    _login(client, app.state)
    return client, tracking, agents


def test_page_lists_row_and_folds_large_change(tmp_path: Path) -> None:
    client, _tracking = _client(tmp_path, _patch(files=2))
    page = client.get("/review-queue/")
    assert page.status_code == 200
    assert "review me" in page.text
    assert "未检视" in page.text
    assert "src/f0.py" in page.text
    assert "失败" in page.text
    assert "大改动" in page.text
    assert "<details>" in page.text
    assert "看完了" in page.text
    assert "打开会话" in page.text
    assert "创建新会话" in page.text
    assert "查看历史会话" in page.text
    assert "cursor-editor" in page.text
    assert 'src="/static/csrf.js"' in page.text


def test_page_can_switch_to_all_scope(tmp_path: Path) -> None:
    client, _tracking = _client(tmp_path, _patch())
    mine = client.get("/review-queue/")
    assert "review me" in mine.text
    all_scope = client.get("/review-queue/?scope=all")
    assert all_scope.status_code == 200
    assert "review me" in all_scope.text
    assert "全部" in all_scope.text


def _token(client: TestClient) -> str:
    page = client.get("/review-queue/")
    matched = re.search(r'name="csrf-token" content="([^"]+)"', page.text)
    assert matched is not None
    return matched.group(1)


def _post(client: TestClient, path: str, data: dict[str, str]) -> Response:
    posted = client.post(
        path,
        data=data,
        headers={"origin": "http://127.0.0.1", "x-csrf-token": _token(client)},
        follow_redirects=False,
    )
    assert isinstance(posted, Response)
    return posted


def test_mark_requires_csrf_and_updates_status(tmp_path: Path) -> None:
    client, tracking = _client(tmp_path, _patch())
    denied = client.post(
        "/review-queue/mark",
        data={
            "forge": "github",
            "owner": "octo",
            "name": "demo",
            "number": "1",
            "mark": "done",
        },
        follow_redirects=False,
    )
    assert denied.status_code == 403
    marked = _post(
        client,
        "/review-queue/mark",
        {
            "forge": "github",
            "owner": "octo",
            "name": "demo",
            "number": "1",
            "mark": "done",
        },
    )
    assert marked.status_code == 303
    saved = tracking.get("1", ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1))
    assert saved.review_mark is not None
    hidden = client.get("/review-queue/")
    assert "当前没有符合条件的 PR。" in hidden.text
    shown = client.get("/review-queue/?scope=all")
    assert "已看完" in shown.text
    assert 'name="csrf-token"' in shown.text
    assert 'src="/static/csrf.js"' in shown.text


def test_dismiss_restore_and_pin(tmp_path: Path) -> None:
    client, tracking = _client(tmp_path, _patch())
    dismissed = _post(
        client,
        "/review-queue/dismiss",
        {"forge": "github", "owner": "octo", "name": "demo", "number": "1"},
    )
    assert dismissed.status_code == 303
    ignored = client.get("/review-queue/?scope=all")
    assert "不用我看" in ignored.text
    restored = _post(
        client,
        "/review-queue/restore",
        {"forge": "github", "owner": "octo", "name": "demo", "number": "1"},
    )
    assert restored.status_code == 303
    pinned = _post(
        client,
        "/review-queue/pin",
        {"forge": "github", "owner": "octo", "name": "demo", "number": "1", "on": "1"},
    )
    assert pinned.status_code == 303
    saved = tracking.get("1", ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1))
    assert saved.review_pinned is True


def test_pin_unlisted_pull_request_adds_it_to_queue(tmp_path: Path) -> None:
    unmatched = _patch(number=2, title="pin me", path_prefix="docs", url="https://example.com/2")
    client, tracking = _client(tmp_path, _patch(), extra=unmatched)
    before = client.get("/review-queue/")
    assert "pin me" not in before.text
    pinned = _post(
        client,
        "/review-queue/pin",
        {"forge": "github", "owner": "octo", "name": "demo", "number": "2", "on": "1"},
    )
    assert pinned.status_code == 303
    saved = tracking.get("1", ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=2))
    assert saved.review_pinned is True
    after = client.get("/review-queue/")
    assert "pin me" in after.text
    assert "取消加入" in after.text


def test_view_rejects_non_https_links() -> None:
    card = ItemCard(
        ref=ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
        title="t",
        url="http://example.com/1",
        status="unreviewed",
        turn=Turn.ME,
        reasons=(),
        since=WHEN,
        updated_at=WHEN,
    )
    row = ReviewRow(
        card=card,
        matched_files=(),
        files_complete=True,
        checks=None,
    )
    view = build_view((row,), only_mine=True, include_drafts=False, now=NOW)
    assert view.rows[0].url is None


def _post_session(client: TestClient, data: dict[str, str]) -> Response:
    posted = _post(client, "/review-queue/session", data)
    return posted


def test_open_session_requires_csrf_and_opens(tmp_path: Path) -> None:
    client, _tracking = _client(tmp_path, _patch())
    denied = client.post(
        "/review-queue/session",
        data={"repo": "octo/demo", "number": "1", "action": "open"},
        follow_redirects=False,
    )
    assert denied.status_code == 403
    opened = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "open"})
    assert opened.status_code == 200
    assert "已打开会话。" in opened.text


def test_create_new_and_history_keep_close_old_retry(tmp_path: Path) -> None:
    client, _tracking = _client(tmp_path, _patch())
    opened = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "open"})
    assert "已打开会话。" in opened.text
    blocked = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "create_new"})
    assert "旧会话仍在运行" in blocked.text
    assert 'name="action" value="create_new"' in blocked.text
    created = _post_session(
        client,
        {"repo": "octo/demo", "number": "1", "action": "create_new", "close_old": "1"},
    )
    assert "已打开会话。" in created.text
    history = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "history"})
    assert "历史会话" in history.text
    assert "mem-1" in history.text
    assert "mem-2" in history.text


def test_continue_with_other_tool_hides_current_entry(tmp_path: Path) -> None:
    client, _tracking = _client(tmp_path, _patch())
    _post_session(client, {"repo": "octo/demo", "number": "1", "action": "open"})
    page = client.get("/review-queue/")
    assert "cursor-editor" in page.text
    assert 'value="cursor-cli"' not in page.text
    blocked = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "continue_with",
            "entry": "cursor-editor",
        },
    )
    assert "旧会话仍在运行" in blocked.text
    assert 'name="entry" value="cursor-editor"' in blocked.text
    continued = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "continue_with",
            "entry": "cursor-editor",
            "close_old": "1",
        },
    )
    assert "已打开会话。" in continued.text
    switched = client.get("/review-queue/")
    assert "cursor-cli" in switched.text
    assert 'value="cursor-editor"' not in switched.text


def test_restore_failed_shows_review_handoff(tmp_path: Path) -> None:
    client, _tracking, agents = _session_client(tmp_path, _patch())
    opened = _post_session(
        client,
        {"repo": "octo/demo", "number": "1", "action": "open", "entry": "cursor-editor"},
    )
    assert "已打开会话。" in opened.text
    agents.stop("cursor-editor", "mem-1")
    failed = _post_session(
        client,
        {"repo": "octo/demo", "number": "1", "action": "open", "entry": "cursor-editor"},
    )
    assert "无法按原会话恢复。" in failed.text
    assert "复制交接文本" in failed.text
    assert "# 检视这个 PR" in failed.text
    assert "安全提醒" in failed.text
    assert "abcdef1" in failed.text


def test_register_work_dir_retries_original_menu_action(tmp_path: Path) -> None:
    missing = tmp_path / "missing-work"
    config = tmp_path / "config.toml"
    config.write_text(
        "\n".join(
            (
                "[[repositories]]",
                'full_name = "octo/demo"',
                f'local_dir = "{missing.as_posix()}"',
                "allow_external_model = true",
                "",
            )
        ),
        encoding="utf-8",
    )
    assembled = assemble(data_dir=tmp_path / "data", config_path=config)
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app.state)
    blocked = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "create_new",
            "entry": "cursor-cli",
            "close_old": "1",
        },
    )
    assert "请先登记本机工作目录。" in blocked.text
    assert 'name="retry_action" value="create_new"' in blocked.text
    assert 'name="entry" value="cursor-cli"' in blocked.text
    assert 'name="close_old" value="1"' in blocked.text
    work = tmp_path / "picked"
    work.mkdir()
    created = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "register_work_dir",
            "retry_action": "create_new",
            "entry": "cursor-cli",
            "close_old": "1",
            "work_dir": str(work),
        },
    )
    assert "已打开会话。" in created.text
    history = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "history"})
    assert "mem-1" in history.text
    assert "当前" in history.text
