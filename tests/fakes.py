"""Dobles de prueba reutilizables."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import numpy as np

from overlay_translator.core.capture.base import CaptureBackend, CaptureError
from overlay_translator.core.models import Region
from overlay_translator.ocr.base import OcrEngine, OcrError, TextLine

if TYPE_CHECKING:
    from collections.abc import Iterator

    from overlay_translator.core.models import BGRAImage
    from overlay_translator.ocr.base import OcrImage


def solid_image(region: Region, value: int) -> BGRAImage:
    """Imagen BGRA de un solo color con el tamaño de ``region``."""
    image = np.full((region.height, region.width, 4), value, dtype=np.uint8)
    image[..., 3] = 255
    return image


class ScriptedBackend(CaptureBackend):
    """Backend que reproduce una secuencia de valores de color.

    Cada elemento del guion es un entero (imagen de ese color), ``None`` (sin
    fotograma nuevo) o una excepción :class:`CaptureError` que se lanza. Al
    agotarse, repite el último elemento.
    """

    def __init__(self, script: list[int | CaptureError | None]) -> None:
        super().__init__(name="scripted")
        if not script:
            msg = "El guion no puede estar vacío"
            raise ValueError(msg)
        self._iterator: Iterator[int | CaptureError | None] = iter(script)
        self._last = script[-1]
        self.created_in_thread = threading.get_ident()
        self.closed_in_thread: int | None = None
        self.grab_count = 0

    def _grab_image(self, region: Region) -> BGRAImage | None:
        self.grab_count += 1
        step = next(self._iterator, self._last)
        if isinstance(step, CaptureError):
            raise step
        if step is None:
            return None
        return solid_image(region, step)

    def _close(self) -> None:
        self.closed_in_thread = threading.get_ident()


class FakeOcrEngine(OcrEngine):
    """Motor OCR que devuelve una línea con el valor medio de la imagen como texto.

    Así cada color de :class:`ScriptedBackend` produce un texto distinto y
    determinista, sin depender de un modelo real.
    """

    def __init__(self, *, fail_with: OcrError | None = None) -> None:
        super().__init__(name="fake-ocr")
        self.fail_with = fail_with
        self.calls = 0
        self.thread_id = threading.get_ident()

    def _recognize(self, image: OcrImage) -> list[TextLine]:
        self.calls += 1
        if self.fail_with is not None:
            raise self.fail_with
        height, width = image.shape[:2]
        value = int(image.mean())
        return [
            TextLine(text=f"テキスト{value}", box=Region(1, 1, width - 2, height - 2), score=0.9)
        ]
