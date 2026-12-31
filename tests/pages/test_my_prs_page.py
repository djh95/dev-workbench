from pathlib import Path

from fastapi.testclient import TestClient

from dev_workbench.app import assemble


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
    filtered = client.get("/my-prs/?scope=needs_me")
    assert filtered.status_code == 200
    assert "当前没有符合条件的 PR。" in filtered.text
