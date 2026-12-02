"""Pruebas del punto de entrada de línea de comandos."""

from __future__ import annotations

import logging
import tomllib
from pathlib import Path

import pytest

import overlay_translator
from overlay_translator.__main__ import main

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_version_is_semver() -> None:
    parts = overlay_translator.__version__.split(".")
    assert len(parts) == 3
    assert all(part.isdigit() for part in parts)


def test_version_matches_changelog() -> None:
    changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{overlay_translator.__version__}]" in changelog


def test_pyproject_reads_version_from_package() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as fh:
        pyproject = tomllib.load(fh)
    assert "version" in pyproject["project"]["dynamic"]


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert overlay_translator.__version__ in capsys.readouterr().out


def test_main_returns_zero_and_logs_startup(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--log-level", "INFO"]) == 0
    stderr = capsys.readouterr().err
    assert f"overlay-translator {overlay_translator.__version__}" in stderr
    assert "MainThread" in stderr


def test_log_level_is_applied() -> None:
    main(["--log-level", "WARNING"])
    assert logging.getLogger().level == logging.WARNING


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--log-level", "VERBOSE"])
    assert exc_info.value.code == 2
