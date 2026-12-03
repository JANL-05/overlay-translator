"""Excluye de la captura todas las ventanas de la aplicación.

El OCR lee la pantalla: si una ventana propia (la principal, los ajustes, un aviso,
el menú de la bandeja) quedara encima de la región, el OCR leería nuestra interfaz
en lugar del juego y la traduciría. Con ``WDA_EXCLUDEFROMCAPTURE`` Windows omite
esas ventanas en cualquier captura, así que el OCR ve lo que hay detrás.

Se hace con un filtro de eventos en toda la aplicación, no ventana por ventana:
así ninguna ventana nueva se queda fuera por olvido. Contrapartida: las capturas
de pantalla de Windows (Recortes, Xbox Game Bar) tampoco muestran estas ventanas.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QWidget

from overlay_translator.utils import win32

if TYPE_CHECKING:
    from collections.abc import Callable


class CaptureExclusionFilter(QObject):
    """Filtro que excluye de la captura cada ventana de nivel superior al mostrarse."""

    def __init__(
        self,
        exclude: Callable[[int], bool] = win32.exclude_from_capture,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._exclude = exclude

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - API de Qt
        """Al mostrarse una ventana, la excluye.

        Se aplica en cada ``Show`` (es una llamada barata): un cambio de flags crea
        una ventana nativa nueva, con otro identificador, que también hay que excluir.
        """
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and watched.isWindow():
            self._exclude(int(watched.winId()))
        return False
