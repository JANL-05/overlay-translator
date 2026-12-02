"""Modelos de datos inmutables compartidos por todas las etapas del pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

type BGRAImage = NDArray[np.uint8]
"""Imagen ``(alto, ancho, 4)`` en orden de canales BGRA, el formato nativo de Windows."""

BGRA_CHANNELS: Final = 4


@dataclass(frozen=True, slots=True)
class Region:
    """Rectángulo de pantalla en coordenadas del escritorio virtual (píxeles físicos).

    ``left`` y ``top`` pueden ser negativos: en configuraciones multimonitor,
    los monitores situados a la izquierda o encima del principal tienen
    coordenadas negativas.
    """

    left: int
    top: int
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            msg = f"La región debe tener tamaño positivo, recibido {self.width}x{self.height}"
            raise ValueError(msg)

    @classmethod
    def from_ltrb(cls, left: int, top: int, right: int, bottom: int) -> Region:
        """Crea una región a partir de sus bordes ``(izquierda, arriba, derecha, abajo)``."""
        return cls(left=left, top=top, width=right - left, height=bottom - top)

    @property
    def right(self) -> int:
        """Borde derecho, exclusivo."""
        return self.left + self.width

    @property
    def bottom(self) -> int:
        """Borde inferior, exclusivo."""
        return self.top + self.height

    @property
    def area(self) -> int:
        """Número de píxeles de la región."""
        return self.width * self.height

    def as_ltrb(self) -> tuple[int, int, int, int]:
        """Devuelve ``(izquierda, arriba, derecha, abajo)``, el formato de mss y dxcam."""
        return (self.left, self.top, self.right, self.bottom)

    def contains(self, other: Region) -> bool:
        """Indica si ``other`` cabe por completo dentro de esta región."""
        return (
            self.left <= other.left
            and self.top <= other.top
            and other.right <= self.right
            and other.bottom <= self.bottom
        )


@dataclass(frozen=True, slots=True, eq=False)
class Frame:
    """Fotograma capturado de una región de la pantalla.

    ``captured_at_ns`` procede de :func:`time.perf_counter_ns`: es monotónico y
    sirve para medir latencias entre etapas, no para mostrar la hora.
    """

    image: BGRAImage
    region: Region
    captured_at_ns: int
    sequence: int
    backend: str

    def __post_init__(self) -> None:
        if self.image.dtype != np.uint8:
            msg = f"La imagen debe ser uint8, recibido {self.image.dtype}"
            raise TypeError(msg)
        expected = (self.region.height, self.region.width, BGRA_CHANNELS)
        if self.image.shape != expected:
            msg = f"Forma de imagen {self.image.shape} no coincide con la región {expected}"
            raise ValueError(msg)
