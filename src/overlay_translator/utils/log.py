"""Configuración centralizada del registro (logging) de la aplicación."""

from __future__ import annotations

import logging
from typing import Final, Literal

type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

LOG_LEVELS: Final[tuple[LogLevel, ...]] = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
LOG_FORMAT: Final = (
    "%(asctime)s.%(msecs)03d | %(levelname)-8s | %(threadName)-12s | %(name)s | %(message)s"
)
DATE_FORMAT: Final = "%H:%M:%S"

# Librerías de terceros muy verbosas en DEBUG: comtypes registra cada Release()
# de COM y dxcam vuelca una traza inofensiva al no poder instalar su manejador de
# SIGTERM fuera del hilo principal (creamos la cámara en el hilo de captura a
# propósito). httpx registra cada petición en INFO. Se limitan a WARNING para que
# --log-level DEBUG muestre lo nuestro.
NOISY_LOGGERS: Final[tuple[str, ...]] = ("comtypes", "dxcam", "httpx", "httpcore")


def configure_logging(level: LogLevel = "INFO") -> None:
    """Configura el logger raíz.

    Se incluye el nombre del hilo en cada línea porque el pipeline repartirá
    captura, OCR, traducción y UI en hilos distintos; sin él, depurar latencias
    entre etapas sería casi imposible.
    """
    logging.basicConfig(level=level, format=LOG_FORMAT, datefmt=DATE_FORMAT, force=True)
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
