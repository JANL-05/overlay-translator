"""Detección barata de cambios entre fotogramas para no ejecutar OCR en balde.

Funciona en dos pasos sobre una miniatura submuestreada de la imagen:

1. **Hash exacto (xxh3)**: si la miniatura es idéntica a la anterior, se descarta
   en microsegundos. Es el caso más común: un menú o diálogo estático.
2. **Diferencia tolerante**: si el hash cambió, se cuenta qué fracción de píxeles
   difiere más que ``pixel_tolerance``. Así el ruido de compresión, el dithering o
   un parpadeo mínimo no disparan el OCR.

La comparación del paso 2 se hace contra la última imagen *aceptada como cambio*,
no contra la inmediatamente anterior. De lo contrario, un fundido lento que cambia
un poco en cada fotograma nunca superaría el umbral.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import xxhash

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from overlay_translator.core.models import BGRAImage

_MAX_PIXEL_VALUE = 255


@dataclass(frozen=True, slots=True)
class ChangeDetectorConfig:
    """Parámetros del detector.

    Attributes:
        sample_step: Toma 1 de cada ``sample_step`` píxeles por eje. Con 4, una
            región de 1920x1080 se reduce a 480x270 (16 veces menos trabajo) y aun
            así un carácter de 16 px sigue ocupando 16 píxeles de la miniatura.
        pixel_tolerance: Diferencia mínima en algún canal (0-255) para que un píxel
            cuente como cambiado.
        min_changed_fraction: Fracción mínima de píxeles cambiados para considerar
            que la imagen cambió. 0.0005 equivale a ~0.05 % del área.
    """

    sample_step: int = 4
    pixel_tolerance: int = 24
    min_changed_fraction: float = 0.0005

    def __post_init__(self) -> None:
        if self.sample_step < 1:
            msg = "sample_step debe ser >= 1"
            raise ValueError(msg)
        if not 0 <= self.pixel_tolerance <= _MAX_PIXEL_VALUE:
            msg = "pixel_tolerance debe estar entre 0 y 255"
            raise ValueError(msg)
        if not 0.0 <= self.min_changed_fraction <= 1.0:
            msg = "min_changed_fraction debe estar entre 0 y 1"
            raise ValueError(msg)


class FrameChangeDetector:
    """Decide si una imagen difiere lo suficiente de la última aceptada.

    No es seguro entre hilos: cada hilo de captura usa su propia instancia.
    """

    def __init__(self, config: ChangeDetectorConfig | None = None) -> None:
        self.config = config or ChangeDetectorConfig()
        self._last_digest: int | None = None
        self._reference: NDArray[np.uint8] | None = None

    def reset(self) -> None:
        """Olvida el historial; la siguiente imagen siempre contará como cambio."""
        self._last_digest = None
        self._reference = None

    def has_changed(self, image: BGRAImage) -> bool:
        """Devuelve ``True`` si ``image`` cambió respecto a la última aceptada."""
        step = self.config.sample_step
        # Se descarta el canal alfa (siempre 255 en capturas de pantalla) y se copia
        # a memoria contigua para poder hashearla sin conversiones.
        thumb = np.ascontiguousarray(image[::step, ::step, :3])

        digest = xxhash.xxh3_64_intdigest(thumb)
        if digest == self._last_digest:
            return False
        self._last_digest = digest

        reference = self._reference
        if reference is None or reference.shape != thumb.shape:
            self._reference = thumb
            return True

        delta = np.abs(thumb.astype(np.int16) - reference.astype(np.int16))
        changed_pixels = np.count_nonzero(np.any(delta > self.config.pixel_tolerance, axis=2))
        total_pixels = thumb.shape[0] * thumb.shape[1]
        if changed_pixels / total_pixels < self.config.min_changed_fraction:
            return False

        self._reference = thumb
        return True
