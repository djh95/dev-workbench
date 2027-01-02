import re
import time
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from dev_workbench.app import assemble
from dev_workbench.domain.ports import SyncStatus
from dev_workbench.domain.shared.enums import ScopeName

_KEYBOARD = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "dev_workbench"
    / "pages"
    / "components"
    / "static"
    / "keyboard.js"
)


def _login(client: TestClient, assembled_app: object) -> None:
    code = assembled_app.state.issue_login_code()  # type: ignore[attr-defined]
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303


def _token(client: TestClient) -> str:
    page = client.get("/inbox/")
    matched = re.search(r'name="csrf-token" content="([^"]+)"', page.text)
    assert matched is not None
    return matched.group(1)


def _post(client: TestClient, path: str) -> Response:
    posted = client.post(
        path,
        headers={
            "origin": "http://127.0.0.1",
            "x-csrf-token": _token(client),
            "referer": "http://127.0.0.1/inbox/",
        },
        follow_redirects=False,
    )
    assert isinstance(posted, Response)
    return posted


def test_inbox_shows_sync_progress_and_retry(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    assembled.app.state.sync_states.record(
        "1",
        SyncStatus(
            scope=ScopeName.AUTHORED,
            last_success_at=datetime(2027, 1, 2, 3, 0, tzinfo=UTC),
            fetched=2,
            progress_total=5,
            retry_at=datetime(2027, 1, 2, 3, 10, tzinfo=UTC),
            running=True,
        ),
    )
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    page = client.get("/inbox/")
    assert page.status_code == 200
    assert "同步状态" in page.text
    assert "authored" in page.text
    assert "2/5" in page.text
    assert "限流重试" in page.text
    assert "2027-01-02T03:10:00+00:00" in page.text
    assert "data-inbox-row" in page.text
    assert "/static/keyboard.js" in page.text


def test_refresh_requests_sync_and_rejects_missing_csrf(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    _login(client, assembled.app)
    denied = client.post("/inbox/refresh", follow_redirects=False)
    assert denied.status_code in {403, 400}
    refreshed = _post(client, "/inbox/refresh")
    assert refreshed.status_code == 303
    deadline = time.monotonic() + 2
    statuses = assembled.app.state.sync.status()
    while time.monotonic() < deadline and not statuses:
        time.sleep(0.05)
        statuses = assembled.app.state.sync.status()
    assert statuses
    page = client.get("/inbox/")
    assert "detail_refresh" in page.text or "进行中" in page.text or "上次成功" in page.text


def test_keyboard_script_ignores_ime_composition() -> None:
    source = _KEYBOARD.read_text(encoding="utf-8")
    assert "compositionstart" in source
    assert "isComposing" in source
    assert "event.keyCode === 229" in source
    assert 'event.key === "s"' in source
    assert 'event.key === "z"' in source
