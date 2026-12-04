"""Motor OCR integrado de Windows (``Windows.Media.Ocr``).

Ventajas: no descarga modelos, consume muy poca CPU y viene con el sistema.
Limitaciones: no lee texto vertical y falla más con fuentes estilizadas de juego.
Requiere el paquete de idioma OCR del juego; el japonés hay que instalarlo::

    # PowerShell como administrador
    Add-WindowsCapability -Online -Name "Language.OCR~~~ja-JP~0.0.1.0"

Para inglés vale cualquier reconocedor de alfabeto latino ya instalado (un
Windows en español trae el de español, que también lee inglés).

Las proyecciones WinRT se cargan con ``importlib`` y se usan a través de una
frontera mínima: así el resto del código no depende de sus tipos, que solo
existen en Windows.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import sys
from typing import TYPE_CHECKING, Any, Final

import cv2
import numpy as np

from overlay_translator.config.languages import ocr_language_candidates
from overlay_translator.core.models import Region
from overlay_translator.ocr.base import (
    OcrEngine,
    OcrEngineUnavailableError,
    OcrError,
    TextLine,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Sequence

    from overlay_translator.ocr.base import OcrImage

logger = logging.getLogger(__name__)

_INSTALL_TAGS: Final = {"ja": "ja-JP", "en": "en-US"}


def install_hint(language: str) -> str:
    """Orden de PowerShell que instala el reconocedor de ``language``."""
    tag = _INSTALL_TAGS.get(language, language)
    return (
        "Instala el OCR de ese idioma (PowerShell como administrador): "
        f'Add-WindowsCapability -Online -Name "Language.OCR~~~{tag}~0.0.1.0"'
    )


def pick_language(language: str, available: Sequence[str]) -> str | None:
    """Etiqueta instalada (``ja-JP``, ``es-ES``…) que mejor lee ``language``, o ``None``.

    Se prueba cada candidato en orden (para inglés: inglés y luego otros idiomas
    con alfabeto latino) contra las etiquetas instaladas, sin distinguir región.
    """
    for candidate in ocr_language_candidates(language):
        for tag in available:
            if tag.casefold() == candidate or tag.casefold().startswith(f"{candidate}-"):
                return tag
    return None


def _module(name: str) -> Any:  # noqa: ANN401 - frontera hacia WinRT, sin tipos en Linux
    return importlib.import_module(name)


async def _await(operation: Awaitable[Any]) -> Any:  # noqa: ANN401 - resultado WinRT
    return await operation


class WindowsOcrEngine(OcrEngine):
    """OCR del sistema; debe crearse y usarse en el mismo hilo."""

    def __init__(self, language: str = "ja") -> None:
        super().__init__(name="windows-ocr")
        is_windows = sys.platform.startswith("win")
        if not is_windows:
            msg = "Windows OCR solo está disponible en Windows"
            raise OcrEngineUnavailableError(msg)
        try:
            ocr = _module("winrt.windows.media.ocr")
            globalization = _module("winrt.windows.globalization")
            self._imaging = _module("winrt.windows.graphics.imaging")
        except ImportError as exc:
            msg = f"Faltan las proyecciones WinRT de Windows OCR: {exc}"
            raise OcrEngineUnavailableError(msg) from exc

        available = [
            str(item.language_tag) for item in ocr.OcrEngine.available_recognizer_languages
        ]
        tag = pick_language(language, available)
        if tag is None:
            msg = f"Windows OCR no tiene instalado el idioma {language!r}. {install_hint(language)}"
            raise OcrEngineUnavailableError(msg)
        engine = ocr.OcrEngine.try_create_from_language(globalization.Language(tag))
        if engine is None:
            msg = f"Windows OCR no pudo crear el motor para {tag!r}"
            raise OcrEngineUnavailableError(msg)
        self._engine = engine
        self._max_side = int(ocr.OcrEngine.max_image_dimension)
        # Un bucle de eventos propio del hilo del OCR para esperar las operaciones
        # asíncronas de WinRT sin crear uno nuevo en cada lectura.
        self._loop = asyncio.new_event_loop()
        logger.info("Windows OCR listo (%s, máx. %d px)", tag, self._max_side)

    def _recognize(self, image: OcrImage) -> list[TextLine]:
        height, width = image.shape[:2]
        scale = 1.0
        if max(height, width) > self._max_side:
            scale = self._max_side / max(height, width)
            resized = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            image = np.asarray(resized, dtype=np.uint8)
            height, width = image.shape[:2]
        bgra = np.ascontiguousarray(cv2.cvtColor(image, cv2.COLOR_BGR2BGRA))
        try:
            bitmap = self._imaging.SoftwareBitmap.create_copy_from_buffer(
                bgra, self._imaging.BitmapPixelFormat.BGRA8, width, height
            )
            result = self._loop.run_until_complete(_await(self._engine.recognize_async(bitmap)))
        except Exception as exc:
            msg = f"Windows OCR falló: {exc}"
            raise OcrError(msg) from exc

        lines: list[TextLine] = []
        for line in result.lines:
            rects = [word.bounding_rect for word in line.words]
            if not rects:
                continue
            left = min(rect.x for rect in rects) / scale
            top = min(rect.y for rect in rects) / scale
            right = max(rect.x + rect.width for rect in rects) / scale
            bottom = max(rect.y + rect.height for rect in rects) / scale
            box = Region.from_ltrb(
                int(left), int(top), max(int(right), int(left) + 1), max(int(bottom), int(top) + 1)
            )
            # Windows OCR no da confianza por línea; el filtro por score no aplica.
            lines.append(TextLine(text=str(line.text), box=box, score=1.0))
        return lines

    def _close(self) -> None:
        self._loop.close()
