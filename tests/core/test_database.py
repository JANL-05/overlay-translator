"""Pruebas de la base SQLite local."""

from __future__ import annotations

import sqlite3
import threading
from typing import TYPE_CHECKING

import pytest

from overlay_translator.core.database import (
    SCHEMA_VERSION,
    Database,
    DatabaseError,
    default_database_path,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_creates_schema_in_wal_mode(tmp_path: Path) -> None:
    db = Database(tmp_path / "sub" / "data.sqlite3")
    try:
        connection = db.connection()
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert {"translations", "history"} <= tables
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        db.close()


def test_each_thread_gets_its_own_connection(tmp_path: Path) -> None:
    db = Database(tmp_path / "data.sqlite3")
    seen: list[sqlite3.Connection] = []
    thread = threading.Thread(target=lambda: seen.append(db.connection()))
    thread.start()
    thread.join()
    try:
        assert seen[0] is not db.connection()
        assert db.connection() is db.connection()
    finally:
        db.close()


def test_reopen_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "data.sqlite3"
    db = Database(path)
    with db.connection() as connection:
        connection.execute(
            "INSERT INTO history (created_at, engine, source, translation) "
            "VALUES (1, 'e', 'a', 'b')"
        )
    db.close()
    again = Database(path)
    try:
        assert again.connection().execute("SELECT COUNT(*) FROM history").fetchone()[0] == 1
    finally:
        again.close()


def test_rejects_newer_schema(tmp_path: Path) -> None:
    path = tmp_path / "data.sqlite3"
    raw = sqlite3.connect(path)
    raw.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    raw.close()

    with pytest.raises(DatabaseError, match="más nueva"):
        Database(path)


def test_unreadable_file_raises(tmp_path: Path) -> None:
    path = tmp_path / "data.sqlite3"
    path.write_bytes(b"esto no es una base de datos" * 100)

    with pytest.raises(DatabaseError):
        Database(path)


def test_closed_database_rejects_use() -> None:
    db = Database(None)
    db.close()
    db.close()

    with pytest.raises(DatabaseError, match="cerrada"):
        db.connection()


def test_in_memory_databases_are_isolated() -> None:
    first, second = Database(None), Database(None)
    try:
        with first.connection() as connection:
            connection.execute(
                "INSERT INTO history (created_at, engine, source, translation) "
                "VALUES (1, 'e', 'a', 'b')"
            )
        count = second.connection().execute("SELECT COUNT(*) FROM history").fetchone()[0]
        assert count == 0
    finally:
        first.close()
        second.close()


def test_default_path_is_in_user_data_dir() -> None:
    path = default_database_path()
    assert path.name == "data.sqlite3"
    assert path.parent.name == "overlay-translator"


def test_upgrades_version_1_database_without_losing_data(tmp_path: Path) -> None:
    path = tmp_path / "data.sqlite3"
    raw = sqlite3.connect(path)
    raw.executescript(
        "CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL, "
        "engine TEXT NOT NULL, source TEXT NOT NULL, translation TEXT NOT NULL);"
        "INSERT INTO history (created_at, engine, source, translation) "
        "VALUES (1.0, 'DeepL', 'はい', 'Sí');"
        "PRAGMA user_version = 1;"
    )
    raw.close()

    db = Database(path)
    try:
        connection = db.connection()
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert {"glossaries", "glossary_terms"} <= tables
        assert connection.execute("SELECT source, pivot FROM history").fetchall() == [
            ("はい", None)
        ]
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        db.close()


def test_upgrade_adds_pivot_column_once(tmp_path: Path) -> None:
    path = tmp_path / "data.sqlite3"
    Database(path).close()
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 2")
    raw.close()

    db = Database(path)
    try:
        columns = [row[1] for row in db.connection().execute("PRAGMA table_info(history)")]
        assert columns.count("pivot") == 1
    finally:
        db.close()
