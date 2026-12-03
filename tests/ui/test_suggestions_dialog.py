"""Pruebas del diálogo de sugerencias."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt

from overlay_translator.core.term_suggestions import SuggestionKind, TermSuggestion
from overlay_translator.ui.suggestions_dialog import SuggestionsDialog

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget
    from pytestqt.qtbot import QtBot


def suggestion(source: str) -> TermSuggestion:
    return TermSuggestion(
        source=source,
        kinds=frozenset({SuggestionKind.SPEAKER, SuggestionKind.KATAKANA}),
        count=4,
        score=10,
        example=f"{source}「やあ」",
        example_translation=f"{source}: Hola",
    )


class Callbacks:
    def __init__(self, items: list[TermSuggestion], *, accept: bool = True) -> None:
        self.items = items
        self.accept = accept
        self.added: list[str] = []
        self.ignored: list[list[str]] = []
        self.restored = 0

    def load(self) -> list[TermSuggestion]:
        return list(self.items)

    def add(self, item: TermSuggestion, parent: QWidget) -> bool:
        assert parent is not None
        self.added.append(item.source)
        return self.accept

    def ignore(self, sources: list[str]) -> bool:
        self.ignored.append(sources)
        return True

    def restore(self) -> bool:
        self.restored += 1
        return True


def make(qtbot: QtBot, callbacks: Callbacks) -> SuggestionsDialog:
    dialog = SuggestionsDialog(
        "Juego",
        load=callbacks.load,
        add=callbacks.add,
        ignore=callbacks.ignore,
        restore=callbacks.restore,
    )
    qtbot.addWidget(dialog)
    return dialog


def test_shows_suggestions(qtbot: QtBot) -> None:
    dialog = make(qtbot, Callbacks([suggestion("アリス"), suggestion("ボブ")]))

    model = dialog.model
    assert dialog.windowTitle() == "Sugerencias para «Juego»"
    assert model.rowCount() == 2
    assert model.data(model.index(0, 1)) == "hablante, katakana"
    assert model.data(model.index(0, 2)) == 4
    assert (
        model.data(model.index(0, 3), Qt.ItemDataRole.ToolTipRole)
        == "アリス「やあ」\n→ アリス: Hola"
    )
    assert "2 sugerencias" in dialog.status_label.text()


def test_add_removes_row_only_when_saved(qtbot: QtBot) -> None:
    callbacks = Callbacks([suggestion("アリス"), suggestion("ボブ")], accept=False)
    dialog = make(qtbot, callbacks)

    dialog.add_selected()
    assert "Selecciona" in dialog.status_label.text()

    dialog.table.selectRow(1)
    dialog.add_selected()
    assert callbacks.added == ["ボブ"]
    assert dialog.model.rowCount() == 2

    callbacks.accept = True
    dialog.add_selected()
    assert [item.source for item in dialog.model.items] == ["アリス"]
    assert "«ボブ» añadido" in dialog.status_label.text()


def test_ignore_and_restore(qtbot: QtBot) -> None:
    callbacks = Callbacks([suggestion("アリス"), suggestion("ボブ")])
    dialog = make(qtbot, callbacks)

    dialog.ignore_selected()
    assert callbacks.ignored == []

    dialog.table.selectAll()
    dialog.ignore_selected()
    assert callbacks.ignored == [["アリス", "ボブ"]]
    assert dialog.model.rowCount() == 0
    assert not dialog.add_button.isEnabled()
    assert "No hay sugerencias" in dialog.status_label.text()

    dialog.restore_button.click()
    assert callbacks.restored == 1
    assert dialog.model.rowCount() == 2
