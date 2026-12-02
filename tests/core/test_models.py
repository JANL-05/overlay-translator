"""Pruebas de Region y Frame."""

from __future__ import annotations

import numpy as np
import pytest

from overlay_translator.core.models import Frame, Region


class TestRegion:
    def test_edges_and_area(self) -> None:
        region = Region(10, 20, 300, 100)
        assert (region.right, region.bottom) == (310, 120)
        assert region.area == 30_000
        assert region.as_ltrb() == (10, 20, 310, 120)

    def test_from_ltrb_roundtrip(self) -> None:
        assert Region.from_ltrb(-1920, 0, 0, 1080) == Region(-1920, 0, 1920, 1080)

    @pytest.mark.parametrize(("width", "height"), [(0, 10), (10, 0), (-5, 10)])
    def test_rejects_non_positive_size(self, width: int, height: int) -> None:
        with pytest.raises(ValueError, match="tamaño positivo"):
            Region(0, 0, width, height)

    def test_contains(self) -> None:
        screen = Region(0, 0, 1920, 1080)
        assert screen.contains(Region(100, 900, 1820, 180))
        assert screen.contains(screen)
        assert not screen.contains(Region(100, 900, 1821, 180))
        assert not screen.contains(Region(-1, 0, 10, 10))


class TestFrame:
    def test_accepts_matching_bgra_image(self) -> None:
        region = Region(0, 0, 4, 3)
        frame = Frame(np.zeros((3, 4, 4), np.uint8), region, 0, 1, "test")
        assert frame.image.shape == (3, 4, 4)

    def test_rejects_wrong_shape(self) -> None:
        with pytest.raises(ValueError, match="no coincide"):
            Frame(np.zeros((4, 3, 4), np.uint8), Region(0, 0, 4, 3), 0, 1, "test")

    def test_rejects_wrong_dtype(self) -> None:
        with pytest.raises(TypeError, match="uint8"):
            Frame(np.zeros((3, 4, 4), np.float32), Region(0, 0, 4, 3), 0, 1, "test")
