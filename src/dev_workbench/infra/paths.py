"""本机配置目录和数据目录。"""

from __future__ import annotations

import getpass
import os
import shutil
import subprocess
from pathlib import Path

from platformdirs import user_config_dir, user_data_dir

APP_NAME = "dev-workbench"
CONFIG_FILE_NAME = "config.toml"
DATABASE_FILE_NAME = "workbench.sqlite"


def config_dir() -> Path:
    """返回仓库外的本机配置目录。"""
    return Path(user_config_dir(APP_NAME, appauthor=False))


def data_dir() -> Path:
    """返回仓库外的本机数据目录。"""
    return Path(user_data_dir(APP_NAME, appauthor=False))


def config_file() -> Path:
    """返回本机 TOML 配置文件路径。"""
    return config_dir() / CONFIG_FILE_NAME


def database_file() -> Path:
    """返回本机 SQLite 库路径。"""
    return data_dir() / DATABASE_FILE_NAME


def ensure_private_dir(path: Path) -> Path:
    """创建目录，并限制为仅当前用户可访问。"""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.mkdir() if os.name == "nt" else os.mkdir(path, 0o700)
    elif not path.is_dir():
        raise NotADirectoryError(f"not a directory: {path}")
    restrict_owner_only(path, directory=True)
    return path


def ensure_private_file(path: Path) -> Path:
    """若文件不存在则按仅当前用户权限创建。"""
    if not path.exists():
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
        os.close(os.open(path, flags, 0o600))
    restrict_owner_only(path, directory=False)
    return path


def restrict_owner_only(path: Path, *, directory: bool) -> None:
    """把已有路径收紧为仅当前用户可访问。"""
    if os.name != "nt":
        os.chmod(path, 0o700 if directory else 0o600)
        return
    icacls = shutil.which("icacls")
    if icacls is None:
        raise RuntimeError("icacls is required to restrict access")
    user = getpass.getuser()
    grant = f"{user}:(OI)(CI)F" if directory else f"{user}:F"
    subprocess.run(  # noqa: S603  # 参数列表固定，路径来自本机数据目录
        [icacls, str(path), "/inheritance:r", "/grant:r", grant],
        check=True,
        capture_output=True,
    )
