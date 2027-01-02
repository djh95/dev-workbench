import re
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from dev_workbench.app import assemble

_ITEM = {
    "forge": "github",
    "owner": "octo",
    "name": "demo",
    "kind": "pull_request",
    "number": "1",
}


def _login(client: TestClient, app_state: object) -> None:
    code = app_state.issue_login_code()  # type: ignore[attr-defined]
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303


def _token(client: TestClient) -> str:
    page = client.get("/inbox/")
    matched = re.search(r'name="csrf-token" content="([^"]+)"', page.text)
    assert matched is not None
    return matched.group(1)


def _post(client: TestClient, path: str, data: dict[str, str]) -> Response:
    posted = client.post(
        path,
        data=data,
        headers={
            "origin": "http://127.0.0.1",
            "x-csrf-token": _token(client),
            "referer": "http://127.0.0.1/inbox/",
        },
        follow_redirects=False,
    )
    assert isinstance(posted, Response)
    return posted


def test_inbox_page_shows_reason_and_collapses_watch(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app.state)
    page = client.get("/inbox/")
    assert page.status_code == 200
    assert "收件箱" in page.text
    assert "假数据 PR" in page.text
    assert "为什么在这里" in page.text
    assert "我参与的" in page.text
    assert "值得一看" in page.text
    assert "<details>" in page.text
    assert 'href="https://example.com/octo/demo/pull/1"' in page.text
    assert "已读" in page.text
    assert "已隐藏 / 已延后" in page.text


def test_inbox_actions_hide_restore_and_undo(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app.state)
    denied = client.post("/inbox/dismiss", data=_ITEM, follow_redirects=False)
    assert denied.status_code in {403, 400}
    dismissed = _post(client, "/inbox/dismiss", _ITEM)
    assert dismissed.status_code == 303
    assert "假数据 PR" not in client.get("/inbox/").text
    assert "假数据 PR" in client.get("/inbox/?hidden=1").text
    restored = _post(client, "/inbox/restore", _ITEM)
    assert restored.status_code == 303
    assert "假数据 PR" in client.get("/inbox/").text
    seen = _post(client, "/inbox/seen", _ITEM)
    assert seen.status_code == 303
    assert "undo=" in seen.headers["location"]
    assert "假数据 PR" not in client.get("/inbox/").text
    token = seen.headers["location"].split("undo=", 1)[1]
    undone = _post(client, "/inbox/undo", {"token": token})
    assert undone.status_code == 303
    assert "假数据 PR" in client.get("/inbox/").text


def test_irrelevant_records_signals_and_snooze_hides(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app.state)
    irrelevant = _post(client, "/inbox/irrelevant", {**_ITEM, "signals": "participated"})
    assert irrelevant.status_code == 303
    assert "假数据 PR" in client.get("/inbox/?hidden=1").text
    _post(client, "/inbox/restore", _ITEM)
    snoozed = _post(client, "/inbox/snooze", {**_ITEM, "until": ""})
    assert snoozed.status_code == 303
    assert "假数据 PR" not in client.get("/inbox/").text
    assert "假数据 PR" in client.get("/inbox/?hidden=1").text
