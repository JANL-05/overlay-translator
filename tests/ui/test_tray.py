"""Pruebas del menú de la bandeja."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QSystemTrayIcon

from overlay_translator.config.settings import (
    AppSettings,
    OcrEngineName,
    OcrSettings,
    TranslationSettings,
    TranslatorName,
)
from overlay_translator.ui.tray import TRANSLATION_CHOICES, TrayMenu

if TYPE_CHECKING:
    import pytest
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


def test_update_action_hidden_until_release_found(qtbot: QtBot) -> None:
    tray = TrayMenu(AppSettings())
    del qtbot
    assert not tray.update_action.isVisible()
    tray.show_update("1.2.0")
    assert tray.update_action.isVisible()
    assert "1.2.0" in tray.update_action.text()


def test_message_click_runs_callback_once(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    tray = TrayMenu(AppSettings())
    del qtbot
    shown: list[str] = []
    monkeypatch.setattr(tray.tray, "isVisible", lambda: True)
    monkeypatch.setattr(tray.tray, "showMessage", lambda title, *_: shown.append(title))
    clicks: list[str] = []
    tray.notify("Versión 9.9.9", "m", on_click=lambda: clicks.append("x"))
    tray.tray.messageClicked.emit()
    tray.tray.messageClicked.emit()
    assert shown == ["Versión 9.9.9"]
    assert clicks == ["x"], "el clic se consume: otra notificación no reabre la release"


def test_click_on_icon_opens_main_window(qtbot: QtBot) -> None:
    tray = TrayMenu(AppSettings())
    with qtbot.waitSignal(tray.show_window_requested):
        tray.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    with qtbot.waitSignal(tray.show_window_requested):
        tray.open_action.trigger()


def test_glossary_action_requests_window(qtbot: QtBot) -> None:
    tray = TrayMenu(AppSettings())
    with qtbot.waitSignal(tray.glossary_requested):
        tray.glossary_action.trigger()


def test_furigana_action_only_for_japanese(qtbot: QtBot) -> None:
    del qtbot
    tray = TrayMenu(AppSettings())
    assert tray.furigana_action.isEnabled()

    tray.apply_settings(AppSettings(translation=TranslationSettings().with_source("en")))
    assert not tray.furigana_action.isEnabled()
