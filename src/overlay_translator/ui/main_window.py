"""Ventana principal: las mismas acciones que el menú de la bandeja, a la vista.

Emite las mismas señales que :class:`~overlay_translator.ui.tray.TrayMenu`, así el
controlador conecta las dos superficies igual y ambas se mantienen sincronizadas
con :meth:`apply_settings`.

Cerrarla no termina la aplicación: se oculta y sigue en la bandeja, porque el
overlay y los atajos tienen que seguir funcionando mientras se juega. Solo si el
sistema no tiene bandeja, cerrarla equivale a salir (si no, no habría forma de
volver a abrirla).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from overlay_translator import __version__
from overlay_translator.config.languages import LANGUAGES, SOURCE_LANGUAGES, uses_furigana
from overlay_translator.ui.tray import (
    DISPLAY_CHOICES,
    OCR_CHOICES,
    TRANSLATION_CHOICES,
    build_app_icon,
    display_choice_key,
    ocr_choice_key,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from overlay_translator.config.settings import AppSettings
    from overlay_translator.core.models import Region

WINDOW_TITLE: Final = "Overlay Translator"
NO_GLOSSARY_LABEL: Final = "Sin glosario"
MINIMUM_WIDTH: Final = 460


def _set_checked_silently(box: QCheckBox, checked: bool) -> None:
    box.blockSignals(True)
    box.setChecked(checked)
    box.blockSignals(False)


def _select_data_silently(combo: QComboBox, data: str) -> None:
    combo.blockSignals(True)
    combo.setCurrentIndex(max(combo.findData(data), 0))
    combo.blockSignals(False)


def describe_region(region: Region | None) -> str:
    """Texto de estado para la región de captura."""
    if region is None:
        return "Todavía no hay región: elige la zona del juego que quieres traducir."
    return (
        f"Traduciendo una región de {region.width} x {region.height} px "
        f"en la posición ({region.left}, {region.top})."
    )


class MainWindow(QWidget):
    """Panel de control de la aplicación."""

    select_region_requested = Signal()
    toggle_overlay_requested = Signal()
    display_choice_selected = Signal(str)
    settings_requested = Signal(str)
    history_requested = Signal()
    glossary_requested = Signal()
    glossary_selected = Signal(str)
    source_language_selected = Signal(str)
    """Código del idioma del juego elegido (``ja``, ``en``)."""
    """Glosario activo elegido (``""`` = ninguno)."""
    diagnostics_toggled = Signal(bool)
    ocr_choice_selected = Signal(str)
    furigana_toggled = Signal(bool)
    match_colors_toggled = Signal(bool)
    translator_selected = Signal(str)
    update_requested = Signal()
    quit_requested = Signal()
    hidden_to_tray = Signal()
    """La ventana se cerró con la X y la aplicación sigue en la bandeja."""

    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowIcon(build_app_icon())
        self.setMinimumWidth(MINIMUM_WIDTH)
        self._quitting = False

        version = f"<span style='color: gray'>{__version__}</span>"
        self.title_label = title = QLabel(f"{WINDOW_TITLE} {version}", self)
        title_font = QFont(title.font())
        title_font.setPointSizeF(title_font.pointSizeF() * 1.4)
        title_font.setBold(True)
        title.setFont(title_font)
        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)

        self.select_button = QPushButton(self)
        self.select_button.setDefault(True)
        self.select_button.clicked.connect(self.select_region_requested)
        self.overlay_check = QCheckBox(self)
        self.overlay_check.setChecked(True)
        self.overlay_check.clicked.connect(lambda _checked: self.toggle_overlay_requested.emit())
        region_row = QHBoxLayout()
        region_row.addWidget(self.select_button)
        region_row.addWidget(self.overlay_check)
        region_row.addStretch(1)

        self.update_button = QPushButton(self)
        self.update_button.setVisible(False)
        self.update_button.clicked.connect(self.update_requested)

        self.history_button = QPushButton(self)
        self.history_button.clicked.connect(self.history_requested)
        self.settings_button = QPushButton("Ajustes…", self)
        self.settings_button.clicked.connect(lambda: self.settings_requested.emit("appearance"))
        self.quit_button = QPushButton(self)
        self.quit_button.clicked.connect(self.quit_requested)
        bottom_row = QHBoxLayout()
        bottom_row.addWidget(self.history_button)
        bottom_row.addWidget(self.settings_button)
        bottom_row.addStretch(1)
        bottom_row.addWidget(self.quit_button)

        hint = QLabel(
            "Al cerrar esta ventana, la aplicación sigue funcionando en la bandeja del "
            "sistema (icono 訳). Esta ventana no aparece en las capturas: el OCR lee "
            "el juego que hay detrás.",
            self,
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray")

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status_label)
        layout.addLayout(region_row)
        layout.addWidget(self._build_options_box())
        layout.addWidget(self.update_button)
        layout.addLayout(bottom_row)
        layout.addWidget(hint)

        self.set_region(None)
        self.apply_settings(settings)

    def _build_options_box(self) -> QGroupBox:
        self.source_combo = QComboBox(self)
        self.source_combo.setToolTip("Idioma del texto del juego: decide cómo se lee y se traduce")
        for code in SOURCE_LANGUAGES:
            self.source_combo.addItem(LANGUAGES[code].label, code)
        self.source_combo.activated.connect(
            lambda index: self.source_language_selected.emit(str(self.source_combo.itemData(index)))
        )
        self.display_combo = QComboBox(self)
        for key, label, _mode, _position in DISPLAY_CHOICES:
            self.display_combo.addItem(label, key)
        self.display_combo.activated.connect(
            lambda index: self.display_choice_selected.emit(str(self.display_combo.itemData(index)))
        )
        self.ocr_combo = QComboBox(self)
        for key, label, _engine, _model in OCR_CHOICES:
            self.ocr_combo.addItem(label, key)
        self.ocr_combo.activated.connect(
            lambda index: self.ocr_choice_selected.emit(str(self.ocr_combo.itemData(index)))
        )
        self.translation_combo = QComboBox(self)
        for engine, label in TRANSLATION_CHOICES:
            self.translation_combo.addItem(label, engine.value)
        self.translation_combo.activated.connect(
            lambda index: self.translator_selected.emit(str(self.translation_combo.itemData(index)))
        )
        self.translation_settings_button = QPushButton("Configurar…", self)
        self.translation_settings_button.setToolTip("Claves de API, idioma y servidor LLM")
        self.translation_settings_button.clicked.connect(
            lambda: self.settings_requested.emit("translation")
        )
        translation_row = QHBoxLayout()
        translation_row.addWidget(self.translation_combo, 1)
        translation_row.addWidget(self.translation_settings_button)

        self.glossary_combo = QComboBox(self)
        self.glossary_combo.setToolTip("Términos que se traducen siempre igual (uno por juego)")
        self.glossary_combo.addItem(NO_GLOSSARY_LABEL, "")
        self.glossary_combo.activated.connect(
            lambda index: self.glossary_selected.emit(str(self.glossary_combo.itemData(index)))
        )
        self.glossary_button = QPushButton("Editar…", self)
        self.glossary_button.setToolTip("Crear glosarios, añadir términos e importar CSV")
        self.glossary_button.clicked.connect(self.glossary_requested)
        glossary_row = QHBoxLayout()
        glossary_row.addWidget(self.glossary_combo, 1)
        glossary_row.addWidget(self.glossary_button)

        self.match_colors_check = QCheckBox("Copiar colores del texto original", self)
        self.match_colors_check.setToolTip("Solo en el modo sobre el texto original")
        self.match_colors_check.toggled.connect(self.match_colors_toggled)
        self.furigana_check = QCheckBox("Filtrar furigana", self)
        self.furigana_check.toggled.connect(self.furigana_toggled)
        self.diagnostics_check = QCheckBox("Mostrar diagnóstico de captura", self)
        self.diagnostics_check.toggled.connect(self.diagnostics_toggled)

        box = QGroupBox("Traducción en pantalla", self)
        form = QFormLayout(box)
        form.addRow("Idioma del juego", self.source_combo)
        form.addRow("Modo de visualización", self.display_combo)
        form.addRow("Motor OCR", self.ocr_combo)
        form.addRow("Traducción", translation_row)
        form.addRow("Glosario", glossary_row)
        form.addRow(self.match_colors_check)
        form.addRow(self.furigana_check)
        form.addRow(self.diagnostics_check)
        return box

    # ------------------------------------------------------------------ Estado
    def apply_settings(self, settings: AppSettings) -> None:
        """Refleja la configuración en los controles sin volver a emitir señales."""
        hotkeys = settings.hotkeys
        self.select_button.setText(f"Seleccionar región ({hotkeys.select_region})")
        self.overlay_check.setText(f"Mostrar overlay ({hotkeys.toggle_overlay})")
        self.history_button.setText(f"Historial ({hotkeys.show_history})")
        self.quit_button.setText(f"Salir ({hotkeys.quit})")
        overlay = settings.overlay
        _select_data_silently(
            self.display_combo, display_choice_key(overlay.display_mode, overlay.subtitle_position)
        )
        _select_data_silently(
            self.ocr_combo, ocr_choice_key(settings.ocr.engine, settings.ocr.model)
        )
        _select_data_silently(self.translation_combo, settings.translation.engine.value)
        source = settings.translation.source_language
        _select_data_silently(self.source_combo, source)
        # El furigana solo existe en japonés: en otro idioma el filtro no hace nada.
        self.furigana_check.setEnabled(uses_furigana(source))
        _set_checked_silently(self.match_colors_check, overlay.match_text_colors)
        _set_checked_silently(self.furigana_check, settings.ocr.filter_furigana)
        _set_checked_silently(self.diagnostics_check, overlay.show_diagnostics)

    def set_glossaries(self, names: Sequence[str], active: str) -> None:
        """Rellena el selector de glosario sin emitir señales."""
        self.glossary_combo.blockSignals(True)
        self.glossary_combo.clear()
        self.glossary_combo.addItem(NO_GLOSSARY_LABEL, "")
        for name in names:
            self.glossary_combo.addItem(name, name)
        self.glossary_combo.blockSignals(False)
        _select_data_silently(self.glossary_combo, active)

    def set_overlay_visible(self, visible: bool) -> None:
        """Sincroniza la casilla con el estado real del overlay."""
        _set_checked_silently(self.overlay_check, visible)

    def set_region(self, region: Region | None) -> None:
        """Muestra la región que se está traduciendo."""
        self.status_label.setText(describe_region(region))

    def show_update(self, version: str) -> None:
        """Muestra el botón para descargar ``version``."""
        self.update_button.setText(f"Nueva versión {version} disponible: abrir la descarga…")
        self.update_button.setVisible(True)

    # ------------------------------------------------------------- Ciclo de vida
    def present(self) -> None:
        """Muestra la ventana al frente, también si estaba minimizada u oculta."""
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def close_for_quit(self) -> None:
        """Cierra de verdad (al salir de la aplicación), sin ocultarse en la bandeja."""
        self._quitting = True
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - API de Qt
        """La X oculta la ventana en la bandeja; sin bandeja, sale de la aplicación."""
        if self._quitting:
            event.accept()
            return
        if QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            self.hidden_to_tray.emit()
            return
        event.accept()
        self.quit_requested.emit()
