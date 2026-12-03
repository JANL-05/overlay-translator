"""Claves de API de los servicios de traducción.

Nunca se guardan en ``settings.json`` ni en el repositorio:

1. **Variable de entorno** (``OVERLAY_TRANSLATOR_DEEPL_KEY``…): tiene prioridad,
   para pruebas o para quien prefiera un ``.env`` cargado por su terminal.
2. **Administrador de credenciales de Windows** vía ``keyring``: lo que se guarda
   desde el diálogo de configuración. Está cifrado con la cuenta del usuario.
"""

from __future__ import annotations

import logging
import os
from enum import StrEnum
from typing import Final, Protocol

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

logger = logging.getLogger(__name__)

SERVICE: Final = "overlay-translator"
"""Nombre con el que aparecen las claves en el Administrador de credenciales."""


class SecretName(StrEnum):
    """Claves que puede necesitar la aplicación."""

    DEEPL = "deepl"
    GOOGLE = "google"
    LLM = "llm"

    @property
    def env_var(self) -> str:
        """Variable de entorno que, si existe, sustituye a la clave guardada."""
        return f"OVERLAY_TRANSLATOR_{self.name}_KEY"


class SecretStoreError(RuntimeError):
    """El almacén de credenciales del sistema no está disponible o falló."""


class SecretStore(Protocol):
    """Lectura y escritura de claves; se sustituye en las pruebas."""

    def get(self, name: SecretName) -> str | None:
        """La clave, o ``None`` si no hay ninguna."""
        ...

    def set(self, name: SecretName, value: str) -> None:
        """Guarda (o reemplaza) la clave."""
        ...

    def delete(self, name: SecretName) -> None:
        """Borra la clave si existe."""
        ...


class KeyringSecretStore:
    """Variables de entorno primero y, si no, el almacén seguro del sistema."""

    def get(self, name: SecretName) -> str | None:
        """La clave de la variable de entorno o del almacén del sistema."""
        from_env = os.environ.get(name.env_var, "").strip()
        if from_env:
            return from_env
        try:
            stored = keyring.get_password(SERVICE, name.value)
        except KeyringError as error:
            logger.warning("No se pudo leer la clave %s: %s", name.value, error)
            return None
        return stored.strip() if stored and stored.strip() else None

    def set(self, name: SecretName, value: str) -> None:
        """Guarda la clave en el almacén del sistema."""
        value = value.strip()
        if not value:
            self.delete(name)
            return
        try:
            keyring.set_password(SERVICE, name.value, value)
        except KeyringError as error:
            msg = f"no se pudo guardar la clave de {name.value}: {error}"
            raise SecretStoreError(msg) from error

    def delete(self, name: SecretName) -> None:
        """Borra la clave del almacén del sistema (no toca las variables de entorno)."""
        try:
            keyring.delete_password(SERVICE, name.value)
        except PasswordDeleteError:
            return
        except KeyringError as error:
            msg = f"no se pudo borrar la clave de {name.value}: {error}"
            raise SecretStoreError(msg) from error
