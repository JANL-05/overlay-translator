"""Dobles de prueba reutilizables."""

from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING

import numpy as np

from overlay_translator.core.capture.base import CaptureBackend, CaptureError
from overlay_translator.core.models import Region
from overlay_translator.ocr.base import (
    OcrEngine,
    OcrError,
    OcrResult,
    TextBlock,
    TextLine,
    TextOrientation,
)
from overlay_translator.translators.base import TranslationError, Translator

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from overlay_translator.config.secrets import SecretName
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


def ocr_result(*texts: str, sequence: int = 1, region: Region | None = None) -> OcrResult:
    """Resultado de OCR con un bloque horizontal por texto, apilados."""
    area = region or Region(0, 0, 800, 600)
    blocks = tuple(
        TextBlock(
            text=text,
            box=Region(area.left + 10, area.top + 10 + 40 * index, 300, 30),
            lines=(),
            orientation=TextOrientation.HORIZONTAL,
        )
        for index, text in enumerate(texts)
    )
    return OcrResult(
        blocks=blocks,
        region=area,
        frame_sequence=sequence,
        captured_at_ns=0,
        elapsed_ms=1.0,
        engine="fake-ocr",
    )


class FakeTranslator(Translator):
    """Motor que antepone ``[es]`` y registra cada llamada.

    ``gate`` permite retener una traducción hasta que la prueba lo decida;
    ``errors`` se lanzan en orden en las primeras llamadas.
    """

    def __init__(
        self,
        *,
        errors: Sequence[TranslationError] = (),
        prepare_error: TranslationError | None = None,
        gate: threading.Event | None = None,
    ) -> None:
        super().__init__("Fake", "fake:ja>es")
        self.calls: list[tuple[list[str], list[str]]] = []
        self.prepared = threading.Event()
        self._errors = list(errors)
        self._prepare_error = prepare_error
        self._gate = gate
        self.release_prepare = threading.Event()
        self.release_prepare.set()

    async def prepare(self) -> None:
        while not self.release_prepare.is_set():
            await asyncio.sleep(0.01)
        if self._prepare_error is not None:
            raise self._prepare_error
        self.prepared.set()

    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        self.calls.append((list(texts), list(context)))
        if self._gate is not None:
            while not self._gate.is_set():
                await asyncio.sleep(0.01)
        if self._errors:
            raise self._errors.pop(0)
        return [f"[es] {text}" for text in texts]


class FakeSecretStore:
    """Almacén de claves en memoria."""

    def __init__(self, values: dict[SecretName, str] | None = None) -> None:
        self.values: dict[SecretName, str] = dict(values or {})

    def get(self, name: SecretName) -> str | None:
        return self.values.get(name)

    def set(self, name: SecretName, value: str) -> None:
        if value:
            self.values[name] = value
        else:
            self.values.pop(name, None)

    def delete(self, name: SecretName) -> None:
        self.values.pop(name, None)
