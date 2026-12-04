"""Pruebas de la ventana de glosarios."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox

from overlay_translator.core.database import Database
from overlay_translator.core.glossary import GlossaryStore, GlossaryTerm
from overlay_translator.core.history import HistoryStore
from overlay_translator.ui.glossary_window import (
    DEFAULT_GLOSSARY_NAME,
    GlossaryWindow,
    TermDialog,
    filter_terms,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytestqt.qtbot import QtBot

    from overlay_translator.core.vndb import Character, VisualNovel

SAKURA = GlossaryTerm("桜", "Sakura", "protagonista")
VILLAGE = GlossaryTerm("村長", "Alcalde")


@pytest.fixture
def store() -> Iterator[GlossaryStore]:
    database = Database(None)
    yield GlossaryStore(database)
    database.close()


@pytest.fixture
def window(qtbot: QtBot, store: GlossaryStore) -> GlossaryWindow:
    store.create("Juego")
    store.set_term("Juego", SAKURA)
    store.set_term("Juego", VILLAGE)
    widget = GlossaryWindow(store, vndb=NoNetwork())
    qtbot.addWidget(widget)
    widget.present(select="Juego")
    return widget


@pytest.fixture
def no_warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, text: shown.append(str(text))
    )
    return shown


def test_shows_terms_and_filters(window: GlossaryWindow) -> None:
    assert window.current_name == "Juego"
    assert window.model.rowCount() == 2
    # Orden por código Unicode del original: 村 (U+6751) va antes que 桜 (U+685C).
    assert window.model.terms == [VILLAGE, SAKURA]
    assert window.model.data(window.model.index(1, 2)) == "protagonista"
    assert "2 términos" in window.status_label.text()

    window.search_edit.setText("alcal")

    assert window.model.terms == [VILLAGE]
    assert "1 de 2" in window.status_label.text()


def test_filter_terms_matches_any_column() -> None:
    assert filter_terms([SAKURA, VILLAGE], "PROTA") == [SAKURA]
    assert filter_terms([SAKURA, VILLAGE], " ") == [SAKURA, VILLAGE]


def test_without_glossaries_buttons_are_disabled(qtbot: QtBot, store: GlossaryStore) -> None:
    widget = GlossaryWindow(store)
    qtbot.addWidget(widget)

    assert widget.current_name == ""
    assert not widget.import_button.isEnabled()
    assert not widget.active_check.isEnabled()
    assert "Crea un glosario" in widget.status_label.text()


def test_save_term_creates_glossary_and_activates_it(qtbot: QtBot, store: GlossaryStore) -> None:
    widget = GlossaryWindow(store)
    qtbot.addWidget(widget)

    with (
        qtbot.waitSignal(widget.active_changed) as activated,
        qtbot.waitSignal(widget.changed),
    ):
        assert widget.save_term("Otro juego", SAKURA)

    assert activated.args == ["Otro juego"]
    assert widget.current_name == "Otro juego"
    assert store.terms("Otro juego") == [SAKURA]


def test_save_term_does_not_steal_active_glossary(
    qtbot: QtBot, window: GlossaryWindow, store: GlossaryStore
) -> None:
    store.activate("Juego")

    with qtbot.assertNotEmitted(window.active_changed):
        window.save_term("Juego", GlossaryTerm("先輩", "senpai"))

    assert window.model.rowCount() == 3
    assert window.active_check.isChecked()


def test_save_invalid_term_warns(window: GlossaryWindow, no_warnings: list[str]) -> None:
    assert not window.save_term("Juego", GlossaryTerm("桜", ""))
    assert no_warnings


def test_active_checkbox_emits_selection(qtbot: QtBot, window: GlossaryWindow) -> None:
    with qtbot.waitSignal(window.active_changed) as on:
        window.active_check.click()
    assert on.args == ["Juego"]
    with qtbot.waitSignal(window.active_changed) as off:
        window.active_check.click()
    assert off.args == [""]


def test_create_rename_and_delete(
    qtbot: QtBot,
    window: GlossaryWindow,
    store: GlossaryStore,
    no_warnings: list[str],
) -> None:
    assert window.create_glossary("Segundo") == "Segundo"
    assert window.current_name == "Segundo"
    assert window.create_glossary("segundo") is None
    assert no_warnings

    store.activate("Segundo")
    with qtbot.waitSignal(window.active_changed) as renamed:
        assert window.rename_glossary("Tercero")
    assert renamed.args == ["Tercero"]

    with qtbot.waitSignal(window.active_changed) as deleted:
        assert window.delete_glossary()
    assert deleted.args == [""]
    assert store.names() == ["Juego"]


def test_prompts_use_input_dialog(
    monkeypatch: pytest.MonkeyPatch, window: GlossaryWindow, store: GlossaryStore
) -> None:
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("Nuevo", True))
    window.prompt_new()
    assert "Nuevo" in store.names()

    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("Renombrado", True))
    window.prompt_rename()
    assert "Renombrado" in store.names()


def test_confirm_delete_and_remove(
    monkeypatch: pytest.MonkeyPatch, window: GlossaryWindow, store: GlossaryStore
) -> None:
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    window.confirm_delete()
    assert store.names() == ["Juego"]

    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    window.table.selectRow(0)
    window.confirm_remove()
    assert store.terms("Juego") == [SAKURA]

    window.table.clearSelection()
    window.confirm_remove()
    assert "Selecciona" in window.status_label.text()

    window.confirm_delete()
    assert store.names() == []


def test_edit_selected_replaces_term(
    monkeypatch: pytest.MonkeyPatch, window: GlossaryWindow, store: GlossaryStore
) -> None:
    def fake_exec(dialog: TermDialog) -> int:
        assert not dialog.glossary_combo.isVisibleTo(dialog)
        assert dialog.windowTitle() == "Editar término"
        dialog.source_edit.setText("桜井")
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(TermDialog, "exec", fake_exec)
    window.table.selectRow(1)
    window.edit_selected()

    assert store.terms("Juego") == [VILLAGE, GlossaryTerm("桜井", "Sakura", "protagonista")]


def test_add_dialog_prefills_from_history(
    monkeypatch: pytest.MonkeyPatch, window: GlossaryWindow, store: GlossaryStore
) -> None:
    seen: list[tuple[str, str, str]] = []

    def fake_exec(dialog: TermDialog) -> int:
        seen.append((dialog.glossary_name(), dialog.term().source, dialog.windowTitle()))
        dialog.source_edit.setText("先輩")
        dialog.target_edit.setText("senpai")
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(TermDialog, "exec", fake_exec)

    assert window.add_dialog("  先輩、おはよう ", "Senpai, buenos días")
    assert seen == [("Juego", "先輩、おはよう", "Añadir término")]
    assert GlossaryTerm("先輩", "senpai") in store.terms("Juego")


def test_term_dialog_validates_before_closing(qtbot: QtBot) -> None:
    dialog = TermDialog([], "", None)
    qtbot.addWidget(dialog)

    assert dialog.glossary_name() == DEFAULT_GLOSSARY_NAME
    dialog.source_edit.setText("桜")
    dialog.accept()

    assert dialog.result() != QDialog.DialogCode.Accepted.value
    assert "traducción" in dialog.error_label.text()

    dialog.target_edit.setText("Sakura")
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted.value


def test_import_and_export(
    window: GlossaryWindow, store: GlossaryStore, tmp_path: Path, no_warnings: list[str]
) -> None:
    source = tmp_path / "nuevo.csv"
    source.write_text("先輩,senpai\n,x\n", encoding="utf-8")

    assert window.import_from(source)
    assert window.model.rowCount() == 3
    assert "1 términos importados" in window.status_label.text()
    assert "1 filas descartadas" in window.status_label.text()

    target = tmp_path / "salida.csv"
    assert window.export_to(target)
    assert "3 términos exportados" in window.status_label.text()

    assert not window.import_from(tmp_path / "falta.csv")
    assert not window.export_to(tmp_path / "falta" / "x.csv")
    assert len(no_warnings) == 2
    assert len(store.terms("Juego")) == 3


@pytest.fixture
def history() -> Iterator[HistoryStore]:
    database = Database(None)
    store = HistoryStore(database)
    store.add(
        [("アリス「やあ」", "Alice: Hola"), ("桜さん、元気？", "¿Sakura, estás bien?")], "Fake"
    )
    store.add([("アリス「またね」", "Alice: Adiós"), ("桜さんだ", "Es Sakura")], "Fake")
    yield store
    database.close()


def test_suggestions_exclude_terms_and_ignored(
    qtbot: QtBot, store: GlossaryStore, history: HistoryStore
) -> None:
    store.create("Juego")
    store.set_term("Juego", SAKURA)
    widget = GlossaryWindow(store, history)
    qtbot.addWidget(widget)
    widget.reload(select="Juego")

    assert widget.suggest_button.isEnabled()
    assert [item.source for item in widget.suggestions()] == ["アリス"]

    assert widget.ignore_suggestions(["アリス"])
    assert widget.suggestions() == []
    assert widget.restore_ignored()
    assert [item.source for item in widget.suggestions()] == ["アリス"]


def test_suggestions_need_history(window: GlossaryWindow) -> None:
    assert not window.suggest_button.isEnabled()
    assert window.suggestions() == []


def test_add_suggestion_shows_example(
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
    store: GlossaryStore,
    history: HistoryStore,
) -> None:
    store.create("Juego")
    widget = GlossaryWindow(store, history)
    qtbot.addWidget(widget)
    widget.reload(select="Juego")
    seen: list[str] = []

    def fake_exec(dialog: TermDialog) -> int:
        seen.append(dialog.example_label.text())
        dialog.target_edit.setText("Alice")
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(TermDialog, "exec", fake_exec)
    suggestion = widget.suggestions()[0]

    assert widget.add_suggestion(suggestion)
    assert seen == ["Ejemplo: アリス「またね」\n→ Alice: Adiós"]
    assert GlossaryTerm("アリス", "Alice") in store.terms("Juego")


def test_suggestions_dialog_uses_window_callbacks(
    qtbot: QtBot, store: GlossaryStore, history: HistoryStore
) -> None:
    store.create("Juego")
    widget = GlossaryWindow(store, history)
    qtbot.addWidget(widget)
    widget.reload(select="Juego")

    dialog = widget.suggestions_dialog()
    qtbot.addWidget(dialog)
    assert [item.source for item in dialog.model.items] == ["アリス", "桜"]
    dialog.table.selectRow(1)
    dialog.ignore_selected()
    assert store.ignored("Juego") == {"桜"}


class NoNetwork:
    def search(self, query: str) -> list[VisualNovel]:
        raise AssertionError(query)

    def characters(self, vn_id: str) -> list[Character]:
        raise AssertionError(vn_id)


def test_import_vndb_terms_creates_and_activates(
    qtbot: QtBot, store: GlossaryStore, no_warnings: list[str]
) -> None:
    store.create("Clannad")
    store.set_term("Clannad", GlossaryTerm("岡崎", "Okazaki-san"))
    widget = GlossaryWindow(store, vndb=NoNetwork())
    qtbot.addWidget(widget)
    terms = [GlossaryTerm("岡崎", "Okazaki"), GlossaryTerm("朋也", "Tomoya")]

    with qtbot.waitSignal(widget.active_changed) as activated:
        assert widget.import_vndb_terms("clannad", terms, False)

    assert activated.args == ["Clannad"]
    assert store.terms("Clannad") == [GlossaryTerm("岡崎", "Okazaki-san"), terms[1]]
    assert "1 términos importados" in widget.status_label.text()
    assert "1 ya existían" in widget.status_label.text()

    assert widget.import_vndb_terms("Clannad", terms, True)
    assert store.terms("Clannad") == terms
    assert not widget.import_vndb_terms(" ", terms, True)
    assert no_warnings


def test_vndb_dialog_lists_glossaries(qtbot: QtBot, window: GlossaryWindow) -> None:
    dialog = window.vndb_dialog()
    qtbot.addWidget(dialog)

    assert dialog.glossary_combo.findText("Juego") >= 0
    assert window.vndb_button.isEnabled()


def test_english_games_disable_vndb_and_use_english_suggestions(
    qtbot: QtBot, store: GlossaryStore
) -> None:
    database = Database(None)
    history = HistoryStore(database)
    history.add([("Elder: Welcome.", "Anciano: Bienvenido."), ("Elder: Go.", "Anciano: Ve.")], "X")
    store.create("Game")
    widget = GlossaryWindow(store, history, vndb=NoNetwork(), source_language="en")
    qtbot.addWidget(widget)
    widget.present(select="Game")
    try:
        assert widget.source_language == "en"
        assert not widget.vndb_button.isEnabled()
        assert "japonés" in widget.vndb_button.toolTip()
        assert [s.source for s in widget.suggestions()] == ["Elder"]

        widget.set_source_language("ja")
        assert widget.vndb_button.isEnabled()
        assert widget.suggestions() == []
    finally:
        database.close()
