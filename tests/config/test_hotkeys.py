"""Pruebas del parser de atajos."""

from __future__ import annotations

import pytest

from overlay_translator.config.hotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    HotkeyParseError,
    parse_hotkey,
)


@pytest.mark.parametrize(
    ("text", "modifiers", "vk", "normalized"),
    [
        ("Ctrl+Alt+R", MOD_CONTROL | MOD_ALT, ord("R"), "Ctrl+Alt+R"),
        ("alt+ctrl+r", MOD_CONTROL | MOD_ALT, ord("R"), "Ctrl+Alt+R"),
        ("Shift+F12", MOD_SHIFT, 0x7B, "Shift+F12"),
        ("Win+1", MOD_WIN, ord("1"), "Meta+1"),
        ("Meta+Shift+PgDown", MOD_WIN | MOD_SHIFT, 0x22, "Shift+Meta+PgDown"),
        ("Ctrl + Space", MOD_CONTROL, 0x20, "Ctrl+Space"),
        ("Ctrl+Delete", MOD_CONTROL, 0x2E, "Ctrl+Del"),
        ("Ctrl+F24", MOD_CONTROL, 0x87, "Ctrl+F24"),
    ],
)
def test_parse_valid(text: str, modifiers: int, vk: int, normalized: str) -> None:
    hotkey = parse_hotkey(text)
    assert hotkey.modifiers == modifiers
    assert hotkey.vk == vk
    assert hotkey.text == normalized


@pytest.mark.parametrize(
    "text",
    ["R", "", "Ctrl+", "+R", "Ctrl+Ctrl+R", "Hyper+R", "Ctrl+F25", "Ctrl+Ñ", "Ctrl+Alt+Foo"],
)
def test_parse_invalid(text: str) -> None:
    with pytest.raises(HotkeyParseError):
        parse_hotkey(text)


def test_parse_error_is_value_error() -> None:
    with pytest.raises(ValueError, match="Modificador"):
        parse_hotkey("Hyper+R")
