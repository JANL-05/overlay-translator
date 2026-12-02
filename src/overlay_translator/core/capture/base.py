"""Contrato común de los backends de captura de pantalla."""

from __future__ import annotations

import itertools
import time
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Self

from overlay_translator.core.models import Frame

if TYPE_CHECKING:
    from types import TracebackType

    from overlay_translator.core.models import BGRAImage, Region


class CaptureError(RuntimeError):
    """Fallo al capturar un fotograma. Puede ser transitorio (cambio de resolución, UAC)."""


class CaptureBackendUnavailableError(CaptureError):
    """El backend no puede funcionar en este sistema (otro SO, sin GPU, sin pantalla)."""


class CaptureRegionError(CaptureError, ValueError):
    """La región solicitada queda fuera del área que el backend puede capturar."""


class CaptureBackend(ABC):
    """Backend de captura de pantalla.

    Afinidad de hilo: una instancia debe crearse, usarse y cerrarse **en el mismo
    hilo**. GDI (mss) y COM (dxcam) asocian sus recursos al hilo que los crea, por
    eso el :class:`~overlay_translator.core.capture.worker.CaptureWorker` recibe
    una fábrica y construye el backend dentro de su propio hilo.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self._closed = False
        self._sequence = itertools.count(1)

    def grab(self, region: Region) -> Frame | None:
        """Captura ``region``.

        Devuelve ``None`` cuando el backend sabe que la pantalla no cambió desde la
        captura anterior (DXGI y WGC lo informan sin coste); en ese caso no hay
        nada que procesar.

        Raises:
            CaptureRegionError: si la región no es capturable por este backend.
            CaptureError: si la captura falla.
        """
        if self._closed:
            msg = f"El backend {self.name!r} ya está cerrado"
            raise CaptureError(msg)
        image = self._grab_image(region)
        if image is None:
            return None
        return Frame(
            image=image,
            region=region,
            captured_at_ns=time.perf_counter_ns(),
            sequence=next(self._sequence),
            backend=self.name,
        )

    def close(self) -> None:
        """Libera los recursos nativos. Es idempotente."""
        if not self._closed:
            self._closed = True
            self._close()

    @property
    def closed(self) -> bool:
        """Indica si :meth:`close` ya se llamó."""
        return self._closed

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    @abstractmethod
    def _grab_image(self, region: Region) -> BGRAImage | None:
        """Devuelve los píxeles BGRA de ``region`` o ``None`` si no hay fotograma nuevo."""

    @abstractmethod
    def _close(self) -> None:
        """Libera los recursos nativos del backend."""
