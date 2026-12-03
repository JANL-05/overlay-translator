"""Descarga verificada de modelos desde Hugging Face.

Los modelos no se incluyen en el repositorio ni en el instalador (NLLB tiene
licencia CC-BY-NC y pesa ~600 MB). Se descargan la primera vez a la carpeta de
datos del usuario con estas garantías:

- **Revisión fijada** (hash de commit): el repositorio remoto puede cambiar, lo
  descargado no.
- **Huella de cada archivo**: SHA-256 para los archivos grandes (LFS) y SHA-1 de
  blob de git para los pequeños, que son los identificadores que publica Hugging
  Face. Un archivo corrupto o alterado se rechaza.
- **Escritura atómica**: se descarga a ``.part`` y se renombra solo si la huella
  coincide; un corte a mitad no deja un modelo roto.
- Un archivo ``.verified`` con la revisión evita volver a calcular las huellas de
  600 MB en cada arranque.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

import httpx

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

logger = logging.getLogger(__name__)

type DownloadProgress = Callable[[int, int], None]
"""``(bytes_descargados, bytes_totales)``."""

CHUNK_BYTES: Final = 1 << 20
DISK_MARGIN: Final = 1.1
MARKER: Final = ".verified"
_TIMEOUT: Final = httpx.Timeout(60.0, connect=15.0)


class ModelDownloadError(RuntimeError):
    """No se pudo descargar o verificar el modelo."""


@dataclass(frozen=True, slots=True)
class RemoteFile:
    """Archivo del repositorio con su tamaño y una de sus huellas."""

    path: str
    size: int
    sha256: str | None = None
    git_sha1: str | None = None

    def __post_init__(self) -> None:
        if (self.sha256 is None) == (self.git_sha1 is None):
            msg = f"{self.path}: indica exactamente una huella (sha256 o git_sha1)"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Modelo en Hugging Face fijado a una revisión concreta."""

    name: str
    repo: str
    revision: str
    files: tuple[RemoteFile, ...]
    host: str = "https://huggingface.co"

    def url(self, file: RemoteFile) -> str:
        """URL de descarga de ``file`` en la revisión fijada."""
        return f"{self.host}/{self.repo}/resolve/{self.revision}/{file.path}"

    @property
    def total_bytes(self) -> int:
        """Tamaño total del modelo."""
        return sum(file.size for file in self.files)


class _Hasher:
    """SHA-256 o SHA-1 de blob de git (``"blob <tamaño>\\0" + contenido``)."""

    def __init__(self, file: RemoteFile) -> None:
        if file.sha256 is not None:
            self._hash = hashlib.sha256()
            self.expected = file.sha256
        else:
            self._hash = hashlib.sha1(f"blob {file.size}\0".encode(), usedforsecurity=False)
            self.expected = file.git_sha1 or ""

    def update(self, data: bytes) -> None:
        self._hash.update(data)

    def matches(self) -> bool:
        return self._hash.hexdigest() == self.expected.lower()


def _file_is_valid(path: Path, file: RemoteFile) -> bool:
    if not path.is_file() or path.stat().st_size != file.size:
        return False
    hasher = _Hasher(file)
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_BYTES):
            hasher.update(chunk)
    return hasher.matches()


def is_installed(spec: ModelSpec, models_dir: Path) -> bool:
    """``True`` si el modelo ya está descargado y verificado en esta revisión."""
    target = models_dir / spec.name
    marker = target / MARKER
    if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != spec.revision:
        return False
    return all(
        (target / file.path).is_file() and (target / file.path).stat().st_size == file.size
        for file in spec.files
    )


def ensure_model(
    spec: ModelSpec,
    models_dir: Path,
    *,
    progress: DownloadProgress | None = None,
    client: httpx.Client | None = None,
) -> Path:
    """Devuelve la carpeta del modelo, descargándolo y verificándolo si hace falta."""
    target = models_dir / spec.name
    if is_installed(spec, models_dir):
        return target
    target.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target).free
    if free < spec.total_bytes * DISK_MARGIN:
        msg = (
            f"no hay espacio para el modelo {spec.name}: necesita "
            f"{spec.total_bytes / 1e6:.0f} MB y quedan {free / 1e6:.0f} MB"
        )
        raise ModelDownloadError(msg)

    own_client = client is None
    http = client or httpx.Client(timeout=_TIMEOUT, follow_redirects=True)
    done = 0
    try:
        for file in spec.files:
            destination = target / file.path
            if not _file_is_valid(destination, file):
                _download(http, spec.url(file), destination, file, done, spec, progress)
            done += file.size
            if progress is not None:
                progress(done, spec.total_bytes)
    finally:
        if own_client:
            http.close()
    (target / MARKER).write_text(spec.revision, encoding="utf-8")
    logger.info("Modelo %s listo en %s", spec.name, target)
    return target


def _download(  # noqa: PLR0917 - función interna
    http: httpx.Client,
    url: str,
    destination: Path,
    file: RemoteFile,
    offset: int,
    spec: ModelSpec,
    progress: DownloadProgress | None,
) -> None:
    partial = destination.with_name(destination.name + ".part")
    hasher = _Hasher(file)
    received = 0
    logger.info("Descargando %s (%d bytes)", url, file.size)
    try:
        with http.stream("GET", url) as response:
            if not response.is_success:
                msg = f"{file.path}: el servidor respondió {response.status_code}"
                raise ModelDownloadError(msg)
            with partial.open("wb") as output:
                for chunk in response.iter_bytes(CHUNK_BYTES):
                    output.write(chunk)
                    hasher.update(chunk)
                    received += len(chunk)
                    if progress is not None:
                        progress(offset + min(received, file.size), spec.total_bytes)
    except httpx.HTTPError as error:
        partial.unlink(missing_ok=True)
        msg = f"{file.path}: fallo de red ({error})"
        raise ModelDownloadError(msg) from error
    except ModelDownloadError:
        partial.unlink(missing_ok=True)
        raise
    if received != file.size or not hasher.matches():
        partial.unlink(missing_ok=True)
        msg = f"{file.path}: la huella no coincide; descarga corrupta o archivo alterado"
        raise ModelDownloadError(msg)
    partial.replace(destination)
