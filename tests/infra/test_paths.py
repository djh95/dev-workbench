from pathlib import Path

from dev_workbench.infra.paths import (
    config_file,
    database_file,
    ensure_private_dir,
)


def test_config_and_database_live_outside_repo() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    assert repo_root not in config_file().resolve().parents
    assert repo_root not in database_file().resolve().parents


def test_ensure_private_dir_creates_directory(tmp_path: Path) -> None:
    target = tmp_path / "private"
    created = ensure_private_dir(target)
    assert created.is_dir()
