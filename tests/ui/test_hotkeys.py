"""Pruebas del gestor de atajos globales."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import TYPE_CHECKING

import pytest
from PySide6.QtCore import QByteArray

from overlay_translator.ui.hotkeys import WM_HOTKEY, GlobalHotkeyManager, _WmHotkeyFilter

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot


def make_msg(message: int, w_param: int) -> wintypes.MSG:
    msg = wintypes.MSG()
    msg.message = message
    msg.wParam = w_param
    return msg


def test_filter_dispatches_wm_hotkey() -> None:
    received: list[int] = []
    native_filter = _WmHotkeyFilter(received.append)
    msg = make_msg(WM_HOTKEY, 2)
    result = native_filter.nativeEventFilter(
        QByteArray(b"windows_generic_MSG"), ctypes.addressof(msg)
    )
    assert result == (True, 0)
    assert received == [2]


def test_filter_ignores_other_messages() -> None:
    received: list[int] = []
    native_filter = _WmHotkeyFilter(received.append)
    msg = make_msg(0x0100, 2)  # WM_KEYDOWN
    assert native_filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg)) == (
        False,
        0,
    )
    assert native_filter.nativeEventFilter(b"xcb_generic_event_t", 0) == (False, 0)
    assert received == []


def test_invalid_binding_is_reported(qtbot: QtBot) -> None:
    del qtbot
    manager = GlobalHotkeyManager()
    errors = manager.register_all({"quit": "Q"})
    assert "quit" in errors
    manager.close()


@pytest.mark.skipif(sys.platform == "win32", reason="comportamiento fuera de Windows")
def test_unsupported_platform_reports_every_binding(qtbot: QtBot) -> None:
    del qtbot
    manager = GlobalHotkeyManager()
    assert not manager.supported
    errors = manager.register_all({"a": "Ctrl+Alt+R", "b": "Ctrl+Alt+T"})
    assert set(errors) == {"a", "b"}


@pytest.mark.hardware
def test_register_and_dispatch_on_windows(qtbot: QtBot) -> None:
    manager = GlobalHotkeyManager()
    # Combinación poco común para no chocar con otras aplicaciones.
    errors = manager.register_all({"probe": "Ctrl+Alt+Shift+F23"})
    try:
        assert errors == {}
        with qtbot.waitSignal(manager.activated, timeout=1000) as blocker:
            manager._dispatch(1)
        assert blocker.args == ["probe"]
    finally:
        manager.close()


@pytest.mark.hardware
def test_duplicate_registration_fails_on_windows(qtbot: QtBot) -> None:
    del qtbot
    first, second = GlobalHotkeyManager(), GlobalHotkeyManager()
    try:
        assert first.register_all({"probe": "Ctrl+Alt+Shift+F22"}) == {}
        errors = second.register_all({"probe": "Ctrl+Alt+Shift+F22"})
        assert "ya está en uso" in errors["probe"]
    finally:
        first.close()
        second.close()
