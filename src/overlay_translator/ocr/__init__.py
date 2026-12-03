"""Reconocimiento de texto: motores intercambiables, preprocesado y agrupación."""

from overlay_translator.ocr.base import (
    OcrEngine,
    OcrEngineUnavailableError,
    OcrError,
    OcrResult,
    TextBlock,
    TextColors,
    TextLine,
    TextOrientation,
)
from overlay_translator.ocr.factory import create_ocr_engine
from overlay_translator.ocr.postprocess import build_blocks, normalize_text
from overlay_translator.ocr.preprocess import PreparedImage, PreprocessConfig, preprocess
from overlay_translator.ocr.worker import OcrStats, OcrWorker

__all__ = [
    "OcrEngine",
    "OcrEngineUnavailableError",
    "OcrError",
    "OcrResult",
    "OcrStats",
    "OcrWorker",
    "PreparedImage",
    "PreprocessConfig",
    "TextBlock",
    "TextColors",
    "TextLine",
    "TextOrientation",
    "build_blocks",
    "create_ocr_engine",
    "normalize_text",
    "preprocess",
]
