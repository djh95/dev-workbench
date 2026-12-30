"""按编号记录、支持非连续编号的 SQLite 迁移器。"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from dev_workbench.infra.db.connection import Database

_MIGRATION_NAME_RE = re.compile(r"^([0-9]+)_.*\.sql$")


class MigrationError(Exception):
    """迁移无法执行。"""


def default_migrations_dir() -> Path:
    """返回迁移文件目录。开发时用仓库根目录，安装后用包内目录。"""
    packaged = Path(__file__).resolve().parent / "migrations"
    if packaged.is_dir():
        return packaged
    return Path(__file__).resolve().parents[4] / "migrations"


def apply_migrations(database: Database, migrations_dir: Path | None = None) -> tuple[int, ...]:
    """把空库或已有库升级到当前迁移集。返回本次新应用的编号。"""
    directory = default_migrations_dir() if migrations_dir is None else migrations_dir
    pending = _load_migrations(directory)
    connection = database.connect()
    _ensure_registry(connection)
    applied = _applied_versions(connection)
    newly_applied: list[int] = []
    for version, path in pending:
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        try:
            connection.execute("BEGIN IMMEDIATE")
            for statement in _sql_statements(sql):
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version) VALUES (?)",
                (version,),
            )
            connection.execute("COMMIT")
        except sqlite3.Error as err:
            connection.execute("ROLLBACK")
            raise MigrationError(f"migration {version} failed: {path.name}") from err
        newly_applied.append(version)
    return tuple(newly_applied)


def _load_migrations(directory: Path) -> tuple[tuple[int, Path], ...]:
    if not directory.is_dir():
        raise MigrationError(f"migrations directory does not exist: {directory}")
    found: dict[int, Path] = {}
    for path in sorted(directory.iterdir()):
        match = _MIGRATION_NAME_RE.match(path.name)
        if match is None:
            continue
        version = int(match.group(1))
        if version in found:
            raise MigrationError(f"duplicate migration number: {version}")
        found[version] = path
    return tuple((version, found[version]) for version in sorted(found))


def _ensure_registry(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY
        )
        """
    )


def _applied_versions(connection: sqlite3.Connection) -> frozenset[int]:
    rows = connection.execute("SELECT version FROM schema_migrations").fetchall()
    return frozenset(int(row["version"]) for row in rows)


def _sql_statements(sql: str) -> tuple[str, ...]:
    statements: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or stripped == "":
            continue
        current.append(line)
        if stripped.endswith(";"):
            statements.append("\n".join(current))
            current = []
    if current:
        statements.append("\n".join(current))
    return tuple(statements)
