"""Pruebas del diálogo de importación desde VNDB (con una fuente simulada)."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt

from overlay_translator.core.vndb import Character, VisualNovel, VndbError
from overlay_translator.ui.vndb_dialog import VndbImportDialog

if TYPE_CHECKING:
    from PySide6.QtWidgets import QTableWidgetItem
    from pytestqt.qtbot import QtBot

    from overlay_translator.core.glossary import GlossaryTerm

CLANNAD = VisualNovel("v4", "Clannad", "クラナド", "2004")
KANON = VisualNovel("v5", "Kanon", "カノン", "1999")
TOMOYA = Character("c1", "Okazaki Tomoya", "岡崎 朋也", ("トモヤ",), "main", "m")


class FakeSource:
    def __init__(self) -> None:
        self.results: list[VisualNovel] | VndbError = [CLANNAD, KANON]
        self.cast: list[Character] | VndbError = [TOMOYA]
        self.gate = threading.Event()
        self.gate.set()
        self.queries: list[str] = []

    def search(self, query: str) -> list[VisualNovel]:
        self.queries.append(query)
        self.gate.wait(3)
        if isinstance(self.results, VndbError):
            raise self.results
        return self.results

    def characters(self, vn_id: str) -> list[Character]:
        assert vn_id == "v4"
        if isinstance(self.cast, VndbError):
            raise self.cast
        return self.cast


class Importer:
    def __init__(self, *, accept: bool = True) -> None:
        self.accept = accept
        self.calls: list[tuple[str, list[GlossaryTerm], bool]] = []

    def __call__(self, name: str, terms: list[GlossaryTerm], overwrite: bool) -> bool:
        self.calls.append((name, terms, overwrite))
        return self.accept


def cell(dialog: VndbImportDialog, row: int, column: int) -> QTableWidgetItem:
    item = dialog.table.item(row, column)
    assert item is not None
    return item


def make(qtbot: QtBot, source: FakeSource, importer: Importer) -> VndbImportDialog:
    dialog = VndbImportDialog(source, ["Otro"], on_import=importer)
    qtbot.addWidget(dialog)
    return dialog


def search_and_pick(qtbot: QtBot, dialog: VndbImportDialog) -> None:
    dialog.search_edit.setText("clannad")
    dialog.search()
    qtbot.waitUntil(lambda: dialog.results_list.count() == 2, timeout=3000)
    dialog.results_list.setCurrentRow(0)
    qtbot.waitUntil(lambda: dialog.table.rowCount() == 4, timeout=3000)


def test_search_pick_and_import(qtbot: QtBot) -> None:
    importer = Importer()
    dialog = make(qtbot, FakeSource(), importer)

    search_and_pick(qtbot, dialog)

    assert dialog.results_list.item(0).text() == "Clannad (クラナド, 2004)"
    assert dialog.glossary_combo.currentText() == "Clannad"
    assert cell(dialog, 3, 0).checkState() == Qt.CheckState.Unchecked
    assert "1 personajes, 4 términos (3 marcados)" in dialog.status_label.text()
    assert dialog.import_button.isEnabled()

    cell(dialog, 1, 0).setCheckState(Qt.CheckState.Unchecked)
    dialog.overwrite_check.setChecked(True)
    dialog.import_selected()

    name, terms, overwrite = importer.calls[0]
    assert (name, overwrite) == ("Clannad", True)
    assert [term.source for term in terms] == ["岡崎朋也", "朋也"]
    assert dialog.result() == VndbImportDialog.DialogCode.Accepted.value


def test_western_order_rebuilds_preview(qtbot: QtBot) -> None:
    dialog = make(qtbot, FakeSource(), Importer())
    search_and_pick(qtbot, dialog)

    dialog.western_check.setChecked(True)

    assert cell(dialog, 0, 1).text() == "Tomoya Okazaki"


def test_errors_and_empty_results_are_reported(qtbot: QtBot) -> None:
    source = FakeSource()
    source.results = VndbError("VNDB limita las peticiones")
    dialog = make(qtbot, source, Importer())

    dialog.search()
    assert "Escribe" in dialog.status_label.text()

    dialog.search_edit.setText("x")
    dialog.search()
    qtbot.waitUntil(lambda: "VNDB limita" in dialog.status_label.text(), timeout=3000)
    assert dialog.search_button.isEnabled()

    source.results = []
    dialog.search()
    qtbot.waitUntil(lambda: "No se encontró" in dialog.status_label.text(), timeout=3000)


def test_character_errors_and_no_japanese_names(qtbot: QtBot) -> None:
    source = FakeSource()
    source.cast = VndbError("VNDB no respondió a tiempo")
    dialog = make(qtbot, source, Importer())
    dialog.search_edit.setText("clannad")
    dialog.search()
    qtbot.waitUntil(lambda: dialog.results_list.count() == 2, timeout=3000)

    dialog.results_list.setCurrentRow(0)
    qtbot.waitUntil(lambda: "a tiempo" in dialog.status_label.text(), timeout=3000)

    source.cast = [Character("c2", "John", "John")]
    dialog.load_selected()
    qtbot.waitUntil(lambda: "no tiene personajes" in dialog.status_label.text(), timeout=3000)
    assert not dialog.import_button.isEnabled()


def test_stale_search_results_are_ignored(qtbot: QtBot) -> None:
    source = FakeSource()
    source.gate.clear()
    dialog = make(qtbot, source, Importer())
    dialog.search_edit.setText("lenta")
    dialog.search()
    assert dialog.busy

    dialog.search_finished.emit(0, [KANON])
    assert dialog.results_list.count() == 0

    source.gate.set()
    qtbot.waitUntil(lambda: dialog.results_list.count() == 2, timeout=3000)


def test_import_requires_checked_terms_and_keeps_dialog_on_failure(qtbot: QtBot) -> None:
    importer = Importer(accept=False)
    dialog = make(qtbot, FakeSource(), importer)
    search_and_pick(qtbot, dialog)

    dialog.import_selected()
    assert importer.calls
    assert dialog.result() != VndbImportDialog.DialogCode.Accepted.value

    for row in range(dialog.table.rowCount()):
        cell(dialog, row, 0).setCheckState(Qt.CheckState.Unchecked)
    dialog.import_selected()
    assert "Marca al menos" in dialog.status_label.text()
