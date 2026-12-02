"""Backend de captura por GPU basado en ``dxcam`` (solo Windows).

Ofrece dos modos sobre la misma interfaz:

- ``dxgi``: DXGI Desktop Duplication. Copia el fotograma en la GPU y solo lo baja
  a memoria cuando la pantalla cambió; si no hay fotograma nuevo devuelve
  ``None`` sin coste de CPU.
- ``winrt``: Windows Graphics Capture (WGC). API más moderna, tolera mejor los
  cambios de modo de pantalla.

Limitación actual: captura únicamente el **monitor principal**, cuyo origen en el
escritorio virtual es siempre ``(0, 0)``. Las regiones de otros monitores
producen :class:`CaptureRegionError`; para ellas hay que usar el backend ``mss``.
"""

from __future__ import annotations

import logging
import platform
from typing import TYPE_CHECKING, Literal, Protocol, cast

from overlay_translator.core.capture.base import (
    CaptureBackend,
    CaptureBackendUnavailableError,
    CaptureError,
    CaptureRegionError,
)
from overlay_translator.core.models import Region

if TYPE_CHECKING:
    from overlay_translator.core.models import BGRAImage

type DxcamMode = Literal["dxgi", "winrt"]

logger = logging.getLogger(__name__)


class _DxcamCamera(Protocol):
    """Parte de ``dxcam.DXCamera`` que usamos. dxcam no publica tipos (py.typed),
    así que este protocolo fija el contrato y aísla el resto del código de ``Any``.
    """

    width: int
    height: int

    def grab(
        self,
        region: tuple[int, int, int, int] | None = None,
        copy: bool = True,
        new_frame_only: bool = True,
    ) -> BGRAImage | None: ...

    def release(self) -> None: ...


class DxcamCaptureBackend(CaptureBackend):
    """Captura por GPU del monitor principal mediante DXGI o WGC.

    dxcam mantiene una única cámara por monitor y modo en todo el proceso, así que
    no se deben crear dos instancias simultáneas con el mismo ``mode``.
    """

    def __init__(self, mode: DxcamMode = "dxgi") -> None:
        super().__init__(name=mode)
        # platform.system() en vez de sys.platform: mypy evalúa sys.platform de forma
        # estática y marcaría como inalcanzable una de las dos ramas según el SO.
        if platform.system() != "Windows":
            msg = f"El backend {mode!r} solo está disponible en Windows"
            raise CaptureBackendUnavailableError(msg)
        self._camera = _create_camera(mode)
        self._screen = Region(0, 0, int(self._camera.width), int(self._camera.height))
        logger.debug("dxcam %s iniciado sobre el monitor principal %s", mode, self._screen)

    @property
    def screen_region(self) -> Region:
        """Área capturable: el monitor principal completo."""
        return self._screen

    def _grab_image(self, region: Region) -> BGRAImage | None:
        if not self._screen.contains(region):
            msg = f"{region} queda fuera del monitor principal {self._screen}"
            raise CaptureRegionError(msg)
        try:
            image = self._camera.grab(region=region.as_ltrb(), copy=True, new_frame_only=True)
        except Exception as exc:
            msg = f"dxcam ({self.name}) no pudo capturar {region}: {exc}"
            raise CaptureError(msg) from exc
        return image

    def _close(self) -> None:
        self._camera.release()


def _create_camera(mode: DxcamMode) -> _DxcamCamera:
    """Importa dxcam y crea la cámara del monitor principal en formato BGRA."""
    try:
        # Importación diferida: importar dxcam enumera las GPU y monitores, algo
        # que debe ocurrir en el hilo de captura y nunca fuera de Windows.
        import dxcam  # noqa: PLC0415
    except Exception as exc:
        msg = f"No se pudo cargar dxcam: {exc}"
        raise CaptureBackendUnavailableError(msg) from exc
    try:
        return cast("_DxcamCamera", dxcam.create(output_color="BGRA", backend=mode))
    except Exception as exc:
        msg = f"dxcam no pudo iniciar la captura {mode!r}: {exc}"
        raise CaptureBackendUnavailableError(msg) from exc
