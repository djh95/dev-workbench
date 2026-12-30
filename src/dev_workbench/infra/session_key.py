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


class SessionKeyStore:
    """读取或创建会话签名密钥，并限制为当前用户可访问。"""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir

    def signing_key(self) -> bytes:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        _restrict_owner_only(self._data_dir, directory=True)
        path = self._data_dir / KEY_FILE_NAME
        if path.exists():
            _restrict_owner_only(path, directory=False)
            return path.read_bytes()
        key = secrets.token_bytes(KEY_BYTES)
        path.write_bytes(key)
        _restrict_owner_only(path, directory=False)
        return key


def _restrict_owner_only(path: Path, *, directory: bool) -> None:
    if os.name == "nt":
        _restrict_windows_acl(path)
        return
    mode = stat.S_IRWXU if directory else stat.S_IRUSR | stat.S_IWUSR
    os.chmod(path, mode)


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
