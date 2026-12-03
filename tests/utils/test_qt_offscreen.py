"""Tests de las fuentes para Qt sin pantalla."""

from __future__ import annotations

from pathlib import Path

from overlay_translator.utils.qt_offscreen import FONT_DIR_VARIABLE, use_system_fonts


def test_windows_points_to_system_fonts() -> None:
    env = {"WINDIR": r"C:\Windows"}
    use_system_fonts(env, "win32")
    assert env[FONT_DIR_VARIABLE] == str(Path(r"C:\Windows") / "Fonts")


def test_systemroot_is_a_fallback() -> None:
    env = {"SYSTEMROOT": r"D:\Win"}
    use_system_fonts(env, "win32")
    assert env[FONT_DIR_VARIABLE] == str(Path(r"D:\Win") / "Fonts")


def test_existing_value_is_kept() -> None:
    env = {"WINDIR": r"C:\Windows", FONT_DIR_VARIABLE: r"E:\fuentes"}
    use_system_fonts(env, "win32")
    assert env[FONT_DIR_VARIABLE] == r"E:\fuentes"


def test_other_platforms_untouched() -> None:
    env: dict[str, str] = {}
    use_system_fonts(env, "linux")
    assert env == {}
    use_system_fonts(env, "win32")
    assert env == {}, "sin WINDIR no se inventa una ruta"
