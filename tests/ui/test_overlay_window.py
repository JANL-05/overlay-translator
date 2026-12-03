"""Pruebas de la ventana del overlay (Qt offscreen)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from overlay_translator.config.settings import DisplayMode, OverlaySettings, SubtitlePosition
from overlay_translator.core.models import Region
from overlay_translator.ocr.base import TextColors
from overlay_translator.ui.overlay_window import OverlayBlock, OverlayWindow, screen_mapper_from_qt

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot


def make_window(qtbot: QtBot, **overrides: object) -> OverlayWindow:
    window = OverlayWindow(OverlaySettings.model_validate(overrides))
    qtbot.addWidget(window)
    return window


def test_window_is_click_through_and_never_takes_focus(qtbot: QtBot) -> None:
    flags = make_window(qtbot).windowFlags()
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowType.WindowStaysOnTopHint


def test_hidden_until_there_is_text(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    assert not window.isVisible()
    window.show_blocks([OverlayBlock("   ", Region(0, 0, 100, 50))])
    assert not window.isVisible()
    window.show_blocks([OverlayBlock("Hola", Region(0, 0, 100, 50))])
    assert window.isVisible()
    window.clear()
    assert not window.isVisible()


def test_subtitle_mode_joins_blocks_below_region(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    region = Region(0, 0, 400, 100)
    window.set_region(region)
    window.show_blocks(
        [OverlayBlock("Uno", Region(0, 0, 50, 20)), OverlayBlock("Dos", Region(0, 40, 50, 20))]
    )
    assert len(window.layouts) == 1
    layout = window.layouts[0]
    assert layout.text == "Uno\nDos"
    logical = screen_mapper_from_qt().to_logical(region)
    assert layout.rect.y >= logical.bottom
    assert window.geometry().y() == layout.rect.y


def test_inline_mode_places_one_block_per_anchor(qtbot: QtBot) -> None:
    window = make_window(qtbot, display_mode=DisplayMode.INLINE)
    window.show_blocks(
        [
            OverlayBlock("Uno", Region(10, 10, 200, 40)),
            OverlayBlock("Dos", Region(10, 200, 200, 40)),
        ]
    )
    assert [layout.text for layout in window.layouts] == ["Uno", "Dos"]
    mapper = screen_mapper_from_qt()
    assert window.layouts[0].rect.y == mapper.to_logical(Region(10, 10, 200, 40)).y


def test_switching_mode_relayouts(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.set_region(Region(0, 300, 400, 100))
    window.show_blocks([OverlayBlock("Hola", Region(0, 300, 400, 100))])
    below = window.layouts[0].rect
    window.set_settings(OverlaySettings(subtitle_position=SubtitlePosition.ABOVE))
    assert window.layouts[0].rect.bottom <= below.y


def test_toggle_keeps_blocks(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_blocks([OverlayBlock("Hola", Region(0, 0, 100, 50))])
    window.set_enabled(False)
    assert not window.isVisible()
    window.set_enabled(True)
    assert window.isVisible()
    assert window.layouts


def test_paint_does_not_fail(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_blocks([OverlayBlock("Texto de prueba", Region(0, 0, 300, 80))])
    image = window.grab()
    assert not image.isNull()


def test_mapper_from_qt_has_screens(qtbot: QtBot) -> None:
    del qtbot
    assert len(screen_mapper_from_qt().screens) == len(QGuiApplication.screens())


YELLOW_ON_NAVY = TextColors(foreground=(255, 210, 60), background=(20, 20, 35))


def test_inline_mode_copies_original_colors(qtbot: QtBot) -> None:
    window = make_window(qtbot, display_mode=DisplayMode.INLINE)
    window.show_blocks([OverlayBlock("村長", Region(10, 10, 80, 30), colors=YELLOW_ON_NAVY)])
    assert window.layouts[0].colors == YELLOW_ON_NAVY
    window.grab()


def test_colors_are_not_copied_when_disabled_or_in_subtitle_mode(qtbot: QtBot) -> None:
    block = OverlayBlock("村長", Region(10, 10, 80, 30), colors=YELLOW_ON_NAVY)
    disabled = make_window(qtbot, display_mode=DisplayMode.INLINE, match_text_colors=False)
    disabled.show_blocks([block])
    assert disabled.layouts[0].colors is None
    subtitle = make_window(qtbot)
    subtitle.set_region(Region(0, 0, 400, 100))
    subtitle.show_blocks([block])
    assert subtitle.layouts[0].colors is None
