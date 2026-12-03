"""Pruebas del preprocesado."""

from __future__ import annotations

import numpy as np
import pytest

from overlay_translator.config.settings import BinarizeMode, OcrSettings
from overlay_translator.ocr.preprocess import PreprocessConfig, preprocess


def gradient_bgra(height: int = 20, width: int = 40) -> np.ndarray:
    image = np.zeros((height, width, 4), dtype=np.uint8)
    image[..., 0] = np.linspace(0, 255, width, dtype=np.uint8)
    image[..., 1] = 128
    image[..., 2] = 30
    image[..., 3] = 255
    return image


def test_default_only_drops_alpha() -> None:
    image = gradient_bgra()
    prepared = preprocess(image, PreprocessConfig())
    assert prepared.image.shape == (20, 40, 3)
    assert prepared.scale == 1.0
    np.testing.assert_array_equal(prepared.image, image[..., :3])
    assert prepared.image.flags.c_contiguous


def test_upscale_changes_size_and_scale() -> None:
    prepared = preprocess(gradient_bgra(), PreprocessConfig(upscale=2.5))
    assert prepared.image.shape == (50, 100, 3)
    assert prepared.scale == 2.5


@pytest.mark.parametrize("mode", [BinarizeMode.OTSU, BinarizeMode.ADAPTIVE])
def test_binarize_produces_two_levels(mode: BinarizeMode) -> None:
    prepared = preprocess(gradient_bgra(), PreprocessConfig(binarize=mode))
    assert set(np.unique(prepared.image)) <= {0, 255}
    channels = prepared.image
    assert np.array_equal(channels[..., 0], channels[..., 1])


def test_grayscale_and_invert() -> None:
    image = np.zeros((4, 4, 4), dtype=np.uint8)
    image[..., 3] = 255
    gray = preprocess(image, PreprocessConfig(grayscale=True)).image
    inverted = preprocess(image, PreprocessConfig(invert=True)).image
    assert gray.max() == 0
    assert inverted.min() == 255


def test_upscale_below_one_is_rejected() -> None:
    with pytest.raises(ValueError, match="upscale"):
        PreprocessConfig(upscale=0.5)


def test_from_settings() -> None:
    config = PreprocessConfig.from_settings(
        OcrSettings(upscale=2.0, grayscale=True, binarize=BinarizeMode.OTSU)
    )
    assert config == PreprocessConfig(upscale=2.0, grayscale=True, binarize=BinarizeMode.OTSU)
