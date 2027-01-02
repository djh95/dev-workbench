from pathlib import Path

from fastapi.testclient import TestClient

from dev_workbench.app import assemble
from dev_workbench.infra.catalog import ConfiguredCatalog
from dev_workbench.infra.config import parse_local_config


def test_catalog_is_built_from_config(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '[[repositories]]\nfull_name = "octo/demo"\npaths = ["src"]\n',
        encoding="utf-8",
    )
    assembled = assemble(data_dir=tmp_path / "data", config_path=config_path)
    repos = assembled.catalog.repos()
    assert len(repos) == 1
    assert repos[0].owner == "octo"
    assert repos[0].name == "demo"
    viewer = assembled.session.current_viewer()
    assert viewer.me.login == "me"
    cards = assembled.my_prs.list(viewer)
    assert len(cards) == 1
    assert cards[0].title == "假数据 PR"
    inbox = assembled.inbox.inbox(viewer)
    assert any(entry.card.title == "假数据 PR" for entry in inbox)


def test_assembled_app_serves_home_with_fake_data(tmp_path: Path) -> None:
    assembled = assemble(data_dir=tmp_path / "data", config_path=tmp_path / "missing.toml")
    client = TestClient(assembled.app, base_url="http://127.0.0.1")
    code = assembled.app.state.issue_login_code()
    login = client.get(f"/login?code={code}", follow_redirects=False)
    assert login.status_code == 303
    home = client.get("/")
    assert home.status_code == 200


def test_configured_catalog_returns_default_policy() -> None:
    catalog = ConfiguredCatalog(parse_local_config({}))
    assert catalog.repos() == ()
