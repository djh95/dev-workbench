from pathlib import Path

from fastapi.testclient import TestClient

from dev_workbench.app import assemble


def _login(client: TestClient, app_state: object) -> None:
    code = app_state.issue_login_code()  # type: ignore[attr-defined]
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303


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
    assert "已读" not in page.text
    assert "已隐藏 / 已延后" not in page.text
