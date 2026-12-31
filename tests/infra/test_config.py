from pathlib import Path

import pytest

from dev_workbench.infra.config import ConfigError, default_config, load_local_config


def test_missing_file_uses_defaults(tmp_path: Path) -> None:
    loaded = load_local_config(tmp_path / "missing.toml")
    assert loaded == default_config()
    assert loaded.keywords_enabled is False
    assert loaded.backup_enabled is False
    assert loaded.repositories == ()


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("unknown = 1\n", "unknown key in top-level: unknown"),
        ("[keywords]\nextra = true\n", "unknown key in keywords: extra"),
        ("[backup]\nrepo = 'x'\n", "unknown key in backup: repo"),
        ("keywords = 1\n", "keywords must be a table"),
        ("[keywords]\nenabled = 'yes'\n", "keywords.enabled must be a boolean"),
        ("[[repositories]]\nfull_name = 'nopath'\n", "full_name must be owner/name"),
        (
            "[[repositories]]\nfull_name = 'a/b'\n[[repositories]]\nfull_name = 'a/b'\n",
            "duplicate repository",
        ),
    ],
)
def test_invalid_config_is_rejected(tmp_path: Path, text: str, match: str) -> None:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load_local_config(path)


def test_valid_config_is_loaded(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[[repositories]]
full_name = "owner/repo"
paths = ["src/", "docs/"]

[keywords]
enabled = true
items = ["workbench"]

[backup]
enabled = true
""",
        encoding="utf-8",
    )
    loaded = load_local_config(path)
    assert loaded.repositories[0].full_name == "owner/repo"
    assert loaded.repositories[0].paths == ("src/", "docs/")
    assert loaded.keywords_enabled is True
    assert loaded.keywords == ("workbench",)
    assert loaded.backup_enabled is True
    assert loaded.default_entry == ""
    assert loaded.repositories[0].local_dir == ""
    assert loaded.repositories[0].agent_entry == ""
    assert loaded.repositories[0].allow_external_model is False


def test_session_keys_are_loaded(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[[repositories]]
full_name = "owner/repo"
local_dir = "/work/demo"
agent_entry = "cursor-cli"
allow_external_model = true

[agents]
default_entry = "cursor-editor"
""",
        encoding="utf-8",
    )
    loaded = load_local_config(path)
    assert loaded.default_entry == "cursor-editor"
    assert loaded.repositories[0].local_dir == "/work/demo"
    assert loaded.repositories[0].agent_entry == "cursor-cli"
    assert loaded.repositories[0].allow_external_model is True


def test_unknown_session_key_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[agents]\nextra = 'x'\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown key in agents: extra"):
        load_local_config(path)


def test_allow_external_model_must_be_boolean(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        "[[repositories]]\nfull_name = 'a/b'\nallow_external_model = 'yes'\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="allow_external_model must be a boolean"):
        load_local_config(path)


def test_broken_toml_has_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[[[", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_local_config(path)
