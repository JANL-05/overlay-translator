"""Selector de región: oscurece las pantallas y deja arrastrar un rectángulo.

Se abre una ventana por monitor (y no una sola gigante) porque cada monitor puede
tener una escala distinta: así cada ventana convierte sus coordenadas con su
propio factor y la región resultante queda en píxeles físicos exactos.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from overlay_translator.ui.geometry import Rect, ScreenInfo, ScreenMapper

if TYPE_CHECKING:
    from PySide6.QtGui import QKeyEvent, QMouseEvent, QPaintEvent, QScreen

    from overlay_translator.core.models import Region

logger = logging.getLogger(__name__)

MIN_SELECTION_PX: Final = 10
_SHADE: Final = QColor(0, 0, 0, 110)
_BORDER: Final = QColor(0, 170, 255)
_HINT = "Arrastra para seleccionar la zona a traducir  ·  Esc para cancelar"


def _screen_info(screen: QScreen) -> ScreenInfo:
    geometry = screen.geometry()
    return ScreenInfo(
        name=screen.name(),
        x=geometry.x(),
        y=geometry.y(),
        width=geometry.width(),
        height=geometry.height(),
        dpr=screen.devicePixelRatio(),
    )


class _SelectionWindow(QWidget):
    """Capa a pantalla completa sobre un monitor."""

    finished = Signal(object)  # Region | None

    def __init__(self, screen: ScreenInfo, mapper: ScreenMapper) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setGeometry(screen.x, screen.y, screen.width, screen.height)
        self._screen = screen
        self._mapper = mapper
        self._origin: QPoint | None = None
        self._current: QPoint | None = None

    def selection(self) -> QRect | None:
        """Rectángulo arrastrado en coordenadas locales de la ventana."""
        if self._origin is None or self._current is None:
            return None
        # QRect(p1, p2) incluye ambos extremos (ancho = dx + 1); se calcula a mano
        # para que arrastrar 200 px dé exactamente 200 px.
        left, top = (
            min(self._origin.x(), self._current.x()),
            min(self._origin.y(), self._current.y()),
        )
        width = abs(self._current.x() - self._origin.x())
        height = abs(self._current.y() - self._origin.y())
        return QRect(left, top, width, height)

    def physical_selection(self) -> Region | None:
        """Selección en píxeles físicos, o ``None`` si es demasiado pequeña."""
        local = self.selection()
        if local is None:
            return None
        logical = Rect(
            self._screen.x + local.x(), self._screen.y + local.y(), local.width(), local.height()
        )
        if logical.width < 1 or logical.height < 1:
            return None
        region = self._mapper.to_physical(logical, self._screen)
        if region.width < MIN_SELECTION_PX or region.height < MIN_SELECTION_PX:
            return None
        return region

    # ---------------------------------------------------------------- Eventos
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - API de Qt
        """Empieza la selección con el botón izquierdo; el derecho cancela."""
        if event.button() == Qt.MouseButton.RightButton:
            self.finished.emit(None)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position().toPoint()
            self._current = self._origin
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - API de Qt
        """Actualiza el rectángulo mientras se arrastra."""
        if self._origin is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - API de Qt
        """Termina la selección; si es muy pequeña se descarta y se puede repetir."""
        if event.button() != Qt.MouseButton.LeftButton or self._origin is None:
            return
        self._current = event.position().toPoint()
        region = self.physical_selection()
        if region is None:
            self._origin = self._current = None
            self.update()
            return
        self.finished.emit(region)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - API de Qt
        """Esc cancela."""
        if event.key() == Qt.Key.Key_Escape:
            self.finished.emit(None)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - API de Qt
        """Oscurece todo salvo la zona seleccionada y muestra su tamaño físico."""
        del event
        painter = QPainter(self)
        try:
            full = self.rect()
            selection = self.selection()
            painter.fillRect(full, _SHADE)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(
                full.adjusted(0, 24, 0, 0),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                _HINT,
            )
            if selection is not None and not selection.isEmpty():
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
                painter.fillRect(selection, Qt.GlobalColor.transparent)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                painter.setPen(QPen(_BORDER, 2))
                painter.drawRect(selection.adjusted(0, 0, -1, -1))
                region = self.physical_selection()
                label = f"{region.width} x {region.height} px" if region else "demasiado pequeña"
                painter.setPen(QColor(255, 255, 255))
                painter.drawText(selection.bottomLeft() + QPoint(4, 18), label)
        finally:
            painter.end()


class RegionSelector(QObject):
    """Coordina una ventana de selección por monitor y emite el resultado una vez."""

    finished = Signal(object)  # Region | None

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._windows: list[_SelectionWindow] = []

    @property
    def active(self) -> bool:
        """Si hay una selección en curso."""
        return bool(self._windows)

    @property
    def windows(self) -> tuple[QWidget, ...]:
        """Ventanas abiertas (una por monitor)."""
        return tuple(self._windows)

    def start(self) -> None:
        """Abre las ventanas de selección; si ya hay una abierta, no hace nada."""
        if self._windows:
            return
        screens = [_screen_info(screen) for screen in QGuiApplication.screens()]
        if not screens:
            logger.error("Qt no informa de ninguna pantalla; no se puede seleccionar región")
            self.finished.emit(None)
            return
        mapper = ScreenMapper(screens)
        for screen in screens:
            window = _SelectionWindow(screen, mapper)
            window.finished.connect(self._finish)
            self._windows.append(window)
            window.show()
        # El foco va a la ventana del monitor donde está el ratón, para que Esc funcione.
        cursor = QCursor.pos()
        cursor_window = next(
            (w for w in self._windows if w.geometry().contains(cursor)), self._windows[0]
        )
        cursor_window.raise_()
        cursor_window.activateWindow()

    def cancel(self) -> None:
        """Cierra la selección sin resultado."""
        self._finish(None)

    def _finish(self, region: object) -> None:
        if not self._windows:
            return
        windows, self._windows = self._windows, []
        for window in windows:
            window.close()
        self.finished.emit(region)
