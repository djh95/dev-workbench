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


def test_broken_toml_has_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[[[", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_local_config(path)
