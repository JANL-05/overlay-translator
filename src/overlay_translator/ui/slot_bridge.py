"""Puente entre un hilo de trabajo y el hilo de la interfaz.

Los hilos del pipeline dejan su resultado en un :class:`LatestSlot`. Este puente
lo recoge en su propio hilo y lo reemite como señal de Qt; como el receptor vive
en el hilo principal, Qt la encola automáticamente y el slot se ejecuta allí, sin
bloquear nunca al productor ni a la interfaz.
"""

from __future__ import annotations

import threading
from typing import Final, Protocol

from PySide6.QtCore import QObject, Signal

_POLL_TIMEOUT_S: Final = 0.2


class _Source(Protocol):
    def take(self, timeout: float | None = None) -> object | None: ...


class SlotBridge(QObject):
    """Reemite en el hilo de Qt cada elemento publicado en un buzón."""

    item_ready = Signal(object)

    def __init__(self, source: _Source, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._source = source
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)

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
            item = self._source.take(timeout=_POLL_TIMEOUT_S)
            if item is not None and not self._stop.is_set():
                self.item_ready.emit(item)
