"""Estimación del color de la letra y del fondo de un bloque de texto.

El OCR solo devuelve texto y cajas. Para que la traducción se pinte con el mismo
aspecto que el original, se miran los píxeles de la captura:

- **Fondo:** mediana del anillo de píxeles que rodea la caja. Las cajas del OCR
  se ajustan a la letra, así que se amplían unos píxeles para tomar el borde.
- **Letra:** los píxeles que se alejan claramente del fondo se separan en dos
  grupos (k-medias) y se toma el que **menos toca el fondo**. Con letra de un
  solo color, el otro grupo es el borde suavizado; con letra contorneada
  (relleno blanco y contorno negro), el contorno es lo que toca el fondo y el
  relleno queda dentro.

Si letra y fondo quedan con poco contraste (fondo muy variado, caja errónea), se
devuelve ``None`` y el overlay usa los colores configurados: es preferible un
estilo por defecto legible a copiar mal un color.

Coste: con como mucho ``_MAX_SAMPLES`` píxeles por bloque, son décimas de
milisegundo frente a los cientos que tarda el OCR.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import cv2
import numpy as np

from overlay_translator.ocr.base import Rgb, TextColors

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from overlay_translator.core.models import Region
    from overlay_translator.ocr.base import OcrImage

MIN_CONTRAST: Final = 2.0
"""Contraste mínimo (WCAG) entre letra y fondo para aceptar la estimación."""
_BORDER_PX: Final = 3
_MIN_SIDE_PX: Final = 6
_MIN_TEXT_PIXELS: Final = 12
_MIN_DISTANCE: Final = 60.0
"""Distancia RGB mínima al fondo para considerar que un píxel es letra."""
_MAX_SAMPLES: Final = 4000
_KMEANS_CRITERIA: Final = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)


def _luminance(color: Rgb) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: PLR2004

    r, g, b = (channel(v) for v in color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: Rgb, b: Rgb) -> float:
    """Contraste WCAG entre dos colores: de 1 (iguales) a 21 (negro y blanco)."""
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _to_rgb(bgr: NDArray[np.float32] | NDArray[np.uint8]) -> Rgb:
    b, g, r = (round(float(v)) for v in bgr[:3])
    return (r, g, b)


def _border(crop: NDArray[np.uint8], width: int) -> NDArray[np.uint8]:
    return np.concatenate(
        [
            crop[:width].reshape(-1, 3),
            crop[-width:].reshape(-1, 3),
            crop[width:-width, :width].reshape(-1, 3),
            crop[width:-width, -width:].reshape(-1, 3),
        ]
    )


def estimate_colors(image: OcrImage, box: Region, origin: Region) -> TextColors | None:
    """Colores del texto en ``box`` (pantalla) dentro de ``image`` capturada en ``origin``."""
    if box.width < _MIN_SIDE_PX or box.height < _MIN_SIDE_PX:
        return None
    height, width = image.shape[:2]
    left = max(box.left - origin.left - _BORDER_PX, 0)
    top = max(box.top - origin.top - _BORDER_PX, 0)
    right = min(box.right - origin.left + _BORDER_PX, width)
    bottom = min(box.bottom - origin.top + _BORDER_PX, height)
    if right - left < _MIN_SIDE_PX or bottom - top < _MIN_SIDE_PX:  # caja fuera de la imagen
        return None

    crop = np.ascontiguousarray(image[top:bottom, left:right, :3])
    background = np.median(_border(crop, min(_BORDER_PX, (bottom - top) // 3)), axis=0)

    distance = np.linalg.norm(crop.astype(np.float32) - background.astype(np.float32), axis=2)
    text_mask = distance >= _MIN_DISTANCE
    text = crop[text_mask].astype(np.float32)
    if len(text) < _MIN_TEXT_PIXELS:
        return None

    samples = text[:: len(text) // _MAX_SAMPLES + 1]
    _, _, centers = cv2.kmeans(
        samples, 2, np.empty(0, np.int32), _KMEANS_CRITERIA, 1, cv2.KMEANS_PP_CENTERS
    )
    labels = np.argmin(np.linalg.norm(text[:, None, :] - centers[None, :, :], axis=2), axis=1)

    near_background = cv2.dilate((~text_mask).astype(np.uint8), np.ones((3, 3), np.uint8))
    touching = near_background[text_mask].astype(bool)
    scores = [float(touching[labels == k].mean()) if np.any(labels == k) else 1.0 for k in (0, 1)]
    foreground = _to_rgb(centers[int(np.argmin(scores))])
    back = _to_rgb(background)
    if contrast_ratio(foreground, back) < MIN_CONTRAST:
        return None
    return TextColors(foreground=foreground, background=back)
