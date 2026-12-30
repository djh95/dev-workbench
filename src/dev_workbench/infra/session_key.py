"""在数据目录持久化会话签名密钥。"""

from __future__ import annotations

import os
import secrets
import shutil
import stat
import subprocess
from pathlib import Path

KEY_FILE_NAME = "session.key"
KEY_BYTES = 32
DIR_MODE = stat.S_IRWXU
FILE_MODE = stat.S_IRUSR | stat.S_IWUSR


class SessionKeyStore:
    """读取或创建会话签名密钥，并限制为当前用户可访问。"""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir

    def signing_key(self) -> bytes:
        _ensure_private_dir(self._data_dir)
        path = self._data_dir / KEY_FILE_NAME
        if path.exists():
            _restrict_owner_only(path, directory=False)
            return path.read_bytes()
        return _create_private_key(path)


def _ensure_private_dir(path: Path) -> None:
    if path.exists():
        _restrict_owner_only(path, directory=True)
        return
    if os.name == "nt":
        path.mkdir(parents=True, exist_ok=True)
        _restrict_windows_acl(path)
        return
    old_umask = os.umask(0o077)
    try:
        path.mkdir(parents=True, exist_ok=True, mode=DIR_MODE)
    finally:
        os.umask(old_umask)
    os.chmod(path, DIR_MODE)


def _create_private_key(path: Path) -> bytes:
    key = secrets.token_bytes(KEY_BYTES)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if os.name == "nt":
        fd = os.open(path, flags)
        try:
            _restrict_windows_acl(path)
            os.write(fd, key)
        finally:
            os.close(fd)
        return key
    old_umask = os.umask(0o077)
    try:
        fd = os.open(path, flags, FILE_MODE)
    finally:
        os.umask(old_umask)
    try:
        os.chmod(path, FILE_MODE)
        os.write(fd, key)
    finally:
        os.close(fd)
    return key


def _restrict_owner_only(path: Path, *, directory: bool) -> None:
    if os.name == "nt":
        _restrict_windows_acl(path)
        return
    os.chmod(path, DIR_MODE if directory else FILE_MODE)


def _restrict_windows_acl(path: Path) -> None:
    icacls = shutil.which("icacls")
    if icacls is None:
        raise RuntimeError("icacls is required to restrict session key access")
    user = os.environ.get("USERNAME") or os.getlogin()
    command = [
        icacls,
        str(path),
        "/inheritance:r",
        "/grant:r",
        f"{user}:(OI)(CI)F" if path.is_dir() else f"{user}:F",
    ]
    subprocess.run(  # noqa: S603  # 参数列表固定，路径来自本机数据目录
        command, check=True, capture_output=True
    )
