"""Punto de entrada de la aplicación: ``python -m overlay_translator``."""

from __future__ import annotations

import argparse
import logging
import platform
import sys
from typing import TYPE_CHECKING

from overlay_translator import __version__
from overlay_translator.utils.log import LOG_LEVELS, configure_logging

if TYPE_CHECKING:
    from collections.abc import Sequence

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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Arranca la aplicación y devuelve el código de salida del proceso."""
    args = build_parser().parse_args(argv)
    configure_logging(args.log_level)
    logger.info(
        "overlay-translator %s | Python %s | %s %s",
        __version__,
        platform.python_version(),
        platform.system(),
        platform.release(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
