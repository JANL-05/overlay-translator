"""Configuración centralizada del registro (logging) de la aplicación."""

from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from pathlib import Path
    from types import TracebackType

type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

LOG_LEVELS: Final[tuple[LogLevel, ...]] = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
LOG_FORMAT: Final = (
    "%(asctime)s.%(msecs)03d | %(levelname)-8s | %(threadName)-12s | %(name)s | %(message)s"
)
DATE_FORMAT: Final = "%H:%M:%S"
FILE_DATE_FORMAT: Final = "%Y-%m-%d %H:%M:%S"
LOG_FILE_MAX_BYTES: Final = 1_000_000
LOG_FILE_BACKUPS: Final = 3

# Librerías de terceros muy verbosas en DEBUG: comtypes registra cada Release()
# de COM y dxcam vuelca una traza inofensiva al no poder instalar su manejador de
# SIGTERM fuera del hilo principal (creamos la cámara en el hilo de captura a
# propósito). httpx registra cada petición en INFO. Se limitan a WARNING para que
# --log-level DEBUG muestre lo nuestro.
NOISY_LOGGERS: Final[tuple[str, ...]] = ("comtypes", "dxcam", "httpx", "httpcore")

logger = logging.getLogger(__name__)


def configure_logging(level: LogLevel = "INFO", log_file: Path | None = None) -> None:
    """Configura el logger raíz.

    Se incluye el nombre del hilo en cada línea porque el pipeline reparte
    captura, OCR, traducción y UI en hilos distintos; sin él, depurar latencias
    entre etapas sería casi imposible.

    Args:
        level: nivel mínimo.
        log_file: archivo adicional con rotación (hasta 4 archivos de 1 MB). El ``.exe`` no tiene
            consola, así que es la única forma de ver qué pasó cuando un usuario
            informa de un fallo. Si no se puede crear, se sigue sin él.
    """
    handlers: list[logging.Handler] = []
    # El .exe de ventana (sin consola) arranca con sys.stderr = None.
    if sys.stderr is not None:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
        handlers.append(stream)
    file_error: OSError | None = None
    if log_file is not None:
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_file,
                maxBytes=LOG_FILE_MAX_BYTES,
                backupCount=LOG_FILE_BACKUPS,
                encoding="utf-8",
                delay=True,
            )
        except OSError as error:
            file_error = error
        else:
            file_handler.setFormatter(logging.Formatter(LOG_FORMAT, FILE_DATE_FORMAT))
            handlers.append(file_handler)
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(level=level, handlers=handlers, force=True)
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    if file_error is not None:
        logger.warning("No se pudo abrir el registro %s: %s", log_file, file_error)


def _log_exception(
    exc_type: type[BaseException],
    exc_value: BaseException,
    traceback: TracebackType | None,
) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, traceback)
        return
    logger.critical("Excepción no capturada", exc_info=(exc_type, exc_value, traceback))


def _log_thread_exception(args: threading.ExceptHookArgs) -> None:
    if args.exc_value is None:
        return
    thread = args.thread.name if args.thread is not None else "?"
    logger.critical(
        "Excepción no capturada en el hilo %s",
        thread,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )


def install_exception_hooks() -> None:
    """Envía al registro las excepciones no capturadas (hilo principal, slots de Qt
    y otros hilos). Sin consola, de otro modo se perderían sin dejar rastro."""
    sys.excepthook = _log_exception
    threading.excepthook = _log_thread_exception
