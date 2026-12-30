from collections.abc import Callable
from pathlib import Path

from dev_workbench.infra.paths import (
    config_file,
    database_file,
    ensure_private_dir,
    ensure_private_file,
)


def test_config_and_database_live_outside_repo() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    assert repo_root not in config_file().resolve().parents
    assert repo_root not in database_file().resolve().parents


def test_ensure_private_dir_creates_directory(
    tmp_path: Path, assert_owner_only: Callable[[Path, bool], None]
) -> None:
    target = tmp_path / "private"
    created = ensure_private_dir(target)
    assert created.is_dir()
    assert_owner_only(created, True)


def test_ensure_private_file_creates_owner_only_file(
    tmp_path: Path, assert_owner_only: Callable[[Path, bool], None]
) -> None:
    target = tmp_path / "secret"
    created = ensure_private_file(target)
    assert created.is_file()
    assert_owner_only(created, False)
