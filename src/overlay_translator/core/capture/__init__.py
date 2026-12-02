"""Captura de pantalla: backends intercambiables y el hilo que los ejecuta."""

from overlay_translator.core.capture.base import (
    CaptureBackend,
    CaptureBackendUnavailableError,
    CaptureError,
    CaptureRegionError,
)
from overlay_translator.core.capture.factory import (
    CAPTURE_BACKEND_NAMES,
    CaptureBackendName,
    create_capture_backend,
)
from overlay_translator.core.capture.worker import CaptureStats, CaptureWorker, LatestSlot

__all__ = [
    "CAPTURE_BACKEND_NAMES",
    "CaptureBackend",
    "CaptureBackendName",
    "CaptureBackendUnavailableError",
    "CaptureError",
    "CaptureRegionError",
    "CaptureStats",
    "CaptureWorker",
    "LatestSlot",
    "create_capture_backend",
]
