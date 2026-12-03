"""Pruebas de la prueba de humo del ejecutable."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from overlay_translator import __version__, diagnostics
from overlay_translator.diagnostics import ocr_matches, run_checks, run_smoke_test

if TYPE_CHECKING:
    from pathlib import Path


def _fails() -> str:
    msg = "falta un archivo"
    raise FileNotFoundError(msg)


def test_failures_are_reported_without_stopping() -> None:
    report = run_checks((("mal", _fails), ("bien", lambda: "listo")))
    assert not report.ok
    assert [check.name for check in report.checks] == ["mal", "bien"]
    assert report.checks[0].detail == "FileNotFoundError: falta un archivo"
    assert report.checks[1].ok
    assert report.version == __version__
    assert not report.frozen


def test_report_is_json() -> None:
    data = json.loads(run_checks((("bien", lambda: "listo"),)).to_json())
    assert data["ok"] is True
    assert data["checks"][0]["detail"] == "listo"


@pytest.mark.parametrize(
    "check",
    [diagnostics._check_settings, diagnostics._check_database, diagnostics._check_tls],
    ids=["configuración", "base de datos", "tls"],
)
def test_lightweight_real_checks_pass(check: object) -> None:
    assert callable(check)
    assert check()


def test_qt_and_platform_checks_pass(qapp: object) -> None:
    del qapp
    assert "PySide6" in diagnostics._check_qt()
    assert diagnostics._check_windows_modules()
    assert diagnostics._check_keyring()


@pytest.mark.parametrize(("check", "expected"), [(lambda: "listo", 0), (_fails, 1)])
def test_smoke_test_writes_report_and_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: object, expected: int
) -> None:
    monkeypatch.setattr(diagnostics, "CHECKS", (("única", check),))
    target = tmp_path / "out" / "smoke.json"
    assert run_smoke_test(target) == expected
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["ok"] is (expected == 0)
    assert data["checks"][0]["name"] == "única"


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("日本語のテスト", True),
        ("日本語のテスド", True),
        ("日本", False),
        ("", False),
    ],
)
def test_ocr_matches_requires_most_characters(text: str, ok: bool) -> None:
    assert ocr_matches(text) is ok
