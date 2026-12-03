"""Controles reutilizables de la ventana de ajustes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QColorDialog, QPushButton, QSizePolicy, QWidget

from overlay_translator.config.settings import DisplayMode

if TYPE_CHECKING:
    from PySide6.QtGui import QPaintEvent

    from overlay_translator.config.settings import OverlaySettings

PREVIEW_TEXT: Final = "村長：よく来たな、旅の者よ。\n→ Jefe: Bienvenido, viajero."
_CHECKER_PX: Final = 12
_CHECKER_LIGHT: Final = QColor(96, 112, 128)
_CHECKER_DARK: Final = QColor(64, 76, 88)


class ColorButton(QPushButton):
    """Botón que muestra un color ``#RRGGBB`` y abre el selector al pulsarlo."""

    color_changed = Signal(str)

    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(110)
        self._color = color
        self.clicked.connect(self._choose)
        self._refresh()

    @property
    def color(self) -> str:
        """Color actual en mayúsculas (``#RRGGBB``)."""
        return self._color

    def set_color(self, color: str) -> None:
        """Cambia el color y avisa si es distinto."""
        color = QColor(color).name().upper()
        if color != self._color:
            self._color = color
            self._refresh()
            self.color_changed.emit(color)

    def _choose(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self, "Elegir color")
        if chosen.isValid():
            self.set_color(chosen.name())

    def _refresh(self) -> None:
        ink = "#000000" if QColor(self._color).lightness() > 128 else "#FFFFFF"  # noqa: PLR2004
        self.setText(self._color)
        self.setStyleSheet(f"background-color: {self._color}; color: {ink};")


class OverlayPreview(QWidget):
    """Muestra un bloque de texto con el estilo elegido sobre un fondo a cuadros.

    El fondo a cuadros hace visible la opacidad del recuadro, igual que el juego
    se ve a través del overlay real.
    """

    def __init__(self, settings: OverlaySettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(110)

    @property
    def settings(self) -> OverlaySettings:
        """Estilo que se está mostrando."""
        return self._settings

    def set_settings(self, settings: OverlaySettings) -> None:
        """Actualiza el estilo y repinta."""
        self._settings = settings
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - API de Qt
        """Tamaño preferido."""
        return QSize(420, 120)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - API de Qt
        """Pinta el fondo a cuadros y el bloque de ejemplo."""
        del event
        style = self._settings
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            for y in range(0, self.height(), _CHECKER_PX):
                for x in range(0, self.width(), _CHECKER_PX):
                    dark = (x // _CHECKER_PX + y // _CHECKER_PX) % 2
                    painter.fillRect(
                        x, y, _CHECKER_PX, _CHECKER_PX, _CHECKER_DARK if dark else _CHECKER_LIGHT
                    )
            background = QColor(style.background_color)
            background.setAlphaF(style.background_opacity)
            font = QFont(style.font_family)
            font.setPixelSize(style.font_size_px)
            painter.setFont(font)
            margin = 10
            area = self.rect().adjusted(margin, margin, -margin, -margin)
            flags = Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
            flags |= (
                Qt.AlignmentFlag.AlignHCenter
                if style.display_mode is DisplayMode.SUBTITLE
                else Qt.AlignmentFlag.AlignLeft
            )
            text_box = area.adjusted(
                style.padding_px, style.padding_px, -style.padding_px, -style.padding_px
            )
            used = painter.boundingRect(text_box, int(flags), PREVIEW_TEXT)
            box = used.adjusted(
                -style.padding_px, -style.padding_px, style.padding_px, style.padding_px
            ).intersected(area)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(background)
            painter.drawRoundedRect(QRectF(box), style.corner_radius_px, style.corner_radius_px)
            painter.setPen(QColor(style.text_color))
            painter.drawText(text_box, int(flags), PREVIEW_TEXT)
        finally:
            painter.end()
