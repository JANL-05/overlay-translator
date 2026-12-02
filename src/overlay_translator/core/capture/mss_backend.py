"""Backend de captura basado en ``mss`` (GDI BitBlt en Windows, X11 en Linux).

Es el más lento de los backends (copia por CPU y sin detección nativa de cambios),
pero funciona en cualquier sistema con pantalla y sin GPU. Se usa como respaldo.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import mss
import numpy as np
from mss.exception import ScreenShotError

from overlay_translator.core.capture.base import (
    CaptureBackend,
    CaptureBackendUnavailableError,
    CaptureError,
)
from overlay_translator.core.models import BGRA_CHANNELS

if TYPE_CHECKING:
    from overlay_translator.core.models import BGRAImage, Region


class MssCaptureBackend(CaptureBackend):
    """Captura multiplataforma por CPU."""

    def __init__(self) -> None:
        super().__init__(name="mss")
        try:
            self._sct = mss.MSS()
        except (ScreenShotError, OSError) as exc:
            msg = f"mss no puede acceder a la pantalla: {exc}"
            raise CaptureBackendUnavailableError(msg) from exc

    def _grab_image(self, region: Region) -> BGRAImage:
        try:
            shot = self._sct.grab(region.as_ltrb())
        except ScreenShotError as exc:
            msg = f"mss no pudo capturar {region}: {exc}"
            raise CaptureError(msg) from exc
        # Vista sin copia sobre el bytearray de mss: cada grab crea un búfer nuevo,
        # así que el fotograma no se sobrescribe en la siguiente captura.
        pixels = np.frombuffer(shot.raw, dtype=np.uint8)
        return pixels.reshape(shot.height, shot.width, BGRA_CHANNELS)

    def _close(self) -> None:
        self._sct.close()
