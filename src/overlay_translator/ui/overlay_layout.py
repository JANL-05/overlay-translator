"""Cálculo de dónde y con qué tamaño se dibuja cada bloque de traducción.

Es lógica pura: la medición del texto se inyecta como función, de modo que se
prueba sin Qt y la ventana del overlay solo pinta lo que aquí se decide.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from overlay_translator.config.settings import SubtitlePosition
from overlay_translator.ui.geometry import Rect

if TYPE_CHECKING:
    from overlay_translator.ocr.base import TextColors

if TYPE_CHECKING:
    from collections.abc import Callable

type MeasureText = Callable[[str, int, int], tuple[int, int]]
"""``(texto, tamaño_fuente_px, ancho_máximo) -> (ancho, alto)`` del texto ya ajustado."""

SUBTITLE_GAP_PX: Final = 6
INLINE_GAP_PX: Final = 2
"""Separación mínima entre dos bloques sobre el texto original."""
INLINE_MAX_WIDTH_RATIO: Final = 0.5
"""Fracción del ancho de pantalla hasta la que puede ensancharse un bloque."""
INLINE_PADDING_RATIO: Final = 8
"""En el modo sobre el texto, el margen interior es como mucho 1/8 del alto original."""


@dataclass(frozen=True, slots=True)
class BlockLayout:
    """Bloque listo para pintar: caja de fondo (lógica) y tamaño de fuente."""

    text: str
    rect: Rect
    font_px: int
    padding: int = 0
    """Margen interior entre el fondo y el texto."""
    anchor: Rect | None = None
    """Texto original que tapa el bloque (solo en el modo sobre el texto)."""
    colors: TextColors | None = None
    """Colores del original; ``None`` para usar los de la configuración."""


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
    return BlockLayout(text=text, rect=rect, font_px=font_px, padding=padding)


def layout_inline(
    text: str,
    anchor: Rect,
    screen: Rect,
    measure: MeasureText,
    *,
    font_px: int,
    min_font_px: int,
    padding: int,
    colors: TextColors | None = None,
) -> BlockLayout:
    """Bloque que tapa el texto original en ``anchor``.

    La caja que da el OCR se ajusta mucho al texto. Para que la traducción quepa
    sin invadir el texto vecino (p. ej. el nombre de quien habla en una novela
    visual, justo encima del diálogo), se prueba en este orden:

    1. Con el ancho original, reduciendo la fuente hasta el mínimo.
    2. Ensanchando el bloque hasta lo que ocupe el texto en una línea (como mucho
       la mitad de la pantalla), de nuevo desde la fuente preferida.
    3. Con el ancho máximo y la fuente mínima, creciendo hacia abajo.

    El margen interior se limita a una fracción del alto original: un margen fijo
    de 10 px dentro de una caja de 30 px dejaría la letra diminuta.
    """
    padding = min(padding, max(anchor.height // INLINE_PADDING_RATIO, 1))
    preferred = max(font_px, min_font_px)
    sizes = range(preferred, min_font_px - 1, -1)
    wide_limit = max(anchor.width, int(screen.width * INLINE_MAX_WIDTH_RATIO))

    def fitted_width(size: int) -> int:
        natural, _ = measure(text, size, wide_limit - 2 * padding)
        return max(anchor.width, min(natural + 2 * padding, wide_limit))

    for width_for in (lambda _size: anchor.width, fitted_width):
        for size in sizes:
            width = width_for(size)
            _, text_height = measure(text, size, max(width - 2 * padding, 1))
            if text_height + 2 * padding <= anchor.height:
                rect = Rect(anchor.x, anchor.y, width, anchor.height)
                return _inline_block(text, anchor, screen, rect, (size, padding), colors)

    width = fitted_width(min_font_px)
    _, text_height = measure(text, min_font_px, max(width - 2 * padding, 1))
    height = max(anchor.height, text_height + 2 * padding)
    rect = Rect(anchor.x, anchor.y, width, height)
    return _inline_block(text, anchor, screen, rect, (min_font_px, padding), colors)


def _inline_block(  # noqa: PLR0917 - constructor interno
    text: str,
    anchor: Rect,
    screen: Rect,
    rect: Rect,
    font: tuple[int, int],
    colors: TextColors | None,
) -> BlockLayout:
    font_px, padding = font
    return BlockLayout(
        text=text,
        rect=rect.clamped_into(screen),
        font_px=font_px,
        padding=padding,
        anchor=anchor,
        colors=colors,
    )


def _intersects(a: Rect, b: Rect, gap: int) -> bool:
    return (
        a.x < b.right + gap
        and b.x < a.right + gap
        and a.y < b.bottom + gap
        and b.y < a.bottom + gap
    )


def _covers(rect: Rect, anchor: Rect | None) -> bool:
    return anchor is None or (rect.y <= anchor.y and rect.bottom >= anchor.bottom)


def separate_blocks(
    layouts: tuple[BlockLayout, ...], screen: Rect, *, gap: int = INLINE_GAP_PX
) -> tuple[BlockLayout, ...]:
    """Recoloca los bloques para que ninguno tape a otro.

    Se recorren de arriba abajo. Cuando un bloque choca con otros ya colocados:

    1. Si los de arriba crecieron más allá de su texto original, se suben (crecen
       hacia arriba) mientras sigan tapando ese texto y no choquen con nada.
    2. Si no basta, el bloque actual baja justo debajo de ellos.

    Devuelve los bloques en el mismo orden de entrada.
    """
    order = sorted(range(len(layouts)), key=lambda i: (layouts[i].rect.y, layouts[i].rect.x))
    placed: dict[int, BlockLayout] = {}
    for index in order:
        current = layouts[index]
        rect = current.rect
        for _ in range(len(placed) + 1):
            hits = [i for i, other in placed.items() if _intersects(rect, other.rect, gap)]
            if not hits:
                break
            if _lift(placed, hits, rect.y - gap, screen, gap):
                continue
            rect = Rect(
                rect.x, max(placed[i].rect.bottom for i in hits) + gap, rect.width, rect.height
            )
        placed[index] = replace(current, rect=rect.clamped_into(screen))
    return tuple(placed[i] for i in range(len(layouts)))


def _lift(
    placed: dict[int, BlockLayout], hits: list[int], bottom: int, screen: Rect, gap: int
) -> bool:
    """Sube los bloques ``hits`` hasta acabar en ``bottom`` si siguen tapando su texto."""
    moved: dict[int, BlockLayout] = {}
    for i in hits:
        block = placed[i]
        rect = block.rect.translated(0, min(bottom - block.rect.bottom, 0))
        if rect.y < screen.y or not _covers(rect, block.anchor):
            return False
        others = (other.rect for j, other in placed.items() if j not in hits)
        if any(_intersects(rect, other, gap) for other in others):
            return False
        moved[i] = replace(block, rect=rect)
    placed.update(moved)
    return True
