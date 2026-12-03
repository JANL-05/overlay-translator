"""Pruebas del diálogo de configuración de la traducción."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMessageBox

from overlay_translator.config.secrets import SecretName
from overlay_translator.config.settings import LlmSettings, TranslationSettings
from overlay_translator.translators.llm import OLLAMA_URL
from overlay_translator.ui.translation_dialog import (
    EMPTY_PLACEHOLDER,
    STORED_PLACEHOLDER,
    TranslationDialog,
)

if TYPE_CHECKING:
    import pytest
    from pytestqt.qtbot import QtBot


def make(qtbot: QtBot, **stored: bool) -> TranslationDialog:
    dialog = TranslationDialog(
        TranslationSettings(llm=LlmSettings(model="gemma")),
        {SecretName(name): value for name, value in stored.items()},
    )
    qtbot.addWidget(dialog)
    return dialog


def test_shows_current_values_without_revealing_keys(qtbot: QtBot) -> None:
    dialog = make(qtbot, deepl=True)

    assert dialog.target_combo.currentData() == "es"
    assert dialog.target_combo.findData("ja") == -1
    assert dialog.model_edit.text() == "gemma"
    deepl = dialog.secret_field(SecretName.DEEPL)
    assert deepl.text() == ""
    assert deepl.placeholderText() == STORED_PLACEHOLDER
    assert dialog.secret_field(SecretName.GOOGLE).placeholderText() == EMPTY_PLACEHOLDER


def test_untouched_keys_are_not_changed(qtbot: QtBot) -> None:
    result = make(qtbot, deepl=True).collect()

    assert result.secrets == {}
    assert result.settings == TranslationSettings(llm=LlmSettings(model="gemma"))


def test_new_and_deleted_keys(qtbot: QtBot) -> None:
    dialog = make(qtbot, deepl=True)
    dialog.secret_field(SecretName.LLM).setText("  sk-1 ")
    dialog.clear_secret(SecretName.DEEPL)

    assert dialog.collect().secrets == {SecretName.LLM: "sk-1", SecretName.DEEPL: ""}
    assert dialog.secret_field(SecretName.DEEPL).placeholderText() == EMPTY_PLACEHOLDER


def test_typing_after_delete_replaces_key(qtbot: QtBot) -> None:
    dialog = make(qtbot, google=True)
    dialog.clear_secret(SecretName.GOOGLE)
    dialog.secret_field(SecretName.GOOGLE).setText("nueva")

    assert dialog.collect().secrets == {SecretName.GOOGLE: "nueva"}


def test_preset_fills_url(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    index = dialog.url_combo.findData(OLLAMA_URL)
    dialog.url_combo.setCurrentIndex(index)
    dialog.url_combo.activated.emit(index)
    dialog.model_edit.setText(" qwen3:8b ")

    llm = dialog.collect().settings.llm
    assert llm.base_url == OLLAMA_URL
    assert llm.model == "qwen3:8b"


def test_accept_stores_result(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    dialog.target_combo.setCurrentIndex(dialog.target_combo.findData("en"))
    dialog.context_spin.setValue(0)
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    assert result.settings.target_language == "en"
    assert result.settings.context_lines == 0


def test_invalid_url_blocks_accept(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, title, _text: warnings.append(title)
    )
    dialog = make(qtbot)
    dialog.url_combo.setEditText("localhost:11434")
    dialog.accept()

    assert dialog.result_value() is None
    assert warnings == ["Configuración no válida"]
