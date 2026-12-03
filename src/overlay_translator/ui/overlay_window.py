"""Ventana transparente, *click-through* y siempre encima donde se pinta la traducción.

Decisiones:

- **Una sola ventana** que abarca todos los bloques visibles: cada ventana
  *layered* extra cuesta composición en DWM; una basta.
- **Pintado con QPainter** y no con widgets (QLabel…): no hay árbol de widgets que
  recalcular y cada actualización es un único repintado.
- **Excluida de la captura** (``WDA_EXCLUDEFROMCAPTURE``) para que el OCR nunca lea
  nuestro propio texto ni se forme un bucle captura → traducción → captura.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

from overlay_translator.config.settings import DisplayMode, OverlaySettings
from overlay_translator.ui.geometry import Rect, ScreenInfo, ScreenMapper
from overlay_translator.ui.overlay_layout import (
    BlockLayout,
    MeasureText,
    layout_inline,
    layout_subtitle,
    separate_blocks,
)
from overlay_translator.utils import win32

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PySide6.QtGui import QHideEvent, QShowEvent

    from overlay_translator.core.models import Region
    from overlay_translator.ocr.base import TextColors

logger = logging.getLogger(__name__)

TOPMOST_REASSERT_MS: Final = 1000
_MAX_TEXT_HEIGHT: Final = 100_000
MATCHED_OPACITY: Final = 1.0
"""Opacidad del fondo copiado: tapa del todo el japonés y, al ser del mismo color
que la caja original, no se nota el recuadro."""
_WRAP_FLAGS: Final = Qt.TextFlag.TextWordWrap


@dataclass(frozen=True, slots=True)
class OverlayBlock:
    """Texto a mostrar y la zona física de la pantalla a la que corresponde."""

    text: str
    anchor: Region
    colors: TextColors | None = None
    """Colores del texto original, si se pudieron estimar."""


def _block_colors(layout: BlockLayout, background: QColor, text: QColor) -> tuple[QColor, QColor]:
    """Fondo y letra de un bloque: los del original si los hay, o los configurados.

    Con colores copiados, el fondo es opaco: así tapa el texto japonés y el
    bloque se confunde con la caja original del juego.
    """
    colors = layout.colors
    if colors is None:
        return background, text
    fill = QColor(*colors.background)
    fill.setAlphaF(MATCHED_OPACITY)
    return fill, QColor(*colors.foreground)


def screen_mapper_from_qt() -> ScreenMapper:
    """Construye un :class:`ScreenMapper` con los monitores que conoce Qt ahora mismo."""
    screens = [
        ScreenInfo(
            name=screen.name(),
            x=screen.geometry().x(),
            y=screen.geometry().y(),
            width=screen.geometry().width(),
            height=screen.geometry().height(),
            dpr=screen.devicePixelRatio(),
        )
        for screen in QGuiApplication.screens()
    ]
    return ScreenMapper(screens)


@lru_cache(maxsize=64)
def _font(family: str, pixel_size: int) -> QFont:
    font = QFont(family)
    font.setPixelSize(pixel_size)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def make_measure(family: str) -> MeasureText:
    """Devuelve una función de medición de texto ajustado para la familia dada."""

    def measure(text: str, font_px: int, max_width: int) -> tuple[int, int]:
        metrics = QFontMetrics(_font(family, font_px))
        bounds = metrics.boundingRect(QRect(0, 0, max_width, _MAX_TEXT_HEIGHT), _WRAP_FLAGS, text)
        return bounds.width(), bounds.height()

    return measure


class OverlayWindow(QWidget):
    """Muestra bloques de texto sobre el juego sin capturar ratón ni foco."""

    def __init__(self, settings: OverlaySettings) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("overlay-translator")

        self._settings = settings
        self._region: Region | None = None
        self._blocks: tuple[OverlayBlock, ...] = ()
        self._layouts: tuple[BlockLayout, ...] = ()
        self._enabled = True
        self._native_ready = False

        self._topmost_timer = QTimer(self)
        self._topmost_timer.setInterval(TOPMOST_REASSERT_MS)
        self._topmost_timer.timeout.connect(self._reassert_topmost)

    # ------------------------------------------------------------ API pública
    @property
    def settings(self) -> OverlaySettings:
        """Estilo actual."""
        return self._settings

    @property
    def enabled(self) -> bool:
        """Si el usuario quiere ver el overlay (independiente de que haya texto)."""
        return self._enabled

    @property
    def layouts(self) -> tuple[BlockLayout, ...]:
        """Bloques colocados, en coordenadas lógicas de pantalla."""
        return self._layouts

    def set_settings(self, settings: OverlaySettings) -> None:
        """Aplica un nuevo estilo o modo de visualización."""
        self._settings = settings
        self._relayout()

    def set_region(self, region: Region | None) -> None:
        """Región capturada; el modo subtítulo se coloca respecto a ella."""
        self._region = region
        self._relayout()

    def set_enabled(self, enabled: bool) -> None:
        """Muestra u oculta el overlay sin perder los bloques actuales."""
        self._enabled = enabled
        self._refresh_visibility()

    def show_blocks(self, blocks: Sequence[OverlayBlock]) -> None:
        """Sustituye el contenido mostrado."""
        self._blocks = tuple(block for block in blocks if block.text.strip())
        self._relayout()

    def clear(self) -> None:
        """Quita todo el texto."""
        self.show_blocks(())

    # ------------------------------------------------------------- Distribución
    def _relayout(self) -> None:
        self._layouts = self._compute_layouts()
        if self._layouts:
            bounds = self._layouts[0].rect
            for layout in self._layouts[1:]:
                bounds = bounds.united(layout.rect)
            self.setGeometry(bounds.x, bounds.y, bounds.width, bounds.height)
        self._refresh_visibility()
        self.update()

    def _compute_layouts(self) -> tuple[BlockLayout, ...]:
        if not self._blocks or not QGuiApplication.screens():
            return ()
        mapper = screen_mapper_from_qt()
        style = self._settings
        measure = make_measure(style.font_family)

        if style.display_mode is DisplayMode.SUBTITLE:
            anchor_region = self._region or self._blocks[0].anchor
            region_rect = mapper.to_logical(anchor_region)
            screen_rect = mapper.screen_for(anchor_region).logical_rect
            text = "\n".join(block.text for block in self._blocks)
            return (
                layout_subtitle(
                    text,
                    region_rect,
                    screen_rect,
                    measure,
                    font_px=style.font_size_px,
                    padding=style.padding_px,
                    position=style.subtitle_position,
                ),
            )

        inline = tuple(
            layout_inline(
                block.text,
                mapper.to_logical(block.anchor),
                mapper.screen_for(block.anchor).logical_rect,
                measure,
                font_px=style.font_size_px,
                min_font_px=style.min_font_size_px,
                padding=style.padding_px,
                colors=block.colors if style.match_text_colors else None,
            )
            for block in self._blocks
        )
        anchor_region = self._region or self._blocks[0].anchor
        return separate_blocks(inline, mapper.screen_for(anchor_region).logical_rect)

    def _refresh_visibility(self) -> None:
        should_show = self._enabled and bool(self._layouts)
        if should_show and not self.isVisible():
            self.show()
        elif not should_show and self.isVisible():
            self.hide()

    # ------------------------------------------------------------------ Eventos
    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - API de Qt
        """Aplica los ajustes nativos de Win32 la primera vez que existe el HWND."""
        super().showEvent(event)
        # Solo con la plataforma nativa "windows": con "offscreen" (pruebas) winId()
        # no es un HWND real y no debe pasarse a la API de Win32.
        if not self._native_ready and QGuiApplication.platformName() == "windows":
            hwnd = int(self.winId())
            win32.make_click_through(hwnd)
            win32.exclude_from_capture(hwnd)
            self._native_ready = True
        self._reassert_topmost()
        self._topmost_timer.start()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 - API de Qt
        """Detiene el temporizador de *topmost* mientras no se ve."""
        self._topmost_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - API de Qt
        """Pinta cada bloque: fondo redondeado semitransparente y texto ajustado."""
        del event
        style = self._settings
        origin = self.geometry()
        background = QColor(style.background_color)
        background.setAlphaF(style.background_opacity)
        text_color = QColor(style.text_color)
        alignment = (
            Qt.AlignmentFlag.AlignHCenter
            if style.display_mode is DisplayMode.SUBTITLE
            else Qt.AlignmentFlag.AlignLeft
        )

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            for layout in self._layouts:
                local = layout.rect.translated(-origin.x(), -origin.y())
                box = QRectF(local.x, local.y, local.width, local.height)
                painter.setPen(Qt.PenStyle.NoPen)
                fill, ink = _block_colors(layout, background, text_color)
                painter.setBrush(fill)
                painter.drawRoundedRect(box, style.corner_radius_px, style.corner_radius_px)
                painter.setPen(ink)
                painter.setFont(_font(style.font_family, layout.font_px))
                pad = layout.padding
                text_box = _to_qrect(local).adjusted(pad, pad, -pad, -pad)
                painter.drawText(
                    text_box,
                    int(alignment | Qt.AlignmentFlag.AlignVCenter | _WRAP_FLAGS),
                    layout.text,
                )
        finally:
            painter.end()

    def _reassert_topmost(self) -> None:
        if self._native_ready:
            win32.assert_topmost(int(self.winId()))


def _to_qrect(rect: Rect) -> QRect:
    return QRect(rect.x, rect.y, rect.width, rect.height)
