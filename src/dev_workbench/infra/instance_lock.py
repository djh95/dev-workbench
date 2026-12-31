from __future__ import annotations

import os
from pathlib import Path

from dev_workbench.infra.paths import ensure_private_dir, ensure_private_file


class InstanceLock:
    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir
        self._fd: int | None = None

    def acquire(self) -> bool:
        if self._fd is not None:
            return True
        ensure_private_dir(self._dir)
        fd = os.open(ensure_private_file(self._dir / "instance.lock"), os.O_RDWR)
        try:
            _flock(fd, True)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _flock(fd, False)
        finally:
            os.close(fd)

    def write_port(self, port: int) -> None:
        ensure_private_file(self._dir / "instance.port").write_text(str(port), encoding="utf-8")

    def read_port(self) -> int | None:
        path = self._dir / "instance.port"
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8").strip()
        return int(text) if text.isdigit() else None


def _flock(fd: int, acquire: bool) -> None:
    if os.name == "nt":
        msvcrt = __import__("msvcrt")
        os.lseek(fd, 0, os.SEEK_SET)
        mode = msvcrt.LK_NBLCK if acquire else msvcrt.LK_UNLCK
        msvcrt.locking(fd, mode, 1)
        return
    fcntl = __import__("fcntl")
    fcntl.flock(fd, (fcntl.LOCK_EX | fcntl.LOCK_NB) if acquire else fcntl.LOCK_UN)
