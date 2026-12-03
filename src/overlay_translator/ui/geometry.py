"""Geometría pura (sin Qt): rectángulos lógicos y conversión píxel físico ↔ lógico.

La captura trabaja en **píxeles físicos** (lo que ve DXGI), pero Qt posiciona las
ventanas en **píxeles lógicos** (físicos / escala de Windows). Con una pantalla al
150 %, una región física de 300 px de alto mide 200 px lógicos. Si no se
convierte, el overlay queda desplazado y del tamaño equivocado.

En Qt 6 con *Per-Monitor DPI Awareness V2* (el modo por defecto en Windows), el
origen de cada pantalla se expresa en coordenadas nativas y el tamaño en lógicas,
así que la conversión es ``lógico = origen + (físico - origen) / dpr``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from overlay_translator.core.models import Region

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True, slots=True)
class Rect:
    """Rectángulo en píxeles lógicos de Qt. Admite tamaño cero."""

    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        """Coordenada x exclusiva del borde derecho."""
        return self.x + self.width

    @property
    def bottom(self) -> int:
        """Coordenada y exclusiva del borde inferior."""
        return self.y + self.height

    def united(self, other: Rect) -> Rect:
        """Menor rectángulo que contiene a ambos."""
        left, top = min(self.x, other.x), min(self.y, other.y)
        right, bottom = max(self.right, other.right), max(self.bottom, other.bottom)
        return Rect(left, top, right - left, bottom - top)

    def translated(self, dx: int, dy: int) -> Rect:
        """Copia desplazada."""
        return Rect(self.x + dx, self.y + dy, self.width, self.height)

    def clamped_into(self, bounds: Rect) -> Rect:
        """Desplaza (sin redimensionar salvo que no quepa) para quedar dentro de ``bounds``."""
        width, height = min(self.width, bounds.width), min(self.height, bounds.height)
        x = min(max(self.x, bounds.x), bounds.right - width)
        y = min(max(self.y, bounds.y), bounds.bottom - height)
        return Rect(x, y, width, height)


@dataclass(frozen=True, slots=True)
class ScreenInfo:
    """Monitor tal como lo describe Qt: origen nativo, tamaño lógico y escala."""

    name: str
    x: int
    y: int
    width: int
    height: int
    dpr: float

    @property
    def logical_rect(self) -> Rect:
        """Área del monitor en coordenadas lógicas."""
        return Rect(self.x, self.y, self.width, self.height)

    @property
    def physical_region(self) -> Region:
        """Área del monitor en píxeles físicos (la que ve la captura)."""
        return Region(self.x, self.y, round(self.width * self.dpr), round(self.height * self.dpr))


def _overlap(a: Region, b: Region) -> int:
    width = min(a.right, b.right) - max(a.left, b.left)
    height = min(a.bottom, b.bottom) - max(a.top, b.top)
    return max(width, 0) * max(height, 0)


class ScreenMapper:
    """Convierte coordenadas entre la captura (físicas) y Qt (lógicas)."""

    def __init__(self, screens: Sequence[ScreenInfo]) -> None:
        if not screens:
            msg = "Se necesita al menos una pantalla"
            raise ValueError(msg)
        self.screens = tuple(screens)

    def screen_for(self, region: Region) -> ScreenInfo:
        """Pantalla que contiene la mayor parte de ``region`` (la primera si ninguna)."""
        return max(self.screens, key=lambda screen: _overlap(screen.physical_region, region))

    def to_logical(self, region: Region) -> Rect:
        """Región física → rectángulo lógico, usando la escala de su pantalla."""
        screen = self.screen_for(region)
        left = screen.x + round((region.left - screen.x) / screen.dpr)
        top = screen.y + round((region.top - screen.y) / screen.dpr)
        right = screen.x + round((region.right - screen.x) / screen.dpr)
        bottom = screen.y + round((region.bottom - screen.y) / screen.dpr)
        return Rect(left, top, right - left, bottom - top)

    def to_physical(self, rect: Rect, screen: ScreenInfo) -> Region:
        """Rectángulo lógico dibujado en ``screen`` → región física para la captura.

        Raises:
            ValueError: si el rectángulo tiene tamaño cero.
        """
        left = screen.x + round((rect.x - screen.x) * screen.dpr)
        top = screen.y + round((rect.y - screen.y) * screen.dpr)
        right = screen.x + round((rect.right - screen.x) * screen.dpr)
        bottom = screen.y + round((rect.bottom - screen.y) * screen.dpr)
        return Region.from_ltrb(left, top, right, bottom)
