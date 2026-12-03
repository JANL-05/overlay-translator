"""Arranque de la aplicación gráfica (Qt)."""

from __future__ import annotations

import logging
import signal
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from overlay_translator import __version__
from overlay_translator.config.settings import SettingsStore
from overlay_translator.ui.controller import AppController
from overlay_translator.utils.instance import SingleInstance

if TYPE_CHECKING:
    from pathlib import Path

    from overlay_translator.core.capture import CaptureBackendName

logger = logging.getLogger(__name__)

# Qt no devuelve el control a Python mientras espera eventos, así que Ctrl+C en la
# consola no se procesaría hasta el siguiente evento. Un temporizador vacío
# despierta al intérprete con esta frecuencia para que la señal se atienda.
_SIGNAL_WAKEUP_MS: Final = 250


@dataclass(frozen=True, slots=True)
class GuiOptions:
    """Opciones de arranque que llegan desde la línea de comandos."""

    settings_path: Path | None = None
    capture_backend: CaptureBackendName | None = None


def run_app(options: GuiOptions) -> int:
    """Crea la aplicación Qt, arranca el controlador y entra en el bucle de eventos.

    No se llama a ``enable_per_monitor_dpi_awareness``: Qt 6 ya declara el proceso
    *Per-Monitor DPI Aware V2* al crear ``QApplication`` y hacerlo dos veces solo
    produce un aviso.
    """
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if not isinstance(app, QApplication):
        msg = "Ya existe una QCoreApplication sin interfaz gráfica"
        raise TypeError(msg)
    app.setApplicationName("overlay-translator")
    app.setApplicationVersion(__version__)
    # Sin ventana principal: cerrar un diálogo no debe terminar la aplicación.
    app.setQuitOnLastWindowClosed(False)

    instance = SingleInstance()
    if not instance.acquire():
        logger.info("Ya hay otra instancia en ejecución")
        QMessageBox.information(
            None,
            "Overlay Translator",
            "Overlay Translator ya se está ejecutando.\n\n"
            "Búscalo en la bandeja del sistema (icono 訳), junto al reloj.",
        )
        return 0
    with instance:
        return _run_controller(app, options)


def _run_controller(app: QApplication, options: GuiOptions) -> int:
    store = SettingsStore(options.settings_path)
    logger.info("Configuración en %s", store.path)
    controller = AppController(store, backend_override=options.capture_backend)
    app.aboutToQuit.connect(controller.shutdown)

    previous_handler = signal.signal(signal.SIGINT, lambda *_: app.quit())
    wakeup = QTimer()
    wakeup.timeout.connect(lambda: None)
    wakeup.start(_SIGNAL_WAKEUP_MS)
    try:
        controller.start()
        return app.exec()
    finally:
        wakeup.stop()
        signal.signal(signal.SIGINT, previous_handler)
