"""Pruebas del diálogo de atajos."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMessageBox

from overlay_translator.config.settings import HotkeySettings
from overlay_translator.ui.hotkey_dialog import HotkeyDialog, validate_bindings

if TYPE_CHECKING:
    import pytest
    from pytestqt.qtbot import QtBot


def test_validate_accepts_and_normalizes() -> None:
    settings, errors = validate_bindings(
        {"select_region": "alt+ctrl+s", "toggle_overlay": "Ctrl+Alt+T", "quit": "Ctrl+Alt+Q"}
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
    settings, errors = validate_bindings(
        {"select_region": "R", "toggle_overlay": "Ctrl+Alt+T", "quit": "Ctrl+Alt+Q"}
    )
    assert settings is None
    assert errors


def test_dialog_shows_current_bindings(qtbot: QtBot) -> None:
    dialog = HotkeyDialog(HotkeySettings(quit="Ctrl+Shift+F4"))
    qtbot.addWidget(dialog)
    assert dialog.bindings()["quit"] == "Ctrl+Shift+F4"


def test_dialog_accepts_valid_change(qtbot: QtBot) -> None:
    dialog = HotkeyDialog(HotkeySettings())
    qtbot.addWidget(dialog)
    dialog.set_binding("toggle_overlay", "Ctrl+Shift+H")
    dialog.accept()
    result = dialog.result_settings()
    assert result is not None
    assert result.toggle_overlay == "Ctrl+Shift+H"


def test_dialog_blocks_invalid_change(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text))
    dialog = HotkeyDialog(HotkeySettings())
    qtbot.addWidget(dialog)
    dialog.set_binding("quit", "Ctrl+Alt+R")
    dialog.accept()
    assert dialog.result_settings() is None
    assert warnings
    assert "ya se usa" in warnings[0]


def test_reset_to_defaults(qtbot: QtBot) -> None:
    dialog = HotkeyDialog(HotkeySettings(quit="Ctrl+Shift+F4"))
    qtbot.addWidget(dialog)
    dialog.reset_to_defaults()
    assert dialog.bindings() == HotkeySettings().as_actions()
