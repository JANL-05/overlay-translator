"""Carpetas de la aplicación: configuración, datos, modelos y registros.

Instalada, la aplicación usa las carpetas estándar del usuario que da
``platformdirs`` (en Windows, sin perfil itinerante):

* ``%LOCALAPPDATA%\\overlay-translator``: ``settings.json``, base de datos y modelos.
* ``%LOCALAPPDATA%\\overlay-translator\\Logs``: registros.

Es la misma carpeta que usaba la versión 0.6.0, así que actualizar no pierde nada.

En modo **portable** (un archivo ``portable.txt`` junto al ``.exe``) todo va a la
carpeta ``data`` al lado del ejecutable, para llevar la aplicación en un USB sin
dejar rastro en el perfil. Las claves de API siguen en el Administrador de
credenciales: copiarlas a un archivo junto al ``.exe`` las dejaría en claro.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

import platformdirs

APP_NAME: Final = "overlay-translator"
PORTABLE_MARKER: Final = "portable.txt"
PORTABLE_DATA_DIR: Final = "data"


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Carpetas resueltas para esta ejecución."""

    config_dir: Path
    data_dir: Path
    log_dir: Path
    portable: bool = False

    @property
    def settings_file(self) -> Path:
        """Archivo JSON de configuración."""
        return self.config_dir / "settings.json"

    @property
    def database_file(self) -> Path:
        """Base SQLite con la caché de traducciones y el historial."""
        return self.data_dir / "data.sqlite3"

    @property
    def models_dir(self) -> Path:
        """Modelos descargados bajo demanda (nunca incluidos en el paquete)."""
        return self.data_dir / "models"

    @property
    def log_file(self) -> Path:
        """Registro de la aplicación."""
        return self.log_dir / f"{APP_NAME}.log"


def is_frozen() -> bool:
    """``True`` si se ejecuta desde el ejecutable de PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def executable_dir() -> Path | None:
    """Carpeta del ``.exe`` empaquetado, o ``None`` al ejecutar desde el código."""
    return Path(sys.executable).resolve().parent if is_frozen() else None


def resolve_paths(exe_dir: Path | None) -> AppPaths:
    """Elige las carpetas: portables si hay marcador junto al ``.exe``, si no las del usuario."""
    if exe_dir is not None and (exe_dir / PORTABLE_MARKER).is_file():
        base = exe_dir / PORTABLE_DATA_DIR
        return AppPaths(config_dir=base, data_dir=base, log_dir=base / "logs", portable=True)
    data_dir = Path(platformdirs.user_data_dir(APP_NAME, appauthor=False))
    return AppPaths(
        config_dir=Path(platformdirs.user_config_dir(APP_NAME, appauthor=False)),
        data_dir=data_dir,
        log_dir=Path(platformdirs.user_log_dir(APP_NAME, appauthor=False)),
    )


@cache
def app_paths() -> AppPaths:
    """Carpetas de esta ejecución (se resuelven una vez)."""
    return resolve_paths(executable_dir())
