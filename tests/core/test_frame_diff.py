"""Pruebas del detector de cambios."""

from __future__ import annotations

import numpy as np
import pytest

from overlay_translator.core.frame_diff import ChangeDetectorConfig, FrameChangeDetector
from overlay_translator.core.models import Region
from tests.fakes import solid_image

REGION = Region(0, 0, 400, 200)


def test_first_image_always_counts_as_change() -> None:
    assert FrameChangeDetector().has_changed(solid_image(REGION, 0))


def test_identical_image_is_not_a_change() -> None:
    detector = FrameChangeDetector()
    detector.has_changed(solid_image(REGION, 0))
    assert not detector.has_changed(solid_image(REGION, 0))


def test_new_text_block_is_a_change() -> None:
    detector = FrameChangeDetector()
    base = solid_image(REGION, 0)
    detector.has_changed(base)
    with_text = base.copy()
    with_text[80:100, 40:200, :3] = 255  # una línea de "texto" blanco
    assert detector.has_changed(with_text)


def test_low_amplitude_noise_is_ignored() -> None:
    detector = FrameChangeDetector()
    base = solid_image(REGION, 100)
    detector.has_changed(base)
    rng = np.random.default_rng(seed=1)
    noise = rng.integers(-10, 11, size=base.shape, dtype=np.int16)
    noisy = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    assert not detector.has_changed(noisy)


def test_tiny_change_below_fraction_is_ignored() -> None:
    detector = FrameChangeDetector(ChangeDetectorConfig(sample_step=1, min_changed_fraction=0.01))
    base = solid_image(REGION, 0)
    detector.has_changed(base)
    speck = base.copy()
    speck[0:2, 0:2, :3] = 255  # 4 píxeles de 80 000
    assert not detector.has_changed(speck)


def test_slow_fade_is_eventually_detected() -> None:
    """Cambios pequeños acumulados deben dispararse frente a la referencia aceptada."""
    detector = FrameChangeDetector()
    detector.has_changed(solid_image(REGION, 0))
    results = [detector.has_changed(solid_image(REGION, level)) for level in range(5, 60, 5)]
    assert any(results)


def test_size_change_is_a_change() -> None:
    detector = FrameChangeDetector()
    detector.has_changed(solid_image(REGION, 0))
    assert detector.has_changed(solid_image(Region(0, 0, 200, 100), 0))


def test_reset_forgets_history() -> None:
    detector = FrameChangeDetector()
    image = solid_image(REGION, 7)
    detector.has_changed(image)
    detector.reset()
    assert detector.has_changed(image)


@pytest.mark.parametrize(
    "kwargs",
    [{"sample_step": 0}, {"pixel_tolerance": 256}, {"min_changed_fraction": 1.5}],
)
def test_config_validation(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="debe"):
        ChangeDetectorConfig(**kwargs)  # type: ignore[arg-type]
