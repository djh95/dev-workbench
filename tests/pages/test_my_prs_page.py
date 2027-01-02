import re
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient
from httpx import Response

from dev_workbench.app import assemble
from dev_workbench.domain.shared.enums import ItemKind, Turn
from dev_workbench.domain.shared.values import ItemRef, Reason, RepoRef
from dev_workbench.pages.my_prs.view_model import build_view
from dev_workbench.services.my_prs import ItemCard, MyPrQuery


def test_my_prs_page_renders_fake_data(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    code = assembled.app.state.issue_login_code()
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303
    page = client.get("/my-prs/")
    assert page.status_code == 200
    assert "我的 PR" in page.text
    assert "假数据 PR" in page.text
    assert "同步中" in page.text
    assert "打开会话" in page.text
    assert "创建新会话" in page.text
    assert "查看历史会话" in page.text
    assert "用其他工具创建新会话" in page.text
    assert "cursor-editor" in page.text
    assert 'value="cursor-cli"' not in page.text
    filtered = client.get("/my-prs/?scope=needs_me")
    assert filtered.status_code == 200
    assert "当前没有符合条件的 PR。" in filtered.text


def _card(*, url: str, remind: bool = False) -> ItemCard:
    when = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    return ItemCard(
        ref=ItemRef(
            repo=RepoRef(forge="github", owner="octo", name="demo"),
            kind=ItemKind.PULL_REQUEST,
            number=1,
        ),
        title="t",
        url=url,
        status="waiting_review",
        turn=Turn.REVIEWER,
        reasons=(Reason(code="waiting_review"),),
        since=when,
        updated_at=when,
        needs_review_remind=remind,
    )


def test_view_rejects_non_https_links() -> None:
    view = build_view(
        (_card(url="http://example.com/1"),), MyPrQuery(), datetime(2026, 12, 31, tzinfo=UTC)
    )
    assert view.rows[0].url is None
    safe = build_view(
        (_card(url="https://example.com/1"),), MyPrQuery(), datetime(2026, 12, 31, tzinfo=UTC)
    )
    assert safe.rows[0].url == "https://example.com/1"


def _login(client: TestClient, assembled_app: FastAPI) -> None:
    code = assembled_app.state.issue_login_code()
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303


def _csrf(client: TestClient) -> str:
    page = client.get("/my-prs/")
    matched = re.search(r'name="csrf-token" content="([^"]+)"', page.text)
    assert matched is not None
    return matched.group(1)


def _post_session(
    client: TestClient, data: dict[str, str], *, origin: str | None = "http://127.0.0.1"
) -> Response:
    headers = {"x-csrf-token": _csrf(client)}
    if origin is not None:
        headers["origin"] = origin
    response = client.post("/my-prs/session", data=data, headers=headers)
    assert isinstance(response, Response)
    return response


def test_open_session_requires_origin_and_csrf(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    denied = client.post(
        "/my-prs/session",
        data={"repo": "octo/demo", "number": "1", "action": "open"},
    )
    assert denied.status_code == 403
    opened = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "open"})
    assert opened.status_code == 200
    assert "已打开会话。" in opened.text


def test_open_other_entry_continues_after_close_old(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    opened = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "open"})
    assert "已打开会话。" in opened.text
    blocked = _post_session(
        client,
        {"repo": "octo/demo", "number": "1", "action": "open", "entry": "cursor-editor"},
    )
    assert "旧会话仍在运行" in blocked.text
    assert 'name="entry" value="cursor-editor"' in blocked.text
    continued = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "open",
            "entry": "cursor-editor",
            "close_old": "1",
        },
    )
    assert "已打开会话。" in continued.text
    assert "旧会话仍在运行" not in continued.text


def _open_cli(client: TestClient) -> None:
    opened = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "open"})
    assert "已打开会话。" in opened.text


def test_create_new_asks_to_close_running_session(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    _open_cli(client)
    blocked = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "create_new"})
    assert "旧会话仍在运行" in blocked.text
    assert 'name="action" value="create_new"' in blocked.text
    history = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "history"})
    assert "历史会话" in history.text
    assert "mem-1" in history.text
    assert "当前" in history.text


def test_continue_with_other_tool_keeps_entry_after_close_old(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    _open_cli(client)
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
    history = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "history"})
    assert "cursor-editor" in history.text
    assert "mem-2" in history.text


def test_create_new_other_keeps_entry_after_close_old(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    _open_cli(client)
    blocked = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "create_new_other",
            "entry": "cursor-editor",
        },
    )
    assert "旧会话仍在运行" in blocked.text
    created = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "create_new_other",
            "entry": "cursor-editor",
            "close_old": "1",
        },
    )
    assert "已打开会话。" in created.text
    history = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "history"})
    assert "cursor-editor" in history.text
    assert "mem-2" in history.text


def test_restore_history_keeps_session_after_close_old(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    _open_cli(client)
    _post_session(
        client,
        {"repo": "octo/demo", "number": "1", "action": "create_new", "close_old": "1"},
    )
    blocked = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "restore_history",
            "entry": "cursor-cli",
            "session_id": "mem-1",
        },
    )
    assert "旧会话仍在运行" in blocked.text
    assert 'name="session_id" value="mem-1"' in blocked.text
    restored = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "restore_history",
            "entry": "cursor-cli",
            "session_id": "mem-1",
            "close_old": "1",
        },
    )
    assert "已恢复会话。" in restored.text or "会话已在运行" in restored.text
    history = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "history"})
    assert "mem-1 当前" in history.text
    assert "mem-2 当前" not in history.text


def test_other_tool_menu_hides_current_entry(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    _open_cli(client)
    page = client.get("/my-prs/")
    assert "cursor-editor" in page.text
    assert 'value="cursor-cli"' not in page.text
    _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "continue_with",
            "entry": "cursor-editor",
            "close_old": "1",
        },
    )
    switched = client.get("/my-prs/")
    assert "cursor-cli" in switched.text
    assert 'value="cursor-editor"' not in switched.text


def test_other_tool_menu_hidden_without_another_entry() -> None:
    view = build_view(
        (_card(url="https://example.com/1"),),
        MyPrQuery(),
        datetime(2026, 12, 31, tzinfo=UTC),
        {("octo/demo", 1): ()},
    )
    assert view.rows[0].other_entries == ()
    shown = build_view(
        (_card(url="https://example.com/1"),),
        MyPrQuery(),
        datetime(2026, 12, 31, tzinfo=UTC),
        {("octo/demo", 1): ("cursor-editor",)},
    )
    assert shown.rows[0].other_entries == ("cursor-editor",)
    pages = Path(__file__).parents[2] / "src/dev_workbench/pages"
    templates = Jinja2Templates(
        directory=[str(pages / "my_prs" / "templates"), str(pages / "components" / "templates")]
    )
    hidden_html = templates.get_template("list.html").render(
        {
            "view": view,
            "query": MyPrQuery(),
            "request": None,
            "title": "",
            "brand": "",
            "csrf_token": "",
        }
    )
    shown_html = templates.get_template("list.html").render(
        {
            "view": shown,
            "query": MyPrQuery(),
            "request": None,
            "title": "",
            "brand": "",
            "csrf_token": "",
        }
    )
    assert "用其他工具创建新会话" not in hidden_html
    assert "用其他工具继续" not in hidden_html
    assert "用其他工具创建新会话" in shown_html
    assert "cursor-editor" in shown_html


def test_create_new_retries_after_registering_work_dir(tmp_path: Path) -> None:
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
    _login(client, assembled.app)
    blocked = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "create_new"})
    assert "请先登记本机工作目录。" in blocked.text
    assert 'name="retry_action" value="create_new"' in blocked.text
    work = tmp_path / "picked"
    work.mkdir()
    created = _post_session(
        client,
        {
            "repo": "octo/demo",
            "number": "1",
            "action": "register_work_dir",
            "retry_action": "create_new",
            "work_dir": str(work),
        },
    )
    assert "已打开会话。" in created.text
    history = _post_session(client, {"repo": "octo/demo", "number": "1", "action": "history"})
    assert "mem-1" in history.text
    assert "当前" in history.text


def _hide_post(client: TestClient, path: str, data: dict[str, str]) -> Response:
    posted = client.post(
        path,
        data=data,
        headers={
            "origin": "http://127.0.0.1",
            "x-csrf-token": _csrf(client),
            "referer": "http://127.0.0.1/my-prs/",
        },
        follow_redirects=False,
    )
    assert isinstance(posted, Response)
    return posted


def test_hide_restore_and_undo(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    item = {
        "forge": "github",
        "owner": "octo",
        "name": "demo",
        "kind": "pull_request",
        "number": "1",
    }
    denied = client.post("/my-prs/hide", data=item, follow_redirects=False)
    assert denied.status_code in {403, 400}
    hidden = _hide_post(client, "/my-prs/hide", item)
    assert hidden.status_code == 303
    assert "undo=" in hidden.headers["location"]
    assert "假数据 PR" not in client.get("/my-prs/").text
    assert "假数据 PR" in client.get("/my-prs/?hidden=1").text
    restored = _hide_post(client, "/my-prs/restore", item)
    assert restored.status_code == 303
    assert "假数据 PR" in client.get("/my-prs/").text
    hidden_again = _hide_post(client, "/my-prs/hide", item)
    token = hidden_again.headers["location"].split("undo=", 1)[1]
    undone = _hide_post(client, "/my-prs/undo", {"token": token})
    assert undone.status_code == 303
    assert "假数据 PR" in client.get("/my-prs/").text


def test_view_shows_remind_text() -> None:
    now = datetime(2026, 12, 31, tzinfo=UTC)
    stale = build_view((_card(url="https://example.com/1", remind=True),), MyPrQuery(), now)
    fresh = build_view((_card(url="https://example.com/1"),), MyPrQuery(), now)
    assert stale.rows[0].remind == "需催办"
    assert fresh.rows[0].remind == ""
