"""Pruebas de la ventana de ajustes y sus pestañas."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from PySide6.QtWidgets import QMessageBox

from overlay_translator.config.secrets import SecretName
from overlay_translator.config.settings import (
    AppSettings,
    BinarizeMode,
    CaptureSettings,
    DisplayMode,
    HotkeySettings,
    LlmSettings,
    OcrEngineName,
    TranslationSettings,
    TranslatorName,
    UpdateSettings,
)
from overlay_translator.translators.llm import OLLAMA_URL
from overlay_translator.ui.settings import SettingsDialog, validate_bindings
from overlay_translator.ui.settings.translation import EMPTY_PLACEHOLDER, STORED_PLACEHOLDER

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot

BASE = AppSettings(translation=TranslationSettings(llm=LlmSettings(model="gemma")))


def make(
    qtbot: QtBot,
    settings: AppSettings = BASE,
    *,
    tab: str = "appearance",
    disk: int | None = 3,
    **stored: bool,
) -> SettingsDialog:
    dialog = SettingsDialog(
        settings,
        {SecretName(name): value for name, value in stored.items()},
        disk_cache_entries=disk,
        tab=tab,
    )
    qtbot.addWidget(dialog)
    return dialog


@pytest.fixture
def warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: shown.append(text))
    return shown


# ---------------------------------------------------------------- Ventana
def test_untouched_dialog_returns_same_settings(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    assert result.settings == BASE
    assert result.secrets == {}


def test_opens_requested_tab(qtbot: QtBot) -> None:
    dialog = make(qtbot, tab="translation")
    assert dialog.current_tab() == "translation"
    dialog.open_tab("desconocida")
    assert dialog.current_tab() == "translation"


def test_changes_from_every_tab_are_combined(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    dialog.appearance.size_spin.setValue(30)
    dialog.translation.target_combo.setCurrentIndex(dialog.translation.target_combo.findData("en"))
    dialog.ocr.furigana_check.setChecked(False)
    dialog.hotkeys.set_binding("show_history", "Ctrl+Shift+H")
    dialog.performance.ocr_threads_spin.setValue(3)
    dialog.performance.nllb_threads_spin.setValue(5)
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    settings = result.settings
    assert settings.overlay.font_size_px == 30
    assert settings.translation.target_language == "en"
    assert settings.translation.nllb_threads == 5
    assert settings.translation.llm.model == "gemma"
    assert settings.ocr.filter_furigana is False
    assert settings.ocr.threads == 3
    assert settings.hotkeys.show_history == "Ctrl+Shift+H"


def test_invalid_hotkey_blocks_accept_and_shows_tab(qtbot: QtBot, warnings: list[str]) -> None:
    dialog = make(qtbot)
    dialog.hotkeys.set_binding("quit", "Ctrl+Alt+R")
    dialog.accept()

    assert dialog.result_value() is None
    assert dialog.current_tab() == "hotkeys"
    assert "ya se usa" in warnings[0]


def test_invalid_url_blocks_accept_and_shows_tab(qtbot: QtBot, warnings: list[str]) -> None:
    dialog = make(qtbot)
    dialog.translation.url_combo.setEditText("localhost:11434")
    dialog.accept()

    assert dialog.result_value() is None
    assert dialog.current_tab() == "translation"
    assert warnings


# ------------------------------------------------------------- Visualización
def test_appearance_preview_follows_controls(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    page = dialog.appearance
    page.opacity_slider.setValue(40)

    assert page.preview.settings.background_opacity == pytest.approx(0.4)
    assert page.values().background_opacity == pytest.approx(0.4)


def test_appearance_reset_restores_defaults(qtbot: QtBot) -> None:
    settings = BASE.model_copy(
        update={"overlay": BASE.overlay.model_copy(update={"font_size_px": 40})}
    )
    dialog = make(qtbot, settings)
    dialog.appearance.reset()
    assert dialog.appearance.values() == AppSettings().overlay


def test_display_mode_round_trip(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    combo = dialog.appearance.mode_combo
    for index in range(combo.count()):
        combo.setCurrentIndex(index)
        if dialog.appearance.values().display_mode is DisplayMode.INLINE:
            break
    assert dialog.appearance.values().display_mode is DisplayMode.INLINE


# ---------------------------------------------------------------- Traducción
def test_translation_shows_values_without_revealing_keys(qtbot: QtBot) -> None:
    dialog = make(qtbot, deepl=True)
    page = dialog.translation

    assert page.target_combo.currentData() == "es"
    assert page.target_combo.findData("ja") == -1
    assert page.model_edit.text() == "gemma"
    deepl = page.secret_field(SecretName.DEEPL)
    assert deepl.text() == ""
    assert deepl.placeholderText() == STORED_PLACEHOLDER
    assert page.secret_field(SecretName.GOOGLE).placeholderText() == EMPTY_PLACEHOLDER


def test_new_and_deleted_keys(qtbot: QtBot) -> None:
    dialog = make(qtbot, deepl=True)
    page = dialog.translation
    page.secret_field(SecretName.LLM).setText("  sk-1 ")
    page.clear_secret(SecretName.DEEPL)

    assert page.secret_changes() == {SecretName.LLM: "sk-1", SecretName.DEEPL: ""}
    assert page.secret_field(SecretName.DEEPL).placeholderText() == EMPTY_PLACEHOLDER


def test_typing_after_delete_replaces_key(qtbot: QtBot) -> None:
    dialog = make(qtbot, google=True)
    page = dialog.translation
    page.clear_secret(SecretName.GOOGLE)
    page.secret_field(SecretName.GOOGLE).setText("nueva")

    assert page.secret_changes() == {SecretName.GOOGLE: "nueva"}


def test_engine_and_preset(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    page = dialog.translation
    page.engine_combo.setCurrentIndex(page.engine_combo.findData(TranslatorName.LLM.value))
    index = page.url_combo.findData(OLLAMA_URL)
    page.url_combo.setCurrentIndex(index)
    page.url_combo.activated.emit(index)
    page.model_edit.setText(" qwen3:8b ")
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    assert result.settings.translation.engine is TranslatorName.LLM
    assert result.settings.translation.llm.base_url == OLLAMA_URL
    assert result.settings.translation.llm.model == "qwen3:8b"


def test_pivot_round_trip_and_warnings(qtbot: QtBot) -> None:
    dialog = make(qtbot, tab="translation")
    page = dialog.translation
    assert not page.pivot_engine_combo.isEnabled()
    assert page.pivot_engine_combo.findData(TranslatorName.OFF.value) == -1

    page.pivot_check.setChecked(True)
    assert page.pivot_engine_combo.isEnabled()
    assert page.pivot_warning.text() == ""

    page.pivot_engine_combo.setCurrentIndex(
        page.pivot_engine_combo.findData(TranslatorName.DEEPL.value)
    )
    assert "mismo motor" in page.pivot_warning.text()
    for engine in (page.engine_combo, page.pivot_engine_combo):
        engine.setCurrentIndex(engine.findData(TranslatorName.NLLB.value))
    assert "NLLB" in page.pivot_warning.text()
    page.target_combo.setCurrentIndex(page.target_combo.findData("en"))
    assert "un solo paso" in page.pivot_warning.text()
    page.engine_combo.setCurrentIndex(page.engine_combo.findData(TranslatorName.OFF.value))
    assert "desactivada" in page.pivot_warning.text()

    page.engine_combo.setCurrentIndex(page.engine_combo.findData(TranslatorName.GOOGLE.value))
    page.target_combo.setCurrentIndex(page.target_combo.findData("es"))
    page.pivot_engine_combo.setCurrentIndex(
        page.pivot_engine_combo.findData(TranslatorName.LLM.value)
    )
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    pivot = result.settings.translation.pivot
    assert (pivot.enabled, pivot.engine, pivot.language) == (True, TranslatorName.LLM, "en")
    assert result.settings.translation.uses_pivot

    page.pivot_check.setChecked(False)
    assert page.pivot_warning.text() == ""


def test_game_language_updates_targets_and_pivot(qtbot: QtBot) -> None:
    dialog = make(qtbot, tab="translation")
    page = dialog.translation
    targets = [page.target_combo.itemData(i) for i in range(page.target_combo.count())]
    assert "ja" not in targets
    assert "en" in targets
    page.target_combo.setCurrentIndex(page.target_combo.findData("en"))
    page.pivot_check.setChecked(True)
    assert page.pivot_engine_label.text() == "Primer paso (japonés → inglés)"

    page.source_combo.setCurrentIndex(page.source_combo.findData("en"))

    targets = [page.target_combo.itemData(i) for i in range(page.target_combo.count())]
    assert "en" not in targets
    assert "ja" in targets
    assert page.target_combo.currentData() == "es"
    assert page.pivot_engine_label.text() == "Primer paso (inglés → inglés)"
    assert "ya está en el idioma intermedio" in page.pivot_warning.text()
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    translation = result.settings.translation
    assert (translation.source_language, translation.target_language) == ("en", "es")
    assert not translation.uses_pivot


# ----------------------------------------------------------------------- OCR
def test_ocr_page_round_trip(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    page = dialog.ocr
    page.engine_combo.setCurrentIndex(page.engine_combo.findData("windows"))
    page.binarize_combo.setCurrentIndex(page.binarize_combo.findData(BinarizeMode.OTSU.value))
    page.upscale_spin.setValue(2.0)

    ocr = page.values()
    assert ocr.engine is OcrEngineName.WINDOWS
    assert ocr.binarize is BinarizeMode.OTSU
    assert ocr.upscale == pytest.approx(2.0)


# --------------------------------------------------------------------- Atajos
def test_validate_accepts_and_normalizes() -> None:
    settings, errors = validate_bindings(
        {
            "select_region": "alt+ctrl+s",
            "toggle_overlay": "Ctrl+Alt+T",
            "show_history": "Ctrl+Alt+H",
            "quit": "Ctrl+Alt+Q",
        }
    )
    assert errors == []
    assert settings is not None
    assert settings.select_region == "Ctrl+Alt+S"


def test_validate_rejects_duplicates_and_empty() -> None:
    settings, errors = validate_bindings(
        {"select_region": "Ctrl+Alt+T", "toggle_overlay": "ctrl+alt+t", "quit": ""}
    )
    assert settings is None
    assert len(errors) == 2
    assert any("ya se usa" in error for error in errors)
    assert any("falta" in error for error in errors)


def test_validate_rejects_without_modifier() -> None:
    settings, errors = validate_bindings({"select_region": "R"})
    assert settings is None
    assert errors


def test_hotkey_page_shows_and_resets(qtbot: QtBot) -> None:
    settings = BASE.model_copy(update={"hotkeys": HotkeySettings(quit="Ctrl+Shift+F4")})
    dialog = make(qtbot, settings)
    page = dialog.hotkeys
    assert page.bindings()["quit"] == "Ctrl+Shift+F4"
    assert "show_history" in page.bindings()
    page.reset_to_defaults()
    assert page.bindings() == HotkeySettings().as_actions()


# ---------------------------------------------------------------- Rendimiento
def test_performance_page_round_trip(qtbot: QtBot) -> None:
    settings = BASE.model_copy(update={"capture": CaptureSettings(backend="mss")})
    dialog = make(qtbot, settings)
    page = dialog.performance
    assert page.backend_combo.currentData() == "mss"
    page.backend_combo.setCurrentIndex(page.backend_combo.findData("dxgi"))
    page.fps_spin.setValue(30)
    assert page.max_wait_spin.value() == pytest.approx(1.0)
    page.max_wait_spin.setValue(0)
    assert page.max_wait_spin.text() == "Sin límite"
    page.cache_spin.setValue(1000)
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    assert result.settings.capture.backend == "dxgi"
    assert result.settings.capture.target_fps == pytest.approx(30)
    assert result.settings.capture.max_wait_s == 0
    assert result.settings.translation.cache_size == 1000


def test_update_checkbox_keeps_last_check(qtbot: QtBot) -> None:
    settings = BASE.model_copy(update={"updates": UpdateSettings(last_check=123.0)})
    dialog = make(qtbot, settings)
    page = dialog.performance
    assert page.updates_check.isChecked()
    page.updates_check.setChecked(False)
    dialog.accept()

    result = dialog.result_value()
    assert result is not None
    assert result.settings.updates == UpdateSettings(check=False, last_check=123.0)


def test_disk_cache_label_and_clear_signal(qtbot: QtBot) -> None:
    dialog = make(qtbot, disk=None)
    page = dialog.performance
    assert "memoria" in page.disk_label.text()
    page.set_disk_cache_entries(7)
    assert "7" in page.disk_label.text()
    with qtbot.waitSignal(page.clear_cache_requested):
        page.clear_button.click()
