"""Una sola instancia de la aplicación por sesión de usuario.

Dos instancias registrarían los mismos atajos globales (la segunda fallaría),
mostrarían dos iconos en la bandeja y escribirían a la vez en la base de datos.
Se usa un *mutex* con nombre de Win32: el instalador (Inno Setup, ``AppMutex``)
consulta el mismo nombre para pedir que se cierre la aplicación antes de
actualizarla. Windows libera el mutex si el proceso muere, así que un cierre
inesperado nunca impide volver a abrirla.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Final, Self

logger = logging.getLogger(__name__)

MUTEX_NAME: Final = "overlay-translator-instance"
"""Debe coincidir con ``AppMutex`` en ``packaging/installer.iss``."""
_ERROR_ALREADY_EXISTS: Final = 183


class SingleInstance:
    """Mutex con nombre que marca la instancia en ejecución."""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self._handle: int | None = None

    @property
    def held(self) -> bool:
        """Si esta instancia posee el mutex."""
        return self._handle is not None

    def acquire(self) -> bool:
        """Intenta ser la instancia principal.

        Returns:
            ``False`` si ya hay otra instancia. Si el sistema no permite crear el
            mutex (o fuera de Windows) devuelve ``True``: mejor arrancar dos veces
            que no arrancar nunca.
        """
        acquired = True
        if sys.platform == "win32" and self._handle is None:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel32.CreateMutexW(None, 0, self.name)
            error = ctypes.get_last_error()
            if not handle:
                logger.warning("No se pudo crear el mutex %s (error %d)", self.name, error)
            elif error == _ERROR_ALREADY_EXISTS:
                kernel32.CloseHandle(handle)
                acquired = False
            else:
                self._handle = int(handle)
        return acquired

    def release(self) -> None:
        """Libera el mutex si lo tenía."""
        handle, self._handle = self._handle, None
        if sys.platform == "win32" and handle is not None:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle(ctypes.c_void_p(handle))

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()
