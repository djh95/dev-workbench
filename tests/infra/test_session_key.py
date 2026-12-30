"""会话密钥落盘与权限。"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

from dev_workbench.infra.session_key import KEY_FILE_NAME, SessionKeyStore


def test_session_key_is_stable_across_store_instances(tmp_path: Path) -> None:
    first = SessionKeyStore(tmp_path).signing_key()
    second = SessionKeyStore(tmp_path).signing_key()
    assert first == second
    assert (tmp_path / KEY_FILE_NAME).read_bytes() == first


def test_session_key_is_owner_only_on_posix(tmp_path: Path) -> None:
    SessionKeyStore(tmp_path).signing_key()
    if os.name == "nt":
        return
    key_mode = stat.S_IMODE((tmp_path / KEY_FILE_NAME).stat().st_mode)
    dir_mode = stat.S_IMODE(tmp_path.stat().st_mode)
    assert key_mode == 0o600
    assert dir_mode == 0o700


def test_session_key_is_owner_only_on_windows(tmp_path: Path) -> None:
    SessionKeyStore(tmp_path).signing_key()
    if os.name != "nt":
        return
    icacls = shutil.which("icacls")
    assert icacls is not None
    completed = subprocess.run(  # noqa: S603  # 测试只读取本机 ACL
        [icacls, str(tmp_path / KEY_FILE_NAME)],
        check=True,
        capture_output=True,
        text=True,
    )
    listing = completed.stdout
    assert "Everyone" not in listing
    assert "BUILTIN\\Users" not in listing
