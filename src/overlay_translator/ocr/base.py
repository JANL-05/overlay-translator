"""Tipos comunes del OCR y la interfaz que implementa cada motor.

Igual que en la captura, el resto de la aplicación depende solo de esta
abstracción: cambiar RapidOCR por Windows OCR (o por un motor futuro) no toca el
pipeline ni la interfaz.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from types import TracebackType

    import numpy as np
    from numpy.typing import NDArray

    from overlay_translator.core.models import Region


class OcrError(RuntimeError):
    """Fallo al reconocer una imagen concreta."""


class OcrEngineUnavailableError(OcrError):
    """El motor no puede crearse en este equipo (falta un modelo, idioma o librería)."""


class TextOrientation(StrEnum):
    """Dirección de escritura de una línea."""

    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


@dataclass(frozen=True, slots=True)
class TextLine:
    """Línea (o columna) reconocida.

    ``box`` está en píxeles físicos: relativa a la imagen al salir del motor y
    absoluta en pantalla tras pasar por el worker.
    """

    text: str
    box: Region
    score: float
    orientation: TextOrientation = TextOrientation.HORIZONTAL


type Rgb = tuple[int, int, int]
"""Color en RGB de 8 bits."""


@dataclass(frozen=True, slots=True)
class TextColors:
    """Colores del texto original: letra y fondo que la rodea."""

    foreground: Rgb
    background: Rgb

    @staticmethod
    def hex(color: Rgb) -> str:
        """``(255, 200, 0)`` → ``"#FFC800"``."""
        return "#{:02X}{:02X}{:02X}".format(*color)


@dataclass(frozen=True, slots=True)
class TextBlock:
    """Grupo de líneas que forman una unidad de traducción (un diálogo, una opción)."""

    text: str
    box: Region
    lines: tuple[TextLine, ...]
    orientation: TextOrientation
    colors: TextColors | None = None
    """Colores estimados de la captura; ``None`` si no se pudieron distinguir."""


@dataclass(frozen=True, slots=True)
class OcrResult:
    """Salida del OCR para un fotograma."""

    blocks: tuple[TextBlock, ...]
    region: Region
    frame_sequence: int
    captured_at_ns: int
    elapsed_ms: float
    engine: str

    @property
    def text(self) -> str:
        """Texto completo en orden de lectura, un bloque por línea."""
        return "\n".join(block.text for block in self.blocks)


type OcrImage = NDArray[np.uint8]
"""Imagen BGR ``(alto, ancho, 3)`` lista para el motor."""


class OcrEngine(ABC):
    """Motor de OCR.

    Se crea y se usa siempre desde el mismo hilo (el del OCR): onnxruntime no lo
    exige, pero Windows OCR usa COM y queda ligado al hilo que lo inicializa.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self._closed = False

    @property
    def closed(self) -> bool:
        """Si ya se liberaron los recursos."""
        return self._closed

    def recognize(self, image: OcrImage) -> list[TextLine]:
        """Reconoce las líneas de ``image``; las cajas son relativas a la imagen.

        Raises:
            OcrError: si el motor está cerrado o falla la inferencia.
        """
        if self._closed:
            msg = f"El motor {self.name} está cerrado"
            raise OcrError(msg)
        return self._recognize(image)

    def close(self) -> None:
        """Libera los recursos del motor. Es idempotente."""
        if not self._closed:
            self._closed = True
            self._close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    @abstractmethod
    def _recognize(self, image: OcrImage) -> list[TextLine]:
        """Implementación concreta del reconocimiento."""

    def _close(self) -> None:  # noqa: B027 - por defecto no hay nada que liberar
        """Libera recursos propios del motor."""
