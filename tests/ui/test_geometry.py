"""Pruebas de la conversión de coordenadas físicas ↔ lógicas."""

from __future__ import annotations

import pytest

from overlay_translator.core.models import Region
from overlay_translator.ui.geometry import Rect, ScreenInfo, ScreenMapper

# Monitor principal 4K al 150 % (2560x1440 lógicos) y secundario 1080p al 100 %
# a su derecha. En Qt 6 el origen del secundario es nativo: x = 3840.
PRIMARY = ScreenInfo("primary", 0, 0, 2560, 1440, 1.5)
SECONDARY = ScreenInfo("secondary", 3840, 0, 1920, 1080, 1.0)
MAPPER = ScreenMapper([PRIMARY, SECONDARY])


def test_physical_region_of_screen() -> None:
    assert PRIMARY.physical_region == Region(0, 0, 3840, 2160)
    assert SECONDARY.physical_region == Region(3840, 0, 1920, 1080)


def test_screen_for_picks_largest_overlap() -> None:
    assert MAPPER.screen_for(Region(100, 100, 50, 50)) is PRIMARY
    assert MAPPER.screen_for(Region(3800, 100, 500, 50)) is SECONDARY
    assert MAPPER.screen_for(Region(-5000, -5000, 10, 10)) is PRIMARY


def test_to_logical_scales_on_hidpi() -> None:
    assert MAPPER.to_logical(Region(300, 1500, 1200, 300)) == Rect(200, 1000, 800, 200)


def test_to_logical_on_secondary_keeps_native_origin() -> None:
    assert MAPPER.to_logical(Region(4000, 100, 400, 200)) == Rect(4000, 100, 400, 200)


@pytest.mark.parametrize("screen", [PRIMARY, SECONDARY])
def test_round_trip(screen: ScreenInfo) -> None:
    region = Region(screen.x + 90, 60, 600, 300)
    assert MAPPER.to_physical(MAPPER.to_logical(region), screen) == region


def test_to_physical_rejects_empty_rect() -> None:
    with pytest.raises(ValueError, match="positivo"):
        MAPPER.to_physical(Rect(0, 0, 0, 10), PRIMARY)


def test_mapper_requires_screens() -> None:
    with pytest.raises(ValueError, match="pantalla"):
        ScreenMapper([])


def test_rect_helpers() -> None:
    a, b = Rect(0, 0, 10, 10), Rect(5, 20, 10, 5)
    assert a.united(b) == Rect(0, 0, 15, 25)
    assert a.translated(3, -2) == Rect(3, -2, 10, 10)
    bounds = Rect(0, 0, 100, 100)
    assert Rect(95, -5, 20, 20).clamped_into(bounds) == Rect(80, 0, 20, 20)
    assert Rect(0, 0, 200, 50).clamped_into(bounds) == Rect(0, 0, 100, 50)
