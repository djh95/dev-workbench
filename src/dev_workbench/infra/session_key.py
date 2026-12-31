"""在数据目录持久化会话签名密钥。"""

from __future__ import annotations

import secrets
from pathlib import Path

from dev_workbench.infra.paths import ensure_private_dir, ensure_private_file, restrict_owner_only

KEY_FILE_NAME = "session.key"
KEY_BYTES = 32


class SessionKeyStore:
    """读取或创建会话签名密钥，并限制为当前用户可访问。"""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir

    def signing_key(self) -> bytes:
        ensure_private_dir(self._data_dir)
        path = self._data_dir / KEY_FILE_NAME
        if path.exists():
            restrict_owner_only(path, directory=False)
            key = path.read_bytes()
            if len(key) != KEY_BYTES:
                raise ValueError("session key has unexpected length")
            return key
        key = secrets.token_bytes(KEY_BYTES)
        ensure_private_file(path)
        path.write_bytes(key)
        restrict_owner_only(path, directory=False)
        return key
