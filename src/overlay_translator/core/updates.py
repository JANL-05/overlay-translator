"""Aviso de nuevas versiones a partir de las releases de GitHub.

Solo **avisa**: nunca descarga ni ejecuta nada. Descargar e instalar por cuenta
propia exigiría verificar firmas de código que este proyecto no tiene; abrir la
página de la release deja esa decisión al usuario.

La consulta es una petición GET anónima a la API pública de GitHub, como mucho
una vez al día y desactivable en los ajustes. No envía ningún dato de la
aplicación aparte de la versión en el ``User-Agent``. La API permite 60 consultas
por hora y por IP sin autenticar: sobra.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

import httpx

from overlay_translator import __version__

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

REPOSITORY: Final = "JANL-05/overlay-translator"
LATEST_RELEASE_API: Final = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE: Final = f"https://github.com/{REPOSITORY}/releases/"
CHECK_INTERVAL_S: Final = 24 * 60 * 60
REQUEST_TIMEOUT_S: Final = 10.0
_VERSION_PATTERN: Final = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

type Version = tuple[int, int, int]


class UpdateCheckError(RuntimeError):
    """No se pudo saber si hay una versión nueva (red, límite de la API, respuesta rara)."""


@dataclass(frozen=True, slots=True)
class Release:
    """Release publicada en GitHub."""

    version: Version
    url: str

    @property
    def label(self) -> str:
        """Versión legible, p. ej. ``1.2.0``."""
        return ".".join(str(part) for part in self.version)


def parse_version(text: str) -> Version | None:
    """``"v1.2.3"`` o ``"1.2.3"`` → ``(1, 2, 3)``; cualquier otra cosa → ``None``."""
    match = _VERSION_PATTERN.match(text.strip())
    if match is None:
        return None
    major, minor, patch = (int(group) for group in match.groups())
    return major, minor, patch


def is_newer(release: Release, current: str = __version__) -> bool:
    """Si ``release`` es posterior a la versión en ejecución."""
    installed = parse_version(current)
    return installed is not None and release.version > installed


def is_check_due(last_check: float, now: float, interval: float = CHECK_INTERVAL_S) -> bool:
    """Si toca consultar. Un reloj que retrocede (``last_check`` futuro) también cuenta."""
    return last_check > now or now - last_check >= interval


def parse_release(payload: object) -> Release:
    """Valida la respuesta de ``/releases/latest``.

    La URL se reconstruye a partir de la etiqueta en lugar de usar ``html_url``:
    así la aplicación solo puede abrir páginas de este repositorio, aunque la
    respuesta llegara manipulada.
    """
    if not isinstance(payload, dict):
        msg = "respuesta inesperada de GitHub"
        raise UpdateCheckError(msg)
    tag = payload.get("tag_name")
    version = parse_version(tag) if isinstance(tag, str) else None
    if version is None:
        msg = f"etiqueta de versión no reconocida: {tag!r}"
        raise UpdateCheckError(msg)
    return Release(version, f"{RELEASES_PAGE}tag/v{'.'.join(map(str, version))}")


def fetch_latest_release(client: httpx.Client | None = None) -> Release:
    """Consulta la última release estable (GitHub excluye borradores y *pre-releases*)."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": f"overlay-translator/{__version__}",
    }
    own_client = client is None
    http = client or httpx.Client(timeout=REQUEST_TIMEOUT_S, follow_redirects=True)
    try:
        response = http.get(LATEST_RELEASE_API, headers=headers)
        response.raise_for_status()
        return parse_release(response.json())
    except httpx.HTTPStatusError as error:
        msg = f"GitHub respondió {error.response.status_code}"
        raise UpdateCheckError(msg) from error
    except (httpx.HTTPError, ValueError) as error:
        msg = f"no se pudo consultar GitHub: {error}"
        raise UpdateCheckError(msg) from error
    finally:
        if own_client:
            http.close()


@dataclass(frozen=True, slots=True)
class UpdateResult:
    """Lo que devuelve una comprobación en segundo plano."""

    checked_at: float
    release: Release | None = None
    error: str | None = None

    @property
    def update_available(self) -> bool:
        """Si hay una versión más nueva que la instalada."""
        return self.release is not None and is_newer(self.release)


def check_in_background(
    fetch: Callable[[], Release],
    on_result: Callable[[UpdateResult], None],
    clock: Callable[[], float],
) -> threading.Thread:
    """Consulta en un hilo *daemon*: una red lenta nunca retrasa el arranque ni el cierre.

    ``on_result`` se llama **desde ese hilo**; quien lo use en Qt debe reenviarlo al
    hilo de la interfaz (p. ej. con una señal).
    """

    def run() -> None:
        try:
            release = fetch()
        except UpdateCheckError as error:
            logger.info("No se comprobaron actualizaciones: %s", error)
            on_result(UpdateResult(clock(), error=str(error)))
        else:
            on_result(UpdateResult(clock(), release=release))

    thread = threading.Thread(target=run, name="updates", daemon=True)
    thread.start()
    return thread
