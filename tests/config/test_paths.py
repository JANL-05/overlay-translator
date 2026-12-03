"""Pruebas de las carpetas de la aplicación y el modo portable."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from overlay_translator.config import paths
from overlay_translator.config.paths import (
    PORTABLE_MARKER,
    app_paths,
    executable_dir,
    is_frozen,
    resolve_paths,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_installed_paths_use_user_dirs() -> None:
    result = resolve_paths(None)
    assert not result.portable
    assert result.settings_file.name == "settings.json"
    assert result.settings_file.parent.name == "overlay-translator"
    assert result.database_file.name == "data.sqlite3"
    assert result.models_dir.name == "models"
    assert result.log_file.name == "overlay-translator.log"


def test_exe_without_marker_is_not_portable(tmp_path: Path) -> None:
    assert not resolve_paths(tmp_path).portable


def test_portable_marker_keeps_everything_next_to_exe(tmp_path: Path) -> None:
    (tmp_path / PORTABLE_MARKER).write_text("", encoding="utf-8")
    result = resolve_paths(tmp_path)
    data = tmp_path / "data"
    assert result.portable
    assert result.settings_file == data / "settings.json"
    assert result.database_file == data / "data.sqlite3"
    assert result.models_dir == data / "models"
    assert result.log_file == data / "logs" / "overlay-translator.log"


def test_marker_must_be_a_file(tmp_path: Path) -> None:
    (tmp_path / PORTABLE_MARKER).mkdir()
    assert not resolve_paths(tmp_path).portable


def test_source_checkout_is_not_frozen() -> None:
    assert not is_frozen()
    assert executable_dir() is None
    assert app_paths() is app_paths()


def test_frozen_executable_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "OverlayTranslator.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert is_frozen()
    assert executable_dir() == tmp_path.resolve()
    (tmp_path / PORTABLE_MARKER).write_text("", encoding="utf-8")
    assert paths.resolve_paths(executable_dir()).portable
