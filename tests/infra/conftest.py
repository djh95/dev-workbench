import getpass
import os
import shutil
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

OwnerOnlyCheck = Callable[[Path, bool], None]


@pytest.fixture
def assert_owner_only() -> OwnerOnlyCheck:
    def check(path: Path, directory: bool) -> None:
        if os.name == "nt":
            icacls = shutil.which("icacls")
            assert icacls is not None
            completed = subprocess.run(  # noqa: S603  # 测试只读取本机 ACL
                [icacls, str(path)],
                check=True,
                capture_output=True,
                text=True,
            )
            listing = completed.stdout
            assert getpass.getuser() in listing
            assert "Everyone" not in listing
            assert "BUILTIN\\Users" not in listing
            return
        expected = 0o700 if directory else 0o600
        assert stat.S_IMODE(path.stat().st_mode) == expected

    return check
