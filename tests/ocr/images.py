"""Carga de las imágenes de prueba del OCR."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from overlay_translator.core.models import BGRAImage

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ocr"


def load_bgra(name: str) -> BGRAImage:
    """Carga ``tests/fixtures/ocr/<name>.png`` como BGRA (el formato de la captura)."""
    data = np.fromfile(FIXTURES / f"{name}.png", dtype=np.uint8)
    bgr = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if bgr is None:
        msg = f"No se pudo leer {name}.png"
        raise FileNotFoundError(msg)
    return np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA))
