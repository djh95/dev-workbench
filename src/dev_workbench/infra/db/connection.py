"""按线程隔离的 SQLite 连接。"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from dev_workbench.infra.paths import ensure_private_dir, ensure_private_file, restrict_owner_only

BUSY_TIMEOUT_MS = 5000
_SIDECAR_SUFFIXES = ("-wal", "-shm")


class DatabaseError(Exception):
    """数据库无法按约定打开。"""


class Database:
    """每个线程持有自己的可写连接。"""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._local = threading.local()

    @property
    def path(self) -> Path:
        return self._path

    def connect(self) -> sqlite3.Connection:
        """返回当前线程的可写连接。"""
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = _open_writable(self._path)
            self._local.connection = connection
        return connection

    @contextmanager
    def immediate(self) -> Iterator[sqlite3.Connection]:
        """开启 BEGIN IMMEDIATE 写事务。"""
        connection = self.connect()
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
        except Exception:
            connection.execute("ROLLBACK")
            raise
        else:
            connection.execute("COMMIT")

    def close(self) -> None:
        """关闭当前线程的连接。"""
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            connection.close()
            self._local.connection = None


def open_readonly(path: Path) -> sqlite3.Connection:
    """只读打开库。库文件不存在时失败；没有 WAL 时仍只读打开，不改成可写连接。"""
    if not path.is_file():
        raise DatabaseError(f"database file does not exist: {path}")
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    _apply_common_pragmas(connection)
    connection.execute("PRAGMA query_only = ON")
    return connection


class ReadonlyDatabase(Database):
    """只读连接。查询走只读打开，写入直接失败。"""

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self._readonly = open_readonly(path)

    def connect(self) -> sqlite3.Connection:
        return self._readonly

    @contextmanager
    def immediate(self) -> Iterator[sqlite3.Connection]:
        raise DatabaseError("readonly database cannot write")
        yield self._readonly  # pragma: no cover

    def close(self) -> None:
        self._readonly.close()


def _open_writable(path: Path) -> sqlite3.Connection:
    ensure_private_dir(path.parent)
    ensure_private_file(path)
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA journal_mode = WAL")
    _apply_common_pragmas(connection)
    restrict_owner_only(path, directory=False)
    for suffix in _SIDECAR_SUFFIXES:
        sidecar = Path(f"{path}{suffix}")
        if sidecar.is_file():
            restrict_owner_only(sidecar, directory=False)
    return connection


def _apply_common_pragmas(connection: sqlite3.Connection) -> None:
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.row_factory = sqlite3.Row
