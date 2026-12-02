"""Selección del backend de captura por nombre."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Literal, get_args

from overlay_translator.core.capture.base import CaptureBackendUnavailableError
from overlay_translator.core.capture.dxcam_backend import DxcamCaptureBackend
from overlay_translator.core.capture.mss_backend import MssCaptureBackend

if TYPE_CHECKING:
    from overlay_translator.core.capture.base import CaptureBackend

type CaptureBackendName = Literal["auto", "dxgi", "winrt", "mss"]

CAPTURE_BACKEND_NAMES: tuple[CaptureBackendName, ...] = get_args(CaptureBackendName.__value__)

logger = logging.getLogger(__name__)


def create_capture_backend(name: CaptureBackendName = "auto") -> CaptureBackend:
    """Crea el backend ``name``.

    ``auto`` prueba DXGI (el más rápido y el que menos CPU consume) y, si no está
    disponible, recurre a mss, que funciona en cualquier sistema con pantalla.

    Debe llamarse desde el hilo que va a usar el backend (ver
    :class:`~overlay_translator.core.capture.base.CaptureBackend`).

    Raises:
        CaptureBackendUnavailableError: si el backend pedido no puede funcionar aquí.
    """
    match name:
        case "dxgi" | "winrt":
            return DxcamCaptureBackend(mode=name)
        case "mss":
            return MssCaptureBackend()
        case "auto":
            try:
                return DxcamCaptureBackend(mode="dxgi")
            except CaptureBackendUnavailableError as exc:
                logger.warning("DXGI no disponible (%s); se usará mss", exc)
                return MssCaptureBackend()
