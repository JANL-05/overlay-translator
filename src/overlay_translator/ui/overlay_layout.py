"""Cálculo de dónde y con qué tamaño se dibuja cada bloque de traducción.

Es lógica pura: la medición del texto se inyecta como función, de modo que se
prueba sin Qt y la ventana del overlay solo pinta lo que aquí se decide.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from overlay_translator.config.settings import SubtitlePosition
from overlay_translator.ui.geometry import Rect

if TYPE_CHECKING:
    from collections.abc import Callable

type MeasureText = Callable[[str, int, int], tuple[int, int]]
"""``(texto, tamaño_fuente_px, ancho_máximo) -> (ancho, alto)`` del texto ya ajustado."""

SUBTITLE_GAP_PX: Final = 6


@dataclass(frozen=True, slots=True)
class BlockLayout:
    """Bloque listo para pintar: caja de fondo (lógica) y tamaño de fuente."""

    text: str
    rect: Rect
    font_px: int


def layout_subtitle(
    text: str,
    region: Rect,
    screen: Rect,
    measure: MeasureText,
    *,
    font_px: int,
    padding: int,
    position: SubtitlePosition,
) -> BlockLayout:
    """Panel del ancho de la región, pegado debajo (o encima) de ella.

    Si no cabe en el lado preferido se usa el contrario; si tampoco, se superpone
    dentro de la región por su borde más cercano. Así nunca queda fuera de pantalla.
    """
    width = min(region.width, screen.width)
    _, text_height = measure(text, font_px, max(width - 2 * padding, 1))
    height = min(text_height + 2 * padding, screen.height)

    below = region.bottom + SUBTITLE_GAP_PX
    above = region.y - SUBTITLE_GAP_PX - height
    fits_below = below + height <= screen.bottom
    fits_above = above >= screen.y

    if position is SubtitlePosition.BELOW:
        y = below if fits_below else above if fits_above else region.bottom - height
    else:
        y = above if fits_above else below if fits_below else region.y

    rect = Rect(region.x, y, width, height).clamped_into(screen)
    return BlockLayout(text=text, rect=rect, font_px=font_px)


def layout_inline(
    text: str,
    anchor: Rect,
    screen: Rect,
    measure: MeasureText,
    *,
    font_px: int,
    min_font_px: int,
    padding: int,
) -> BlockLayout:
    """Bloque que tapa el texto original en ``anchor``.

    Reduce la fuente hasta que la traducción quepa en el alto original (el español
    suele ocupar más que el japonés); si ni con el mínimo cabe, crece hacia abajo.
    """
    max_width = max(anchor.width - 2 * padding, 1)
    size = max(font_px, min_font_px)
    _, text_height = measure(text, size, max_width)
    while size > min_font_px and text_height + 2 * padding > anchor.height:
        size -= 1
        _, text_height = measure(text, size, max_width)

    height = max(anchor.height, text_height + 2 * padding)
    rect = Rect(anchor.x, anchor.y, anchor.width, height).clamped_into(screen)
    return BlockLayout(text=text, rect=rect, font_px=size)
