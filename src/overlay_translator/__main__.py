"""Punto de entrada de la aplicación: ``python -m overlay_translator``."""

from __future__ import annotations

import argparse
import logging
import os
import platform
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from overlay_translator import __version__
from overlay_translator.config.paths import app_paths, is_frozen
from overlay_translator.core.capture.factory import CAPTURE_BACKEND_NAMES
from overlay_translator.utils.log import LOG_LEVELS, configure_logging, install_exception_hooks

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from overlay_translator.app import GuiOptions

    type GuiRunner = Callable[[GuiOptions], int]

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """Construye el parser de argumentos de línea de comandos."""
    parser = argparse.ArgumentParser(
        prog="overlay-translator",
        description="Traductor en tiempo real para juegos y aplicaciones mediante OCR.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--log-level",
        choices=LOG_LEVELS,
        default="INFO",
        help="nivel de detalle del registro (por defecto: INFO)",
    )
    parser.add_argument(
        "--settings",
        type=Path,
        default=None,
        metavar="RUTA",
        help="archivo de configuración alternativo (por defecto: el del usuario)",
    )
    parser.add_argument(
        "--capture-backend",
        choices=CAPTURE_BACKEND_NAMES,
        default=None,
        help="fuerza un backend de captura solo para esta ejecución",
    )
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="arranca solo en la bandeja, sin abrir la ventana principal",
    )
    parser.add_argument(
        "--smoke-test",
        type=Path,
        default=None,
        metavar="INFORME",
        help="comprueba que el ejecutable está completo, escribe un informe JSON y sale",
    )
    return parser


def _ensure_std_streams() -> None:
    """El ``.exe`` sin consola arranca con ``sys.stdout``/``sys.stderr`` a ``None``:
    ``--version`` o ``--help`` fallarían al escribir. Se redirigen a ``os.devnull``."""
    devnull = Path(os.devnull)
    if sys.stdout is None:
        sys.stdout = devnull.open("w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = devnull.open("w", encoding="utf-8")


def _run_gui(options: GuiOptions) -> int:
    # Importación diferida: --version y --help no cargan Qt (≈150 ms menos).
    from overlay_translator.app import run_app  # noqa: PLC0415

    return run_app(options)


def main(argv: Sequence[str] | None = None, *, run_gui: GuiRunner | None = None) -> int:
    """Arranca la aplicación y devuelve el código de salida del proceso.

    ``run_gui`` permite a las pruebas sustituir el arranque de la interfaz.
    """
    # Solo el ejecutable escribe un archivo de registro e instala los ganchos de
    # excepciones: desde el código fuente la consola ya muestra ambas cosas.
    log_file: Path | None = None
    if is_frozen():
        _ensure_std_streams()
        log_file = app_paths().log_file
        install_exception_hooks()
    args = build_parser().parse_args(argv)
    configure_logging(args.log_level, log_file)
    logger.info(
        "overlay-translator %s | Python %s | %s %s",
        __version__,
        platform.python_version(),
        platform.system(),
        platform.release(),
    )
    if args.smoke_test is not None:
        from overlay_translator.diagnostics import run_smoke_test  # noqa: PLC0415

        return run_smoke_test(args.smoke_test)
    from overlay_translator.app import GuiOptions  # noqa: PLC0415 - ver _run_gui

    options = GuiOptions(
        settings_path=args.settings,
        capture_backend=args.capture_backend,
        minimized=args.minimized,
    )
    return (run_gui or _run_gui)(options)


if __name__ == "__main__":
    sys.exit(main())
