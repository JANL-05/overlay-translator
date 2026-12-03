"""Pruebas del historial de diálogos."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import pytest

from overlay_translator.core.database import Database
from overlay_translator.core.history import (
    RECENT_WINDOW,
    HistoryEntry,
    HistoryError,
    HistoryStore,
    format_entries,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def db() -> Iterator[Database]:
    database = Database(None)
    yield database
    database.close()


def test_add_and_read_in_order(db: Database) -> None:
    store = HistoryStore(db)
    added = store.add([("一", "uno"), ("二", "dos")], "DeepL")

    assert [entry.source for entry in added] == ["一", "二"]
    assert all(entry.id is not None for entry in added)
    recent = store.recent()
    assert [(e.source, e.translation, e.engine) for e in recent] == [
        ("一", "uno", "DeepL"),
        ("二", "dos", "DeepL"),
    ]
    assert store.count() == 2


def test_recent_repeats_are_skipped(db: Database) -> None:
    store = HistoryStore(db)
    store.add([("一", "uno")], "DeepL")

    assert store.add([("一", "uno"), ("  ", "x")], "DeepL") == []
    assert store.count() == 1


def test_old_repeats_are_recorded_again(db: Database) -> None:
    store = HistoryStore(db)
    store.add([("一", "uno")], "e")
    store.add([(f"文{i}", "x") for i in range(RECENT_WINDOW)], "e")

    assert len(store.add([("一", "uno")], "e")) == 1


def test_limit_returns_newest(db: Database) -> None:
    store = HistoryStore(db)
    store.add([(f"文{i}", f"t{i}") for i in range(10)], "e")

    assert [e.source for e in store.recent(limit=3)] == ["文7", "文8", "文9"]


def test_search_matches_source_and_translation(db: Database) -> None:
    store = HistoryStore(db)
    store.add([("村長", "Jefe de la aldea"), ("勇者", "Héroe"), ("100%", "cien_por_ciento")], "e")

    assert [e.source for e in store.recent(query="村")] == ["村長"]
    assert [e.source for e in store.recent(query="HÉROE")] == ["勇者"]
    assert [e.source for e in store.recent(query="%")] == ["100%"]
    assert [e.source for e in store.recent(query="_por")] == ["100%"]
    assert [e.source for e in store.recent(query="JEFE")] == ["村長"]


def test_clear(db: Database) -> None:
    store = HistoryStore(db)
    store.add([("一", "uno")], "e")
    store.clear()

    assert store.count() == 0
    assert len(store.add([("一", "uno")], "e")) == 1


def test_prunes_oldest_on_open(db: Database) -> None:
    HistoryStore(db).add([(f"文{i}", "x") for i in range(10)], "e")
    store = HistoryStore(db, max_entries=4)

    assert [e.source for e in store.recent()] == ["文6", "文7", "文8", "文9"]


def test_export(db: Database, tmp_path: Path) -> None:
    store = HistoryStore(db)
    store.add([("一", "uno"), ("二", "dos")], "e")
    path = tmp_path / "historial.txt"

    assert store.export(path) == 2
    text = path.read_text(encoding="utf-8")
    assert "一\n→ uno" in text
    assert text.count("→") == 2
    assert store.export(path, query="二") == 1


def test_export_error(db: Database, tmp_path: Path) -> None:
    store = HistoryStore(db)
    with pytest.raises(HistoryError, match="no se pudo escribir"):
        store.export(tmp_path / "no-existe" / "h.txt")


def test_format_entries() -> None:
    entry = HistoryEntry("一", "uno", "e", 0.0)
    text = format_entries([entry])
    assert text.endswith("一\n→ uno\n")
    assert text.startswith("[")
    assert format_entries([]) == ""


def test_write_errors_do_not_raise(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    store = HistoryStore(db)

    class Broken:
        def execute(self, *_args: object) -> None:
            msg = "disco lleno"
            raise sqlite3.OperationalError(msg)

        def __enter__(self) -> Broken:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(db, "connection", Broken)
    assert store.add([("一", "uno")], "e") == []
    with pytest.raises(HistoryError):
        store.recent()


def test_pivot_is_stored_searched_and_exported(db: Database) -> None:
    store = HistoryStore(db)
    added = store.add([("一", "uno"), ("二", "dos")], "LLM → DeepL", {"一": "one"})

    assert [entry.pivot for entry in added] == ["one", None]
    assert [entry.pivot for entry in store.recent()] == ["one", None]
    assert [entry.source for entry in store.recent(query="ONE")] == ["一"]
    text = format_entries(store.recent())
    assert "一\n≈ one\n→ uno" in text
    assert "二\n→ dos" in text
