from pathlib import Path

from fastapi.testclient import TestClient

from dev_workbench.app import assemble

_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "dev_workbench"
    / "pages"
    / "components"
    / "static"
    / "csrf.js"
)


def test_csrf_script_keeps_submit_handler_after_result_page() -> None:
    source = _SCRIPT.read_text(encoding="utf-8")
    assert "document.write" not in source
    assert "X-CSRF-Token" in source
    assert 'document.addEventListener("submit"' in source
    assert "replaceChild" in source
    assert 'form.getAttribute("action")' in source
    assert "fetch(form.action" not in source


def test_session_result_page_keeps_csrf_script_and_follow_up_form(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    code = assembled.app.state.issue_login_code()
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303
    script = client.get("/static/csrf.js")
    assert script.status_code == 200
    assert "document.write" not in script.text
    assert "X-CSRF-Token" in script.text
    assert 'form.getAttribute("action")' in script.text
    page = client.get("/my-prs/")
    token = page.text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
    opened = client.post(
        "/my-prs/session",
        data={"repo": "octo/demo", "number": "1", "action": "open"},
        headers={"origin": "http://127.0.0.1", "x-csrf-token": token},
    )
    assert opened.status_code == 200
    assert 'name="csrf-token"' in opened.text
    assert 'src="/static/csrf.js"' in opened.text
    blocked = client.post(
        "/my-prs/session",
        data={
            "repo": "octo/demo",
            "number": "1",
            "action": "open",
            "entry": "cursor-editor",
        },
        headers={"origin": "http://127.0.0.1"},
    )
    assert blocked.status_code == 403
    continued = client.post(
        "/my-prs/session",
        data={
            "repo": "octo/demo",
            "number": "1",
            "action": "open",
            "entry": "cursor-editor",
        },
        headers={"origin": "http://127.0.0.1", "x-csrf-token": token},
    )
    assert continued.status_code == 200
    assert "旧会话仍在运行" in continued.text
    assert 'method="post"' in continued.text
    retry = client.post(
        "/my-prs/session",
        data={
            "repo": "octo/demo",
            "number": "1",
            "action": "open",
            "entry": "cursor-editor",
            "close_old": "1",
        },
        headers={"origin": "http://127.0.0.1", "x-csrf-token": token},
    )
    assert retry.status_code == 200
    assert "已打开会话。" in retry.text
