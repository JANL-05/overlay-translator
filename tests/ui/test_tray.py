"""Pruebas del menú de la bandeja."""

from __future__ import annotations

from typing import TYPE_CHECKING

from overlay_translator.config.settings import (
    AppSettings,
    OcrEngineName,
    OcrSettings,
    TranslationSettings,
    TranslatorName,
)
from overlay_translator.ui.tray import TRANSLATION_CHOICES, TrayMenu

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot


def test_translation_menu_reflects_settings(qtbot: QtBot) -> None:
    del qtbot
    settings = AppSettings(translation=TranslationSettings(engine=TranslatorName.NLLB))
    tray = TrayMenu(settings)

    checked = [e for e, _label in TRANSLATION_CHOICES if tray._translation_actions[e].isChecked()]
    assert checked == [TranslatorName.NLLB]


def test_translation_choice_emits_engine(qtbot: QtBot) -> None:
    tray = TrayMenu(AppSettings())
    with qtbot.waitSignal(tray.translator_selected) as signal:
        tray._translation_actions[TranslatorName.LLM].trigger()
    assert signal.args == ["llm"]


def test_settings_actions_open_tabs(qtbot: QtBot) -> None:
    tray = TrayMenu(AppSettings())
    with qtbot.waitSignal(tray.settings_requested) as signal:
        tray.translation_settings_action.trigger()
    assert signal.args == ["translation"]
    with qtbot.waitSignal(tray.settings_requested) as signal:
        tray.settings_action.trigger()
    assert signal.args == ["appearance"]


def test_history_action_shows_hotkey(qtbot: QtBot) -> None:
    tray = TrayMenu(AppSettings())
    assert tray.history_action.text().endswith("Ctrl+Alt+H")
    with qtbot.waitSignal(tray.history_requested):
        tray.history_action.trigger()


def test_ocr_menu_reflects_settings(qtbot: QtBot) -> None:
    del qtbot
    settings = AppSettings(ocr=OcrSettings(engine=OcrEngineName.WINDOWS, filter_furigana=False))
    tray = TrayMenu(settings)

    assert tray._ocr_actions["windows"].isChecked()
    assert not tray.furigana_action.isChecked()
