"""Activar la instancia que ya está en marcha.

El mutex de :mod:`overlay_translator.utils.instance` impide abrir la aplicación dos
veces. Si el usuario vuelve a abrirla (menú Inicio, escritorio), lo esperable es
que aparezca la ventana de la que ya se está ejecutando, no un aviso. La segunda
ejecución se conecta a un ``QLocalServer`` (una tubería con nombre en Windows) y
la primera, al recibir la conexión, muestra su ventana.

Seguridad:

- El servidor solo admite conexiones del mismo usuario (``UserAccessOption``) y
  el nombre incluye el usuario, para no chocar con otras sesiones del equipo.
- No se lee nada de la conexión: conectarse solo puede mostrar la ventana, así
  que un proceso ajeno no puede pedir ninguna otra acción por esta vía.
"""

from __future__ import annotations

import getpass
import hashlib
import logging
from typing import Final

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger(__name__)

SERVER_PREFIX: Final = "overlay-translator-activate"
CONNECT_TIMEOUT_MS: Final = 1000


def server_name(user: str | None = None) -> str:
    """Nombre del servidor para ``user`` (por defecto, el usuario actual).

    El usuario se resume con SHA-256 para que el nombre sea válido aunque tenga
    espacios o caracteres que una tubería no admite.
    """
    name = user if user is not None else getpass.getuser()
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
    return f"{SERVER_PREFIX}-{digest}"


class ActivationServer(QObject):
    """Escucha a las ejecuciones posteriores y emite :attr:`activation_requested`."""

    activation_requested = Signal()

    def __init__(self, name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._name = name or server_name()
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_new_connection)

    @property
    def listening(self) -> bool:
        """Si el servidor está aceptando conexiones."""
        return self._server.isListening()

    def listen(self) -> bool:
        """Empieza a escuchar. Un fallo solo desactiva esta comodidad: se registra y sigue."""
        # En Linux y macOS un cierre inesperado deja el archivo del socket; solo esta
        # instancia tiene el mutex, así que es seguro retirarlo.
        QLocalServer.removeServer(self._name)
        if not self._server.listen(self._name):
            logger.warning(
                "No se pudo abrir el canal de activación %s: %s",
                self._name,
                self._server.errorString(),
            )
            return False
        return True

    def close(self) -> None:
        """Deja de escuchar."""
        self._server.close()

    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is not None:
                socket.disconnectFromServer()
                socket.deleteLater()
        self.activation_requested.emit()


def request_activation(name: str | None = None, timeout_ms: int = CONNECT_TIMEOUT_MS) -> bool:
    """Pide a la instancia en marcha que muestre su ventana; devuelve si lo consiguió."""
    socket = QLocalSocket()
    socket.connectToServer(name or server_name())
    connected = socket.waitForConnected(timeout_ms)
    if connected:
        socket.disconnectFromServer()
    else:
        logger.info("No se pudo contactar con la instancia en marcha: %s", socket.errorString())
    return connected
