"""本机配置目录和数据目录。"""

from __future__ import annotations

import os
import stat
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
    """创建目录；POSIX 上仅当前用户可访问。"""
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        path.chmod(stat.S_IRWXU)
    return path
