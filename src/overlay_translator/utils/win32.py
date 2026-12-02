"""Llamadas Win32 mínimas mediante ctypes, sin dependencias externas."""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Final

logger = logging.getLogger(__name__)

# DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 es el handle "pseudo" -4.
_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2: Final = -4


def enable_per_monitor_dpi_awareness() -> bool:
    """Declara el proceso como *Per-Monitor DPI Aware V2*.

    Sin esto, Windows escala virtualmente las coordenadas en pantallas con zoom
    (125 %, 150 %…): la región seleccionada no coincidiría con los píxeles
    capturados y el overlay quedaría desplazado. Debe llamarse **antes** de crear
    cualquier ventana. Devuelve ``True`` si se aplicó; fuera de Windows no hace nada.
    """
    # Patrón "variable + if" en vez de retorno temprano: mypy evalúa sys.platform
    # de forma estática y así ninguna rama queda marcada como inalcanzable.
    applied = False
    if sys.platform == "win32":
        set_context = ctypes.windll.user32.SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_int
        applied = bool(set_context(ctypes.c_void_p(_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)))
        if not applied:
            # Falla también si ya estaba configurado (p. ej. por Qt), lo cual es correcto.
            logger.debug("SetProcessDpiAwarenessContext no aplicó el cambio")
    return applied


def primary_screen_size() -> tuple[int, int] | None:
    """Resolución del monitor principal en píxeles, o ``None`` fuera de Windows.

    Devuelve píxeles físicos solo si antes se llamó a
    :func:`enable_per_monitor_dpi_awareness`.
    """
    size: tuple[int, int] | None = None
    if sys.platform == "win32":
        get_metric = ctypes.windll.user32.GetSystemMetrics
        sm_cxscreen, sm_cyscreen = 0, 1
        size = int(get_metric(sm_cxscreen)), int(get_metric(sm_cyscreen))
    return size
