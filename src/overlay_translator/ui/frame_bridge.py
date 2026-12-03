"""Puente entre el hilo de captura y el hilo de la interfaz.

El hilo de captura deja cada frame en un :class:`LatestSlot`. Este puente lo
recoge en su propio hilo y lo reemite como señal de Qt; como el receptor vive en
el hilo principal, Qt la encola automáticamente y el slot se ejecuta allí, sin
bloquear nunca la captura ni la interfaz.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QObject, Signal

if TYPE_CHECKING:
    from overlay_translator.core.capture import LatestSlot
    from overlay_translator.core.models import Frame

_POLL_TIMEOUT_S: Final = 0.2


class FrameBridge(QObject):
    """Reemite en el hilo de Qt los frames publicados por la captura."""

    frame_ready = Signal(object)  # Frame

    def __init__(self, slot: LatestSlot[Frame], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._slot = slot
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="frame-bridge", daemon=True)

    def start(self) -> None:
        """Arranca el hilo lector."""
        self._thread.start()

    def stop(self, timeout: float = 1.0) -> None:
        """Detiene el hilo lector (como mucho tarda ``_POLL_TIMEOUT_S``)."""
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout)

    @property
    def running(self) -> bool:
        """Si el hilo lector sigue activo."""
        return self._thread.is_alive()

    def _run(self) -> None:
        while not self._stop.is_set():
            frame = self._slot.take(timeout=_POLL_TIMEOUT_S)
            if frame is not None and not self._stop.is_set():
                self.frame_ready.emit(frame)
