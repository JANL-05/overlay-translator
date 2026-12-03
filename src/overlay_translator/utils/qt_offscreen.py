"""Qt sin pantalla (plataforma ``offscreen``) con las fuentes del sistema.

La plataforma ``offscreen`` no usa DirectWrite: busca las fuentes con FreeType en
``QT_QPA_FONTDIR`` y, si no está definida, en ``PySide6/lib/fonts``, que ya no
viene con Qt. En Windows eso deja Qt sin fuentes: el icono sale sin el carácter
訳 y la prueba de humo no tiene texto japonés que leer. Apuntar a
``%WINDIR%\\Fonts`` lo resuelve sin incluir fuentes en el paquete.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import MutableMapping

FONT_DIR_VARIABLE: Final = "QT_QPA_FONTDIR"


def system_font_dir(environ: MutableMapping[str, str], platform: str) -> Path | None:
    """Carpeta de fuentes del sistema para ``offscreen``, si hay que indicarla."""
    if platform != "win32":
        return None  # En Linux y macOS, fontconfig y CoreText ya las encuentran.
    windir = environ.get("WINDIR") or environ.get("SYSTEMROOT")
    return Path(windir) / "Fonts" if windir else None


def use_system_fonts(
    environ: MutableMapping[str, str] | None = None, platform: str = sys.platform
) -> None:
    """Define ``QT_QPA_FONTDIR`` si falta. Hay que llamarla antes de crear la aplicación Qt."""
    env = os.environ if environ is None else environ
    if FONT_DIR_VARIABLE in env:
        return
    font_dir = system_font_dir(env, platform)
    if font_dir is not None:
        env[FONT_DIR_VARIABLE] = str(font_dir)
