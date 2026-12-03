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


# ------------------------------------------------------------------ Overlay
_GWL_EXSTYLE: Final = -20
_WS_EX_TRANSPARENT: Final = 0x00000020
_WS_EX_TOOLWINDOW: Final = 0x00000080
_WS_EX_LAYERED: Final = 0x00080000
_WS_EX_NOACTIVATE: Final = 0x08000000
_WDA_EXCLUDEFROMCAPTURE: Final = 0x00000011
_HWND_TOPMOST: Final = -1
_SWP_NOSIZE: Final = 0x0001
_SWP_NOMOVE: Final = 0x0002
_SWP_NOACTIVATE: Final = 0x0010
_SWP_NOOWNERZORDER: Final = 0x0200


def make_click_through(hwnd: int) -> bool:
    """Añade los estilos extendidos que hacen la ventana transparente al ratón.

    ``WS_EX_TRANSPARENT | WS_EX_LAYERED`` dejan pasar los clics a la ventana de
    debajo (el juego), ``WS_EX_NOACTIVATE`` impide que robe el foco al mostrarse y
    ``WS_EX_TOOLWINDOW`` la oculta de la barra de tareas y de Alt+Tab. Qt ya pone
    parte de esto con ``WindowTransparentForInput``; se reafirma aquí porque perder
    el foco en un juego a pantalla completa lo minimiza.
    """
    applied = False
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        style = user32.GetWindowLongPtrW(ctypes.c_void_p(hwnd), _GWL_EXSTYLE)
        wanted = _WS_EX_TRANSPARENT | _WS_EX_LAYERED | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW
        user32.SetWindowLongPtrW(ctypes.c_void_p(hwnd), _GWL_EXSTYLE, style | wanted)
        current = user32.GetWindowLongPtrW(ctypes.c_void_p(hwnd), _GWL_EXSTYLE)
        applied = bool(current & wanted == wanted)
    return applied


def exclude_from_capture(hwnd: int) -> bool:
    """Excluye la ventana de cualquier captura de pantalla (Windows 10 2004+).

    Es imprescindible: si el overlay apareciera en la captura, cada traducción
    pintada cambiaría la imagen, provocaría una nueva captura y un bucle de
    retraducciones. Además el OCR leería nuestro propio texto.
    """
    excluded = False
    if sys.platform == "win32":
        set_affinity = ctypes.windll.user32.SetWindowDisplayAffinity
        set_affinity.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        set_affinity.restype = ctypes.c_int
        excluded = bool(set_affinity(ctypes.c_void_p(hwnd), _WDA_EXCLUDEFROMCAPTURE))
        if not excluded:
            logger.warning(
                "SetWindowDisplayAffinity falló (¿Windows anterior a 10 2004?); la ventana "
                "podría aparecer en la captura y el OCR la leería"
            )
    return excluded


def assert_topmost(hwnd: int) -> None:
    """Vuelve a colocar la ventana encima de todo sin activarla ni moverla.

    Algunos juegos en *borderless* se reponen como ``TOPMOST`` al recuperar el foco
    y tapan el overlay; reafirmarlo periódicamente lo corrige a coste despreciable.
    """
    if sys.platform == "win32":
        set_pos = ctypes.windll.user32.SetWindowPos
        set_pos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        set_pos.restype = ctypes.c_int
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_NOOWNERZORDER
        set_pos(ctypes.c_void_p(hwnd), ctypes.c_void_p(_HWND_TOPMOST), 0, 0, 0, 0, flags)
