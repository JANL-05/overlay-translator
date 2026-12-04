"""Pruebas de Windows OCR (solo en Windows con el idioma japonés instalado)."""

from __future__ import annotations

import sys

import pytest

from overlay_translator.ocr.base import OcrEngineUnavailableError
from overlay_translator.ocr.postprocess import build_blocks
from overlay_translator.ocr.preprocess import PreprocessConfig, preprocess
from overlay_translator.ocr.windows_engine import WindowsOcrEngine, install_hint, pick_language
from tests.ocr.images import load_bgra


@pytest.mark.skipif(sys.platform == "win32", reason="comportamiento fuera de Windows")
def test_unavailable_outside_windows() -> None:
    with pytest.raises(OcrEngineUnavailableError, match="Windows"):
        WindowsOcrEngine()


@pytest.mark.hardware
def test_reads_menu_on_windows() -> None:
    try:
        engine = WindowsOcrEngine()
    except OcrEngineUnavailableError as exc:
        pytest.skip(str(exc))
    with engine:
        prepared = preprocess(load_bgra("menu"), PreprocessConfig())
        blocks = build_blocks(engine.recognize(prepared.image))
    assert [block.text for block in blocks] == ["アイテム", "装備", "セーブ"]


@pytest.mark.parametrize(
    ("language", "available", "expected"),
    [
        ("ja", ["en-US", "ja-JP"], "ja-JP"),
        ("ja", ["en-US", "es-ES"], None),
        ("en", ["es-ES", "en-GB"], "en-GB"),
        ("en", ["ja-JP", "es-MX"], "es-MX"),
        ("en", ["EN"], "EN"),
        ("en", ["ja-JP"], None),
        ("en", [], None),
    ],
)
def test_pick_language(language: str, available: list[str], expected: str | None) -> None:
    assert pick_language(language, available) == expected


def test_install_hint_names_the_language_pack() -> None:
    assert "Language.OCR~~~ja-JP~0.0.1.0" in install_hint("ja")
    assert "Language.OCR~~~en-US~0.0.1.0" in install_hint("en")
