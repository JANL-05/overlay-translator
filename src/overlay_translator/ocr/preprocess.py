"""Preprocesamiento de la imagen antes del OCR.

Medido con PP-OCRv6: el modelo lee mejor la imagen **en color y sin binarizar**,
incluso con texto de 10 px o con contorno sobre fondos ruidosos. Por eso todos los
pasos vienen desactivados y quedan como opciones para casos concretos:

- ``upscale``: fuentes pixeladas muy pequeñas (< 10 px).
- ``grayscale`` / ``binarize``: texto de bajo contraste sobre fondos lisos.
- ``invert``: algunos motores (Windows OCR) prefieren texto oscuro sobre claro.

Cada paso extra cuesta CPU en cada lectura, así que solo se aplica lo pedido.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

import cv2
import numpy as np

from overlay_translator.config.settings import BinarizeMode

if TYPE_CHECKING:
    from overlay_translator.config.settings import OcrSettings
    from overlay_translator.core.models import BGRAImage
    from overlay_translator.ocr.base import OcrImage

_ADAPTIVE_BLOCK: Final = 31
_ADAPTIVE_C: Final = 10


@dataclass(frozen=True, slots=True)
class PreprocessConfig:
    """Pasos de preprocesamiento; por defecto ninguno."""

    upscale: float = 1.0
    grayscale: bool = False
    binarize: BinarizeMode = BinarizeMode.NONE
    invert: bool = False

    def __post_init__(self) -> None:
        if self.upscale < 1.0:
            msg = "upscale debe ser >= 1"
            raise ValueError(msg)

    @classmethod
    def from_settings(cls, settings: OcrSettings) -> PreprocessConfig:
        """Construye la configuración a partir de los ajustes del usuario."""
        return cls(
            upscale=settings.upscale, grayscale=settings.grayscale, binarize=settings.binarize
        )


@dataclass(frozen=True, slots=True, eq=False)
class PreparedImage:
    """Imagen lista para el motor y factor para devolver las cajas a la escala original."""

    image: OcrImage
    scale: float


def preprocess(image: BGRAImage, config: PreprocessConfig) -> PreparedImage:
    """Convierte la captura BGRA en la imagen BGR que recibe el motor."""
    working = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)

    if config.upscale > 1.0:
        working = cv2.resize(
            working, None, fx=config.upscale, fy=config.upscale, interpolation=cv2.INTER_CUBIC
        )

    single_channel = config.grayscale or config.binarize is not BinarizeMode.NONE or config.invert
    if single_channel:
        gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)
        match config.binarize:
            case BinarizeMode.OTSU:
                _, gray = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            case BinarizeMode.ADAPTIVE:
                gray = cv2.adaptiveThreshold(
                    gray,
                    255,
                    cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                    cv2.THRESH_BINARY,
                    _ADAPTIVE_BLOCK,
                    _ADAPTIVE_C,
                )
            case BinarizeMode.NONE:
                pass
        if config.invert:
            gray = cv2.bitwise_not(gray)
        # Los motores esperan 3 canales; replicar el gris es barato.
        working = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

    return PreparedImage(image=np.ascontiguousarray(working), scale=config.upscale)
