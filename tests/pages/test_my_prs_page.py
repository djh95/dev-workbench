from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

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


def test_view_shows_remind_text() -> None:
    now = datetime(2026, 12, 31, tzinfo=UTC)
    stale = build_view((_card(url="https://example.com/1", remind=True),), MyPrQuery(), now)
    fresh = build_view((_card(url="https://example.com/1"),), MyPrQuery(), now)
    assert stale.rows[0].remind == "需催办"
    assert fresh.rows[0].remind == ""
