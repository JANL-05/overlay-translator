"""Creación del motor OCR a partir de la configuración."""

from __future__ import annotations

from typing import TYPE_CHECKING

from overlay_translator.config.settings import OcrEngineName

if TYPE_CHECKING:
    from pathlib import Path

    from overlay_translator.config.settings import OcrSettings
    from overlay_translator.ocr.base import OcrEngine


def create_ocr_engine(settings: OcrSettings, models_dir: Path, language: str = "ja") -> OcrEngine:
    """Instancia el motor elegido para leer ``language``. Debe llamarse en el hilo que lo usa.

    Raises:
        OcrEngineUnavailableError: si el motor no puede funcionar en este equipo.
    """
    match settings.engine:
        case OcrEngineName.WINDOWS:
            from overlay_translator.ocr.windows_engine import WindowsOcrEngine  # noqa: PLC0415

            return WindowsOcrEngine(language)
        case OcrEngineName.RAPIDOCR:
            from overlay_translator.ocr.rapidocr_engine import RapidOcrEngine  # noqa: PLC0415

            return RapidOcrEngine(
                model=settings.model,
                device=settings.device,
                threads=settings.threads,
                min_score=settings.min_score,
                models_dir=models_dir,
                language=language,
            )
