"""Pruebas del selector de región (Qt offscreen)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from overlay_translator.core.models import Region
from overlay_translator.ui.overlay_window import screen_mapper_from_qt
from overlay_translator.ui.region_selector import RegionSelector

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot


def drag(qtbot: QtBot, start: QPoint, end: QPoint) -> list[object]:
    selector = RegionSelector()
    results: list[object] = []
    selector.finished.connect(results.append)
    selector.start()
    window = selector.windows[0]
    qtbot.addWidget(window)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(window, end)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    return results


def test_drag_emits_physical_region(qtbot: QtBot) -> None:
    results = drag(qtbot, QPoint(50, 40), QPoint(250, 140))
    screen = screen_mapper_from_qt().screens[0]
    expected = Region(
        screen.x + round(50 * screen.dpr),
        screen.y + round(40 * screen.dpr),
        round(200 * screen.dpr),
        round(100 * screen.dpr),
    )
    assert results == [expected]


def test_reverse_drag_is_normalized(qtbot: QtBot) -> None:
    results = drag(qtbot, QPoint(250, 140), QPoint(50, 40))
    assert len(results) == 1
    region = results[0]
    assert isinstance(region, Region)
    assert region.width > 0
    assert region.height > 0


def test_tiny_selection_is_ignored(qtbot: QtBot) -> None:
    assert drag(qtbot, QPoint(10, 10), QPoint(13, 12)) == []


def test_escape_cancels(qtbot: QtBot) -> None:
    selector = RegionSelector()
    results: list[object] = []
    selector.finished.connect(results.append)
    selector.start()
    QTest.keyClick(selector.windows[0], Qt.Key.Key_Escape)
    assert results == [None]
    assert not selector.active


def test_start_twice_is_noop(qtbot: QtBot) -> None:
    del qtbot
    selector = RegionSelector()
    selector.start()
    count = len(selector.windows)
    selector.start()
    assert len(selector.windows) == count
    selector.cancel()
    assert not selector.active
