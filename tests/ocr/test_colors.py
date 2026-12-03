"""Pruebas de la estimación de colores de letra y fondo."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from overlay_translator.core.models import Region
from overlay_translator.ocr.base import TextColors
from overlay_translator.ocr.colors import contrast_ratio, estimate_colors

ORIGIN = Region(100, 200, 200, 80)
BOX = Region(110, 210, 180, 60)


def bgr_to_rgb(bgr: tuple[int, int, int]) -> tuple[int, int, int]:
    return (bgr[2], bgr[1], bgr[0])


def make_image(
    background: tuple[int, int, int],
    text: tuple[int, int, int],
    outline: tuple[int, int, int] | None = None,
) -> np.ndarray:
    """Imagen BGRA con texto de prueba (``cv2.putText`` admite solo latín)."""
    image = np.zeros((ORIGIN.height, ORIGIN.width, 4), np.uint8)
    image[:, :, :3] = background
    image[:, :, 3] = 255
    for value, thickness in (((outline, 7) if outline else (None, 0)), (text, 3)):
        if value is not None:
            cv2.putText(
                image, "Hola", (18, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (*value, 255), thickness
            )
    return image


def close(a: tuple[int, int, int], b: tuple[int, int, int], tolerance: int = 30) -> bool:
    return all(abs(x - y) <= tolerance for x, y in zip(a, b, strict=True))


@pytest.mark.parametrize(
    ("background", "text"),
    [
        ((255, 255, 255), (0, 0, 0)),
        ((40, 20, 20), (60, 210, 255)),
        ((30, 30, 30), (240, 240, 240)),
    ],
)
def test_plain_text_colors(background: tuple[int, int, int], text: tuple[int, int, int]) -> None:
    colors = estimate_colors(make_image(background, text), BOX, ORIGIN)
    assert colors is not None
    assert close(colors.foreground, bgr_to_rgb(text))
    assert close(colors.background, bgr_to_rgb(background), tolerance=2)


def test_outlined_text_takes_fill_not_outline() -> None:
    image = make_image((110, 40, 20), (255, 255, 255), outline=(0, 0, 0))
    colors = estimate_colors(image, BOX, ORIGIN)
    assert colors is not None
    assert min(colors.foreground) > 200


def test_uniform_area_has_no_colors() -> None:
    image = make_image((50, 50, 50), (50, 50, 50))
    assert estimate_colors(image, BOX, ORIGIN) is None


def test_low_contrast_is_rejected() -> None:
    image = make_image((120, 120, 120), (160, 160, 160))
    assert estimate_colors(image, BOX, ORIGIN) is None


def test_tiny_or_outside_box_has_no_colors() -> None:
    image = make_image((255, 255, 255), (0, 0, 0))
    assert estimate_colors(image, Region(150, 230, 2, 2), ORIGIN) is None
    assert estimate_colors(image, Region(900, 900, 50, 50), ORIGIN) is None


def test_contrast_ratio_bounds() -> None:
    assert contrast_ratio((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)
    assert contrast_ratio((10, 20, 30), (10, 20, 30)) == pytest.approx(1.0)


def test_hex() -> None:
    assert TextColors.hex((255, 200, 0)) == "#FFC800"
