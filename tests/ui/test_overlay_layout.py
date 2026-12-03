"""Pruebas de la colocación de bloques (sin Qt)."""

from __future__ import annotations

from overlay_translator.config.settings import SubtitlePosition
from overlay_translator.ui.geometry import Rect
from overlay_translator.ui.overlay_layout import (
    INLINE_GAP_PX,
    SUBTITLE_GAP_PX,
    BlockLayout,
    layout_inline,
    layout_subtitle,
    separate_blocks,
)

SCREEN = Rect(0, 0, 1920, 1080)


def fixed_measure(text: str, font_px: int, max_width: int) -> tuple[int, int]:
    """Cada carácter mide ``font_px/2`` de ancho; las líneas, ``font_px`` de alto."""
    char_width = max(font_px // 2, 1)
    per_line = max(max_width // char_width, 1)
    lines = sum(max(-(-len(line) // per_line), 1) for line in text.split("\n"))
    return min(len(text) * char_width, max_width), lines * font_px


def subtitle(region: Rect, position: SubtitlePosition, text: str = "Hola") -> Rect:
    return layout_subtitle(
        text, region, SCREEN, fixed_measure, font_px=20, padding=10, position=position
    ).rect


def test_subtitle_below_region() -> None:
    region = Rect(100, 600, 800, 200)
    assert subtitle(region, SubtitlePosition.BELOW) == Rect(
        100, region.bottom + SUBTITLE_GAP_PX, 800, 40
    )


def test_subtitle_above_region() -> None:
    region = Rect(100, 600, 800, 200)
    assert subtitle(region, SubtitlePosition.ABOVE) == Rect(
        100, 600 - SUBTITLE_GAP_PX - 40, 800, 40
    )


def test_subtitle_flips_when_no_room_below() -> None:
    region = Rect(0, 900, 1920, 180)
    rect = subtitle(region, SubtitlePosition.BELOW)
    assert rect.bottom <= region.y


def test_subtitle_flips_when_no_room_above() -> None:
    region = Rect(0, 0, 1920, 200)
    assert subtitle(region, SubtitlePosition.ABOVE).y == region.bottom + SUBTITLE_GAP_PX


def test_subtitle_overlaps_region_when_full_screen() -> None:
    rect = subtitle(SCREEN, SubtitlePosition.BELOW)
    assert rect.bottom == SCREEN.bottom
    rect_above = subtitle(SCREEN, SubtitlePosition.ABOVE)
    assert rect_above.y == SCREEN.y


def test_subtitle_grows_with_long_text() -> None:
    region = Rect(0, 100, 200, 100)
    rect = subtitle(region, SubtitlePosition.BELOW, text="x" * 100)
    assert rect.height == 6 * 20 + 2 * 10  # 100 caracteres / 18 por línea → 6 líneas


def test_inline_keeps_font_when_it_fits() -> None:
    layout = layout_inline(
        "Hola", Rect(50, 50, 400, 60), SCREEN, fixed_measure, font_px=20, min_font_px=10, padding=5
    )
    assert layout.font_px == 20
    assert layout.rect == Rect(50, 50, 400, 60)
    assert layout.anchor == Rect(50, 50, 400, 60)


def test_inline_shrinks_font_to_fit_height() -> None:
    layout = layout_inline(
        "x" * 60, Rect(0, 0, 200, 40), SCREEN, fixed_measure, font_px=20, min_font_px=8, padding=0
    )
    assert layout.font_px < 20
    assert layout.rect.height == 40


def test_inline_grows_when_min_font_is_not_enough() -> None:
    layout = layout_inline(
        "x" * 500, Rect(0, 0, 100, 20), SCREEN, fixed_measure, font_px=20, min_font_px=12, padding=2
    )
    assert layout.font_px == 12
    assert layout.rect.height > 20


def test_inline_stays_on_screen() -> None:
    layout = layout_inline(
        "x" * 500,
        Rect(1800, 1060, 100, 20),
        SCREEN,
        fixed_measure,
        font_px=20,
        min_font_px=12,
        padding=2,
    )
    assert layout.rect.bottom <= SCREEN.bottom


def inline(text: str, anchor: Rect) -> BlockLayout:
    return layout_inline(text, anchor, SCREEN, fixed_measure, font_px=20, min_font_px=14, padding=4)


def overlaps(a: Rect, b: Rect) -> bool:
    return a.x < b.right and b.x < a.right and a.y < b.bottom and b.y < a.bottom


def test_inline_widens_short_label_instead_of_wrapping() -> None:
    name = Rect(100, 600, 40, 28)
    layout = inline("Jefe de la aldea", name)
    assert layout.rect.height == name.height
    assert layout.rect.width > name.width
    assert layout.rect.x == name.x


def test_inline_widening_is_capped_at_half_screen() -> None:
    layout = inline("x" * 1000, Rect(0, 0, 100, 20))
    assert layout.rect.width <= SCREEN.width // 2
    assert layout.font_px == 14


def test_visual_novel_name_and_dialogue_do_not_overlap() -> None:
    name_anchor = Rect(100, 600, 40, 20)
    dialogue_anchor = Rect(100, 630, 900, 60)
    name = inline("Jefe de la aldea, guardián del bosque del norte" * 3, name_anchor)
    dialogue = inline("Bienvenido, viajero.", dialogue_anchor)
    assert overlaps(name.rect, dialogue.rect)

    fixed_name, fixed_dialogue = separate_blocks((name, dialogue), SCREEN)
    assert not overlaps(fixed_name.rect, fixed_dialogue.rect)
    assert fixed_dialogue.rect == dialogue.rect
    assert fixed_name.rect.y <= name_anchor.y
    assert fixed_name.rect.bottom >= name_anchor.bottom
    assert fixed_name.rect.bottom + INLINE_GAP_PX <= fixed_dialogue.rect.y


def test_block_is_pushed_down_when_upper_one_cannot_grow_up() -> None:
    upper = BlockLayout("a", Rect(0, 0, 300, 50), 20, anchor=Rect(0, 0, 300, 50))
    lower = BlockLayout("b", Rect(0, 40, 300, 50), 20, anchor=Rect(0, 40, 300, 50))
    fixed_upper, fixed_lower = separate_blocks((upper, lower), SCREEN)
    assert fixed_upper.rect == upper.rect
    assert fixed_lower.rect.y == upper.rect.bottom + INLINE_GAP_PX


def test_separate_keeps_input_order_and_untouched_blocks() -> None:
    right = BlockLayout("b", Rect(500, 10, 100, 30), 20)
    left = BlockLayout("a", Rect(10, 10, 100, 30), 20)
    assert separate_blocks((right, left), SCREEN) == (right, left)


def test_separate_resolves_chain_of_overlaps() -> None:
    blocks = tuple(
        BlockLayout(str(i), Rect(0, i * 10, 200, 40), 20, anchor=Rect(0, i * 10, 200, 10))
        for i in range(4)
    )
    fixed = separate_blocks(blocks, SCREEN)
    rects = [block.rect for block in fixed]
    for i, a in enumerate(rects):
        for b in rects[i + 1 :]:
            assert not overlaps(a, b)
