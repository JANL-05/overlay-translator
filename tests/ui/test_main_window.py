"""Pruebas de la ventana principal."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QSystemTrayIcon

from overlay_translator import __version__
from overlay_translator.config.settings import (
    AppSettings,
    DisplayMode,
    HotkeySettings,
    OcrEngineName,
    OcrSettings,
    OverlaySettings,
    SubtitlePosition,
    TranslationSettings,
    TranslatorName,
)
from overlay_translator.core.models import Region
from overlay_translator.ui.main_window import MainWindow, describe_region

if TYPE_CHECKING:
    import pytest
    from pytestqt.qtbot import QtBot


def make(qtbot: QtBot, settings: AppSettings | None = None) -> MainWindow:
    window = MainWindow(settings or AppSettings())
    qtbot.addWidget(window)
    return window


def test_reflects_settings_without_emitting(qtbot: QtBot) -> None:
    settings = AppSettings(
        hotkeys=HotkeySettings(select_region="Ctrl+Shift+S"),
        overlay=OverlaySettings(
            display_mode=DisplayMode.SUBTITLE,
            subtitle_position=SubtitlePosition.ABOVE,
            match_text_colors=True,
            show_diagnostics=True,
        ),
        ocr=OcrSettings(engine=OcrEngineName.WINDOWS, filter_furigana=False),
        translation=TranslationSettings(engine=TranslatorName.LLM),
    )
    window = MainWindow(AppSettings())
    qtbot.addWidget(window)
    emitted: list[object] = []
    for signal in (
        window.display_choice_selected,
        window.ocr_choice_selected,
        window.translator_selected,
        window.furigana_toggled,
        window.match_colors_toggled,
        window.diagnostics_toggled,
    ):
        signal.connect(emitted.append)
    window.apply_settings(settings)

    assert emitted == []
    assert "Ctrl+Shift+S" in window.select_button.text()
    assert window.display_combo.currentData() == "subtitle_above"
    assert window.ocr_combo.currentData() == "windows"
    assert window.translation_combo.currentData() == TranslatorName.LLM.value
    assert window.match_colors_check.isChecked()
    assert window.diagnostics_check.isChecked()
    assert not window.furigana_check.isChecked()
    assert __version__ in window.title_label.text()


def test_user_choices_emit_signals(qtbot: QtBot) -> None:
    window = make(qtbot)
    with qtbot.waitSignal(window.display_choice_selected) as display:
        window.display_combo.activated.emit(window.display_combo.findData("inline"))
    assert display.args == ["inline"]
    with qtbot.waitSignal(window.translator_selected) as translator:
        window.translation_combo.activated.emit(
            window.translation_combo.findData(TranslatorName.GOOGLE.value)
        )
    assert translator.args == [TranslatorName.GOOGLE.value]
    with qtbot.waitSignal(window.furigana_toggled) as furigana:
        window.furigana_check.click()
    assert furigana.args == [not AppSettings().ocr.filter_furigana]
    with qtbot.waitSignal(window.settings_requested) as settings:
        window.translation_settings_button.click()
    assert settings.args == ["translation"]
    with qtbot.waitSignal(window.source_language_selected) as source:
        window.source_combo.activated.emit(window.source_combo.findData("en"))
    assert source.args == ["en"]


def test_game_language_selector_and_furigana(qtbot: QtBot) -> None:
    window = make(qtbot)
    assert window.source_combo.currentData() == "ja"
    assert window.furigana_check.isEnabled()

    english = AppSettings(translation=TranslationSettings().with_source("en"))
    window.apply_settings(english)

    assert window.source_combo.currentData() == "en"
    assert not window.furigana_check.isEnabled()


def test_buttons_emit_actions(qtbot: QtBot) -> None:
    window = make(qtbot)
    with qtbot.waitSignal(window.select_region_requested):
        window.select_button.click()
    with qtbot.waitSignal(window.history_requested):
        window.history_button.click()
    with qtbot.waitSignal(window.toggle_overlay_requested):
        window.overlay_check.click()
    with qtbot.waitSignal(window.quit_requested):
        window.quit_button.click()


def test_overlay_check_follows_controller(qtbot: QtBot) -> None:
    window = make(qtbot)
    emitted: list[object] = []
    window.toggle_overlay_requested.connect(lambda: emitted.append(1))
    window.set_overlay_visible(False)
    assert not window.overlay_check.isChecked()
    assert emitted == []


def test_region_and_update(qtbot: QtBot) -> None:
    window = make(qtbot)
    assert window.status_label.text() == describe_region(None)
    window.set_region(Region(10, 20, 640, 360))
    assert "640 x 360" in window.status_label.text()
    assert "(10, 20)" in window.status_label.text()
    assert window.update_button.isHidden()
    window.show_update("2.0.0")
    assert not window.update_button.isHidden()
    assert "2.0.0" in window.update_button.text()


def test_close_hides_to_tray(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    window = make(qtbot)
    window.present()
    quits: list[int] = []
    window.quit_requested.connect(lambda: quits.append(1))
    with qtbot.waitSignal(window.hidden_to_tray):
        window.close()
    assert not window.isVisible()
    assert quits == []


def test_close_without_tray_quits(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    window = make(qtbot)
    window.present()
    with qtbot.waitSignal(window.quit_requested):
        window.close()


def test_close_for_quit_does_not_hide_to_tray(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    window = make(qtbot)
    window.present()
    hidden: list[int] = []
    window.hidden_to_tray.connect(lambda: hidden.append(1))
    window.close_for_quit()
    assert not window.isVisible()
    assert hidden == []


def test_glossary_selector(qtbot: QtBot) -> None:
    window = make(qtbot)
    assert window.glossary_combo.count() == 1

    emitted: list[str] = []
    window.glossary_selected.connect(emitted.append)
    window.set_glossaries(["Juego A", "Juego B"], "Juego B")

    assert window.glossary_combo.count() == 3
    assert window.glossary_combo.currentData() == "Juego B"
    assert emitted == []

    window.glossary_combo.activated.emit(0)
    assert emitted == [""]
    with qtbot.waitSignal(window.glossary_requested):
        window.glossary_button.click()
