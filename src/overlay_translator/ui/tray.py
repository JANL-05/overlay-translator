"""Icono de la bandeja del sistema con el menú principal.

La aplicación no tiene ventana principal: vive en la bandeja para no ocupar
espacio ni aparecer en Alt+Tab mientras se juega.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from overlay_translator.config.languages import uses_furigana
from overlay_translator.config.settings import (
    DisplayMode,
    OcrEngineName,
    OcrModelSize,
    SubtitlePosition,
    TranslatorName,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from overlay_translator.config.settings import AppSettings

_ICON_SIZE: Final = 64
ICON_SIZES: Final = (16, 20, 24, 32, 40, 48, 64, 128, 256)
"""Tamaños del icono: los de la bandeja con escala del 100 al 250 % y los del Explorador."""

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
        "RapidOCR preciso (PP-OCRv6 medium, lento en CPU)",
        OcrEngineName.RAPIDOCR,
        OcrModelSize.MEDIUM,
    ),
    ("windows", "Windows OCR (ligero, sin vertical)", OcrEngineName.WINDOWS, OcrModelSize.SMALL),
)


# Opciones del submenú "Traducción": (motor, texto).
TRANSLATION_CHOICES: Final[tuple[tuple[TranslatorName, str], ...]] = (
    (TranslatorName.OFF, "Desactivada (solo texto original)"),
    (TranslatorName.DEEPL, "DeepL (nube, recomendado)"),
    (TranslatorName.GOOGLE, "Google Translate (nube)"),
    (TranslatorName.LLM, "LLM: OpenAI, Ollama, LM Studio…"),
    (TranslatorName.NLLB, "NLLB local (sin conexión, se descarga 630 MB)"),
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


def render_app_icon(size: int) -> QPixmap:
    """Dibuja el icono (訳 sobre un cuadrado azul) a ``size`` píxeles.

    Se dibuja a cada tamaño en vez de escalar uno solo: a 16 px un escalado deja el
    kanji ilegible y a 256 px (instalador, Explorador) queda borroso.
    """
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    scale = size / _ICON_SIZE
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 120, 215))
        margin = 2 * scale
        painter.drawRoundedRect(
            QRectF(margin, margin, size - 2 * margin, size - 2 * margin), 14 * scale, 14 * scale
        )
        font = QFont()
        font.setPixelSize(max(round(40 * scale), 1))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(pixmap.rect(), int(Qt.AlignmentFlag.AlignCenter), "訳")
    finally:
        painter.end()
    return pixmap


def build_app_icon() -> QIcon:
    """Icono de la bandeja y las ventanas, dibujado en tiempo de ejecución (sin binarios)."""
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(render_app_icon(size))
    return icon


class TrayMenu(QObject):
    """Bandeja del sistema y su menú. Solo emite señales; no contiene lógica."""

    show_window_requested = Signal()
    select_region_requested = Signal()
    toggle_overlay_requested = Signal()
    display_choice_selected = Signal(str)
    settings_requested = Signal(str)
    history_requested = Signal()
    glossary_requested = Signal()
    diagnostics_toggled = Signal(bool)
    ocr_choice_selected = Signal(str)
    furigana_toggled = Signal(bool)
    match_colors_toggled = Signal(bool)
    translator_selected = Signal(str)
    update_requested = Signal()
    quit_requested = Signal()

    def __init__(self, settings: AppSettings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.menu = QMenu()
        self.tray = QSystemTrayIcon(build_app_icon(), self)
        self.tray.setToolTip("overlay-translator")

        self.open_action = QAction("Abrir Overlay Translator", self.menu)
        open_font = QFont(self.open_action.font())
        open_font.setBold(True)
        self.open_action.setFont(open_font)
        self.open_action.triggered.connect(self.show_window_requested)
        self.select_action = QAction(self.menu)
        self.select_action.triggered.connect(self.select_region_requested)
        self.toggle_action = QAction("Mostrar overlay", self.menu)
        self.toggle_action.setCheckable(True)
        self.toggle_action.setChecked(True)
        self.toggle_action.triggered.connect(self.toggle_overlay_requested)

        display_menu = self._build_display_menu()
        self._build_ocr_menu()
        self._build_translation_menu()

        self.history_action = QAction(self.menu)
        self.history_action.triggered.connect(self.history_requested)
        self.glossary_action = QAction("Glosarios…", self.menu)
        self.glossary_action.triggered.connect(self.glossary_requested)
        self.settings_action = QAction("Ajustes…", self.menu)
        self.settings_action.triggered.connect(lambda: self.settings_requested.emit("appearance"))
        self.diagnostics_action = QAction("Mostrar diagnóstico de captura", self.menu)
        self.diagnostics_action.setCheckable(True)
        self.diagnostics_action.toggled.connect(self.diagnostics_toggled)
        self.update_action = QAction(self.menu)
        self.update_action.setVisible(False)
        self.update_action.triggered.connect(self.update_requested)
        self.quit_action = QAction(self.menu)
        self.quit_action.triggered.connect(self.quit_requested)
        self._on_message_clicked: Callable[[], None] | None = None

        self.menu.insertAction(display_menu.menuAction(), self.open_action)
        self.menu.insertSeparator(display_menu.menuAction())
        self.menu.insertAction(display_menu.menuAction(), self.select_action)
        self.menu.insertAction(display_menu.menuAction(), self.toggle_action)
        self.menu.addSeparator()
        self.menu.addAction(self.history_action)
        self.menu.addAction(self.glossary_action)
        self.menu.addAction(self.settings_action)
        self.menu.addAction(self.diagnostics_action)
        self.menu.addSeparator()
        self.menu.addAction(self.update_action)
        self.menu.addAction(self.quit_action)

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.messageClicked.connect(self._message_clicked)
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

    def _build_translation_menu(self) -> None:
        menu = self.menu.addMenu("Traducción")
        self._translation_group = QActionGroup(self.menu)
        self._translation_actions: dict[TranslatorName, QAction] = {}
        for engine, label in TRANSLATION_CHOICES:
            action = QAction(label, self.menu)
            action.setCheckable(True)
            action.setData(engine.value)
            self._translation_group.addAction(action)
            menu.addAction(action)
            self._translation_actions[engine] = action
        self._translation_group.triggered.connect(
            lambda action: self.translator_selected.emit(str(action.data()))
        )
        menu.addSeparator()
        self.translation_settings_action = QAction("Configurar traducción…", self.menu)
        self.translation_settings_action.triggered.connect(
            lambda: self.settings_requested.emit("translation")
        )
        menu.addAction(self.translation_settings_action)

    def apply_settings(self, settings: AppSettings) -> None:
        """Refleja la configuración en los textos y casillas del menú."""
        hotkeys = settings.hotkeys
        self.select_action.setText(f"Seleccionar región\t{hotkeys.select_region}")
        self.toggle_action.setText(f"Mostrar overlay\t{hotkeys.toggle_overlay}")
        self.history_action.setText(f"Historial\t{hotkeys.show_history}")
        self.quit_action.setText(f"Salir\t{hotkeys.quit}")
        key = display_choice_key(settings.overlay.display_mode, settings.overlay.subtitle_position)
        self._display_actions[key].setChecked(True)
        self.diagnostics_action.blockSignals(True)
        self.diagnostics_action.setChecked(settings.overlay.show_diagnostics)
        self.diagnostics_action.blockSignals(False)
        _set_checked_silently(self.match_colors_action, settings.overlay.match_text_colors)
        self._ocr_actions[ocr_choice_key(settings.ocr.engine, settings.ocr.model)].setChecked(True)
        _set_checked_silently(self.furigana_action, settings.ocr.filter_furigana)
        self.furigana_action.setEnabled(uses_furigana(settings.translation.source_language))
        self._translation_actions[settings.translation.engine].setChecked(True)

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

    def notify(
        self,
        title: str,
        message: str,
        *,
        on_click: Callable[[], None] | None = None,
        icon: QSystemTrayIcon.MessageIcon = QSystemTrayIcon.MessageIcon.Warning,
    ) -> None:
        """Notificación breve del sistema; ``on_click`` se ejecuta si el usuario la pulsa."""
        if self.tray.isVisible():
            self._on_message_clicked = on_click
            self.tray.showMessage(title, message, icon, 6000)

    def show_update(self, version: str) -> None:
        """Muestra en el menú la entrada para descargar ``version``."""
        self.update_action.setText(f"Descargar la versión {version}…")
        self.update_action.setVisible(True)

    def _message_clicked(self) -> None:
        callback, self._on_message_clicked = self._on_message_clicked, None
        if callback is not None:
            callback()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in {
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        }:
            self.show_window_requested.emit()


def _set_checked_silently(action: QAction, checked: bool) -> None:
    """Marca la casilla sin emitir ``toggled`` (evita bucles con el controlador)."""
    action.blockSignals(True)
    action.setChecked(checked)
    action.blockSignals(False)
