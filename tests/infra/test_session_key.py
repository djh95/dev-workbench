"""会话密钥落盘与权限。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from dev_workbench.infra.session_key import KEY_FILE_NAME, SessionKeyStore


def test_session_key_is_stable_across_store_instances(tmp_path: Path) -> None:
    first = SessionKeyStore(tmp_path).signing_key()
    second = SessionKeyStore(tmp_path).signing_key()
    assert first == second
    assert (tmp_path / KEY_FILE_NAME).read_bytes() == first


def test_session_key_and_data_dir_are_owner_only(
    tmp_path: Path, assert_owner_only: Callable[[Path, bool], None]
) -> None:
    SessionKeyStore(tmp_path).signing_key()
    assert_owner_only(tmp_path, True)
    assert_owner_only(tmp_path / KEY_FILE_NAME, False)
