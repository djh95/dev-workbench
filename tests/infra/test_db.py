import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from dev_workbench.infra.db.connection import Database, DatabaseError, open_readonly
from dev_workbench.infra.db.migrate import MigrationError, apply_migrations


def test_empty_database_upgrades(tmp_path: Path) -> None:
    database = Database(tmp_path / "workbench.sqlite")
    applied = apply_migrations(database)
    assert applied == (5, 14, 15, 16, 17, 18, 19, 20)
    again = apply_migrations(database)
    assert again == ()
    versions = [
        int(row["version"])
        for row in database.connect().execute("SELECT version FROM schema_migrations")
    ]
    assert versions == [5, 14, 15, 16, 17, 18, 19, 20]


def test_migrator_accepts_noncontiguous_numbers(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "0005_first.sql").write_text(
        "CREATE TABLE first_item (id INTEGER PRIMARY KEY);\n",
        encoding="utf-8",
    )
    (migrations / "0008_later.sql").write_text(
        "CREATE TABLE later_item (id INTEGER PRIMARY KEY);\n",
        encoding="utf-8",
    )
    database = Database(tmp_path / "workbench.sqlite")
    applied = apply_migrations(database, migrations)
    assert applied == (5, 8)
    names = {
        str(row["name"])
        for row in database.connect().execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert "first_item" in names
    assert "later_item" in names


def test_connections_are_thread_isolated(tmp_path: Path) -> None:
    database = Database(tmp_path / "workbench.sqlite")
    main_connection = database.connect()
    other: list[sqlite3.Connection] = []

    def capture() -> None:
        other.append(database.connect())
        database.close()

    worker = threading.Thread(target=capture)
    worker.start()
    worker.join()
    assert other[0] is not main_connection


def test_writable_connection_sets_pragmas(tmp_path: Path) -> None:
    database = Database(tmp_path / "workbench.sqlite")
    connection = database.connect()
    journal = connection.execute("PRAGMA journal_mode").fetchone()
    foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()
    busy_timeout = connection.execute("PRAGMA busy_timeout").fetchone()
    assert str(journal[0]).lower() == "wal"
    assert int(foreign_keys[0]) == 1
    assert int(busy_timeout[0]) == 5000
    with database.immediate() as tx:
        tx.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
        tx.execute("INSERT INTO sample (id) VALUES (1)")
    count = connection.execute("SELECT COUNT(*) FROM sample").fetchone()
    assert int(count[0]) == 1


def test_readonly_requires_database_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(DatabaseError, match="database file does not exist"):
        open_readonly(missing)


def test_readonly_opens_without_wal_file(tmp_path: Path) -> None:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    database.close()
    wal_path = Path(f"{database.path}-wal")
    if wal_path.exists():
        wal_path.unlink()
    readonly = open_readonly(database.path)
    with pytest.raises(sqlite3.Error):
        readonly.execute("CREATE TABLE should_fail (id INTEGER PRIMARY KEY)")
    readonly.close()


def test_writable_database_files_are_owner_only(
    tmp_path: Path, assert_owner_only: Callable[[Path, bool], None]
) -> None:
    data_dir = tmp_path / "data"
    database = Database(data_dir / "workbench.sqlite")
    database.connect()
    assert_owner_only(data_dir, True)
    assert_owner_only(database.path, False)
    wal_path = Path(f"{database.path}-wal")
    if wal_path.exists():
        assert_owner_only(wal_path, False)


def test_readonly_does_not_write(tmp_path: Path) -> None:
    database = Database(tmp_path / "workbench.sqlite")
    apply_migrations(database)
    wal_path = Path(f"{database.path}-wal")
    assert wal_path.is_file()
    readonly = open_readonly(database.path)
    with pytest.raises(sqlite3.Error):
        readonly.execute("CREATE TABLE should_fail (id INTEGER PRIMARY KEY)")
    readonly.close()


def test_duplicate_migration_numbers_are_rejected(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "0005_one.sql").write_text("SELECT 1;\n", encoding="utf-8")
    (migrations / "0005_two.sql").write_text("SELECT 1;\n", encoding="utf-8")
    database = Database(tmp_path / "workbench.sqlite")
    with pytest.raises(MigrationError, match="duplicate migration number"):
        apply_migrations(database, migrations)
