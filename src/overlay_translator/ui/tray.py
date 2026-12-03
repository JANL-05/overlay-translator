"""Icono de la bandeja del sistema con el menú principal.

La aplicación no tiene ventana principal: vive en la bandeja para no ocupar
espacio ni aparecer en Alt+Tab mientras se juega.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from overlay_translator.config.settings import (
    DisplayMode,
    OcrEngineName,
    OcrModelSize,
    SubtitlePosition,
)

if TYPE_CHECKING:
    from overlay_translator.config.settings import AppSettings

_ICON_SIZE: Final = 64

# Opciones del submenú "Modo de visualización": (clave, texto, modo, posición).
DISPLAY_CHOICES: Final[tuple[tuple[str, str, DisplayMode, SubtitlePosition], ...]] = (
    ("subtitle_below", "Subtítulo debajo", DisplayMode.SUBTITLE, SubtitlePosition.BELOW),
    ("subtitle_above", "Subtítulo encima", DisplayMode.SUBTITLE, SubtitlePosition.ABOVE),
    ("inline", "Sobre el texto original", DisplayMode.INLINE, SubtitlePosition.BELOW),
)


# Opciones del submenú "Motor OCR": (clave, texto, motor, tamaño de modelo).
OCR_CHOICES: Final[tuple[tuple[str, str, OcrEngineName, OcrModelSize], ...]] = (
    (
        "rapidocr_small",
        "RapidOCR rápido (PP-OCRv6 small)",
        OcrEngineName.RAPIDOCR,
        OcrModelSize.SMALL,
    ),
    (
        "rapidocr_medium",
        "RapidOCR preciso (PP-OCRv6 medium, se descarga)",
        OcrEngineName.RAPIDOCR,
        OcrModelSize.MEDIUM,
    ),
    ("windows", "Windows OCR (ligero, sin vertical)", OcrEngineName.WINDOWS, OcrModelSize.SMALL),
)


def ocr_choice_key(engine: OcrEngineName, model: OcrModelSize) -> str:
    """Clave del submenú de OCR que corresponde a la configuración actual."""
    if engine is OcrEngineName.WINDOWS:
        return "windows"
    return "rapidocr_medium" if model is OcrModelSize.MEDIUM else "rapidocr_small"


def display_choice_key(mode: DisplayMode, position: SubtitlePosition) -> str:
    """Clave del submenú que corresponde a la configuración actual."""
    if mode is DisplayMode.INLINE:
        return "inline"
    return "subtitle_above" if position is SubtitlePosition.ABOVE else "subtitle_below"


def build_app_icon() -> QIcon:
    """Dibuja el icono en tiempo de ejecución: no hay que versionar binarios."""
    pixmap = QPixmap(_ICON_SIZE, _ICON_SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 120, 215))
        painter.drawRoundedRect(QRectF(2, 2, _ICON_SIZE - 4, _ICON_SIZE - 4), 14, 14)
        font = QFont()
        font.setPixelSize(40)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(pixmap.rect(), int(Qt.AlignmentFlag.AlignCenter), "訳")
    finally:
        painter.end()
    return QIcon(pixmap)


class TrayMenu(QObject):
    """Bandeja del sistema y su menú. Solo emite señales; no contiene lógica."""

    select_region_requested = Signal()
    toggle_overlay_requested = Signal()
    display_choice_selected = Signal(str)
    configure_hotkeys_requested = Signal()
    diagnostics_toggled = Signal(bool)
    ocr_choice_selected = Signal(str)
    furigana_toggled = Signal(bool)
    match_colors_toggled = Signal(bool)
    quit_requested = Signal()

    def __init__(self, settings: AppSettings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.menu = QMenu()
        self.tray = QSystemTrayIcon(build_app_icon(), self)
        self.tray.setToolTip("overlay-translator")

        self.select_action = QAction(self.menu)
        self.select_action.triggered.connect(self.select_region_requested)
        self.toggle_action = QAction("Mostrar overlay", self.menu)
        self.toggle_action.setCheckable(True)
        self.toggle_action.setChecked(True)
        self.toggle_action.triggered.connect(self.toggle_overlay_requested)

        display_menu = self._build_display_menu()
        self._build_ocr_menu()

        self.hotkeys_action = QAction("Configurar atajos…", self.menu)
        self.hotkeys_action.triggered.connect(self.configure_hotkeys_requested)
        self.diagnostics_action = QAction("Mostrar diagnóstico de captura", self.menu)
        self.diagnostics_action.setCheckable(True)
        self.diagnostics_action.toggled.connect(self.diagnostics_toggled)
        self.quit_action = QAction(self.menu)
        self.quit_action.triggered.connect(self.quit_requested)

        self.menu.insertAction(display_menu.menuAction(), self.select_action)
        self.menu.insertAction(display_menu.menuAction(), self.toggle_action)
        self.menu.addSeparator()
        self.menu.addAction(self.hotkeys_action)
        self.menu.addAction(self.diagnostics_action)
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_activated)
        self.apply_settings(settings)

    def _build_display_menu(self) -> QMenu:
        display_menu = self.menu.addMenu("Modo de visualización")
        self._display_group = QActionGroup(self.menu)
        self._display_actions: dict[str, QAction] = {}
        for key, label, _mode, _position in DISPLAY_CHOICES:
            action = QAction(label, self.menu)
            action.setCheckable(True)
            action.setData(key)
            self._display_group.addAction(action)
            display_menu.addAction(action)
            self._display_actions[key] = action
        self._display_group.triggered.connect(
            lambda action: self.display_choice_selected.emit(str(action.data()))
        )
        display_menu.addSeparator()
        self.match_colors_action = QAction("Copiar colores del texto original", self.menu)
        self.match_colors_action.setCheckable(True)
        self.match_colors_action.setToolTip("Solo en el modo sobre el texto original")
        self.match_colors_action.toggled.connect(self.match_colors_toggled)
        display_menu.addAction(self.match_colors_action)
        return display_menu

    def _build_ocr_menu(self) -> None:
        ocr_menu = self.menu.addMenu("Motor OCR")
        self._ocr_group = QActionGroup(self.menu)
        self._ocr_actions: dict[str, QAction] = {}
        for key, label, _engine, _model in OCR_CHOICES:
            action = QAction(label, self.menu)
            action.setCheckable(True)
            action.setData(key)
            self._ocr_group.addAction(action)
            ocr_menu.addAction(action)
            self._ocr_actions[key] = action
        self._ocr_group.triggered.connect(
            lambda action: self.ocr_choice_selected.emit(str(action.data()))
        )
        ocr_menu.addSeparator()
        self.furigana_action = QAction("Filtrar furigana", self.menu)
        self.furigana_action.setCheckable(True)
        self.furigana_action.toggled.connect(self.furigana_toggled)
        ocr_menu.addAction(self.furigana_action)

    def apply_settings(self, settings: AppSettings) -> None:
        """Refleja la configuración en los textos y casillas del menú."""
        hotkeys = settings.hotkeys
        self.select_action.setText(f"Seleccionar región\t{hotkeys.select_region}")
        self.toggle_action.setText(f"Mostrar overlay\t{hotkeys.toggle_overlay}")
        self.quit_action.setText(f"Salir\t{hotkeys.quit}")
        key = display_choice_key(settings.overlay.display_mode, settings.overlay.subtitle_position)
        self._display_actions[key].setChecked(True)
        self.diagnostics_action.blockSignals(True)
        self.diagnostics_action.setChecked(settings.overlay.show_diagnostics)
        self.diagnostics_action.blockSignals(False)
        _set_checked_silently(self.match_colors_action, settings.overlay.match_text_colors)

    def set_overlay_visible(self, visible: bool) -> None:
        """Sincroniza la casilla con el estado real del overlay."""
        self.toggle_action.setChecked(visible)

    def show(self) -> None:
        """Muestra el icono si el sistema tiene bandeja."""
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def hide(self) -> None:
        """Retira el icono de la bandeja."""
        self.tray.hide()

    def notify(self, title: str, message: str) -> None:
        """Notificación breve del sistema (p. ej. un atajo que no se pudo registrar)."""
        if self.tray.isVisible():
            self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Warning, 6000)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.select_region_requested.emit()


def _set_checked_silently(action: QAction, checked: bool) -> None:
    """Marca la casilla sin emitir ``toggled`` (evita bucles con el controlador)."""
    action.blockSignals(True)
    action.setChecked(checked)
    action.blockSignals(False)
