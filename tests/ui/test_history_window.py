"""Pruebas de la ventana del historial."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMessageBox

from overlay_translator.core.database import Database
from overlay_translator.core.history import HistoryStore
from overlay_translator.ui.history_window import (
    MAX_ROWS,
    PIVOT_COLUMN,
    HistoryModel,
    HistoryWindow,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytestqt.qtbot import QtBot


@pytest.fixture
def store() -> Iterator[HistoryStore]:
    database = Database(None)
    yield HistoryStore(database)
    database.close()


@pytest.fixture
def window(qtbot: QtBot, store: HistoryStore) -> HistoryWindow:
    store.add([("猫です", "Es un gato"), ("犬です", "Es un perro")], "DeepL")
    widget = HistoryWindow(store)
    qtbot.addWidget(widget)
    widget.present()
    return widget


def test_pivot_column_only_when_needed(
    qtbot: QtBot, window: HistoryWindow, store: HistoryStore
) -> None:
    assert window.table.isColumnHidden(PIVOT_COLUMN)

    window.add_entries(store.add([("鳥です", "Es un pájaro")], "LLM → DeepL", {"鳥です": "A bird"}))

    model = window.model
    assert not window.table.isColumnHidden(PIVOT_COLUMN)
    assert model.data(model.index(2, PIVOT_COLUMN)) == "A bird"
    assert model.data(model.index(0, PIVOT_COLUMN)) == ""
    tooltip = model.data(model.index(2, 2), Qt.ItemDataRole.ToolTipRole)
    assert tooltip == "Es un pájaro\n\nIntermedia: A bird"
    assert model.headerData(PIVOT_COLUMN, Qt.Orientation.Horizontal) == "Intermedia"

    window.search_edit.setText("bird")
    window.reload()
    assert [entry.source for entry in model.entries] == ["鳥です"]
    window.add_entries(store.add([("魚", "pez")], "DeepL"))
    assert len(model.entries) == 1


def test_present_loads_entries_in_order(window: HistoryWindow) -> None:
    assert [entry.source for entry in window.model.entries] == ["猫です", "犬です"]
    assert window.model.data(window.model.index(1, 2)) == "Es un perro"
    assert "2 frases" in window.status_label.text()


def test_search_filters_after_delay(qtbot: QtBot, window: HistoryWindow) -> None:
    window.search_edit.setText("PERRO")
    qtbot.waitUntil(lambda: window.model.rowCount() == 1, timeout=2000)
    assert window.model.entries[0].source == "犬です"
    assert "«PERRO»" in window.status_label.text()


def test_add_entries_respects_search(
    qtbot: QtBot, window: HistoryWindow, store: HistoryStore
) -> None:
    window.search_edit.setText("gato")
    qtbot.waitUntil(lambda: window.model.rowCount() == 1, timeout=2000)
    window.add_entries(store.add([("鳥です", "Es un pájaro")], "DeepL"))
    assert window.model.rowCount() == 1
    window.add_entries(store.add([("猫だ", "Un gato")], "DeepL"))
    assert window.model.rowCount() == 2


def test_model_drops_oldest_rows() -> None:
    model = HistoryModel()
    database = Database(None)
    try:
        history = HistoryStore(database)
        entries = history.add([(f"文{i}", f"frase {i}") for i in range(MAX_ROWS + 5)], "X")
        model.append(entries)
        assert model.rowCount() == MAX_ROWS
        assert model.entries[0].source == "文5"
    finally:
        database.close()


def test_copy_uses_selection_or_everything(window: HistoryWindow) -> None:
    window.copy_selection()
    text = QGuiApplication.clipboard().text()
    assert "猫です" in text
    assert "→ Es un perro" in text

    window.table.selectRow(0)
    window.copy_selection()
    text = QGuiApplication.clipboard().text()
    assert "猫です" in text
    assert "犬です" not in text


def test_export_writes_matching_entries(window: HistoryWindow, tmp_path: Path) -> None:
    target = tmp_path / "historial.txt"
    window.export_to(target)
    content = target.read_text(encoding="utf-8")
    assert "Es un gato" in content
    assert "2 frases exportadas" in window.status_label.text()


def test_clear_requires_confirmation(
    window: HistoryWindow, store: HistoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    window.confirm_clear()
    assert store.count() == 2

    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    window.confirm_clear()
    assert store.count() == 0
    assert window.model.rowCount() == 0


def test_always_on_top_toggle(window: HistoryWindow) -> None:
    window.on_top_check.setChecked(True)
    assert window.isVisible()
    assert window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint


def test_add_to_glossary_uses_selected_row(qtbot: QtBot, window: HistoryWindow) -> None:
    window.table.selectRow(1)
    with qtbot.waitSignal(window.add_to_glossary_requested) as selected:
        window.glossary_button.click()
    assert selected.args == ["犬です", "Es un perro"]

    window.table.clearSelection()
    with qtbot.waitSignal(window.add_to_glossary_requested) as empty:
        window.request_glossary_term()
    assert empty.args == ["", ""]
