"""Pruebas de los backends y la fábrica.

Las marcadas con ``hardware`` capturan la pantalla real y solo se ejecutan en
Windows fuera de CI. Para lanzarlas solas: ``uv run pytest -m hardware``.
"""

from __future__ import annotations

import sys

import pytest

from overlay_translator.core.capture import (
    CaptureBackendUnavailableError,
    CaptureError,
    CaptureRegionError,
    create_capture_backend,
)
from overlay_translator.core.capture import factory as factory_module
from overlay_translator.core.capture.dxcam_backend import DxcamCaptureBackend
from overlay_translator.core.models import Region
from tests.fakes import ScriptedBackend

SMALL_REGION = Region(0, 0, 320, 180)


def test_grab_after_close_raises() -> None:
    backend = ScriptedBackend([1])
    backend.close()
    backend.close()  # idempotente
    with pytest.raises(CaptureError, match="cerrado"):
        backend.grab(SMALL_REGION)


def test_frames_carry_metadata() -> None:
    with ScriptedBackend([1, 2]) as backend:
        first = backend.grab(SMALL_REGION)
        second = backend.grab(SMALL_REGION)
    assert first is not None
    assert second is not None
    assert (first.sequence, second.sequence) == (1, 2)
    assert first.backend == "scripted"
    assert second.captured_at_ns >= first.captured_at_ns


@pytest.mark.skipif(sys.platform == "win32", reason="comprueba el comportamiento fuera de Windows")
def test_dxcam_is_unavailable_outside_windows() -> None:
    with pytest.raises(CaptureBackendUnavailableError, match="Windows"):
        DxcamCaptureBackend()


def test_auto_falls_back_to_mss(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(mode: str = "dxgi") -> ScriptedBackend:
        raise CaptureBackendUnavailableError(f"{mode} no disponible")

    monkeypatch.setattr(factory_module, "DxcamCaptureBackend", unavailable)
    monkeypatch.setattr(factory_module, "MssCaptureBackend", lambda: ScriptedBackend([1]))
    backend = create_capture_backend("auto")
    assert backend.name == "scripted"


@pytest.mark.hardware
@pytest.mark.parametrize("name", ["mss", "dxgi", "winrt"])
def test_real_backend_captures_screen(name: factory_module.CaptureBackendName) -> None:
    with create_capture_backend(name) as backend:
        # DXGI/WGC devuelven None si la pantalla no cambió: se reintenta un momento.
        frame = None
        for _ in range(60):
            frame = backend.grab(SMALL_REGION)
            if frame is not None:
                break
    if frame is None and name != "mss":
        pytest.skip("la pantalla no cambió durante la prueba; mueve el ratón y repite")
    assert frame is not None
    assert frame.image.shape == (180, 320, 4)


@pytest.mark.hardware
def test_dxgi_rejects_region_outside_primary_monitor() -> None:
    with DxcamCaptureBackend("dxgi") as backend:
        outside = Region(backend.screen_region.right, 0, 100, 100)
        with pytest.raises(CaptureRegionError):
            backend.grab(outside)
