"""Pestaña «Visualización»: modo, letra, colores y fondo, con vista previa."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFontComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.config.settings import OverlaySettings
from overlay_translator.ui.settings.widgets import ColorButton, OverlayPreview
from overlay_translator.ui.tray import DISPLAY_CHOICES, display_choice_key


def _spin(minimum: int, maximum: int, value: int, suffix: str = " px") -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(minimum, maximum)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


class AppearancePage(QWidget):
    """Estilo del texto superpuesto. Cada cambio se ve al momento en la vista previa."""

    def __init__(self, current: OverlaySettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current = current

        self.mode_combo = QComboBox(self)
        for key, label, _mode, _position in DISPLAY_CHOICES:
            self.mode_combo.addItem(label, key)
        self.mode_combo.setCurrentIndex(
            self.mode_combo.findData(
                display_choice_key(current.display_mode, current.subtitle_position)
            )
        )
        # Si la fuente guardada no está instalada, el combo muestra otra; se conserva
        # el nombre guardado mientras el usuario no elija una distinta.
        self._font_family = current.font_family
        self.font_combo = QFontComboBox(self)
        self.font_combo.setCurrentFont(QFont(current.font_family))
        self.size_spin = _spin(8, 96, current.font_size_px)
        self.min_size_spin = _spin(6, 48, current.min_font_size_px)
        self.min_size_spin.setToolTip(
            "En el modo sobre el texto, la letra se reduce hasta este tamaño para caber"
        )
        self.text_color = ColorButton(current.text_color, self)
        self.background_color = ColorButton(current.background_color, self)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(round(current.background_opacity * 100))
        self.opacity_label = QLabel(self)
        self.padding_spin = _spin(0, 64, current.padding_px)
        self.radius_spin = _spin(0, 64, current.corner_radius_px)
        self.match_colors_check = QCheckBox("Copiar colores del texto original", self)
        self.match_colors_check.setToolTip("Solo en el modo sobre el texto original")
        self.match_colors_check.setChecked(current.match_text_colors)
        self.diagnostics_check = QCheckBox("Mostrar diagnóstico en el overlay", self)
        self.diagnostics_check.setChecked(current.show_diagnostics)
        self.preview = OverlayPreview(current, self)

        opacity_row = QHBoxLayout()
        opacity_row.addWidget(self.opacity_slider, 1)
        opacity_row.addWidget(self.opacity_label)
        form = QFormLayout()
        form.addRow("Modo", self.mode_combo)
        form.addRow("Fuente", self.font_combo)
        form.addRow("Tamaño de letra", self.size_spin)
        form.addRow("Tamaño mínimo", self.min_size_spin)
        form.addRow("Color de letra", self.text_color)
        form.addRow("Color de fondo", self.background_color)
        form.addRow("Opacidad del fondo", opacity_row)
        form.addRow("Margen interior", self.padding_spin)
        form.addRow("Radio de las esquinas", self.radius_spin)
        form.addRow(self.match_colors_check)
        form.addRow(self.diagnostics_check)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("Vista previa", self))
        layout.addWidget(self.preview)
        layout.addStretch(1)

        self._connect_preview()
        self._refresh()

    def _connect_preview(self) -> None:
        for spin in (self.size_spin, self.min_size_spin, self.padding_spin, self.radius_spin):
            spin.valueChanged.connect(self._refresh)
        self.mode_combo.currentIndexChanged.connect(self._refresh)
        self.font_combo.currentFontChanged.connect(self._on_font_changed)
        self.text_color.color_changed.connect(self._refresh)
        self.background_color.color_changed.connect(self._refresh)
        self.opacity_slider.valueChanged.connect(self._refresh)

    def values(self) -> OverlaySettings:
        """Estilo con los valores de los controles (los no editables se conservan)."""
        key = str(self.mode_combo.currentData())
        mode, position = next(
            (mode, position) for k, _label, mode, position in DISPLAY_CHOICES if k == key
        )
        return self._current.model_copy(
            update={
                "display_mode": mode,
                "subtitle_position": position,
                "font_family": self._font_family,
                "font_size_px": self.size_spin.value(),
                "min_font_size_px": self.min_size_spin.value(),
                "text_color": self.text_color.color,
                "background_color": self.background_color.color,
                "background_opacity": self.opacity_slider.value() / 100,
                "padding_px": self.padding_spin.value(),
                "corner_radius_px": self.radius_spin.value(),
                "match_text_colors": self.match_colors_check.isChecked(),
                "show_diagnostics": self.diagnostics_check.isChecked(),
            }
        )

    def reset(self) -> None:
        """Vuelve a los valores por defecto (sin guardar todavía)."""
        defaults = OverlaySettings()
        self.mode_combo.setCurrentIndex(
            self.mode_combo.findData(
                display_choice_key(defaults.display_mode, defaults.subtitle_position)
            )
        )
        self.font_combo.setCurrentFont(QFont(defaults.font_family))
        self._font_family = defaults.font_family
        self.size_spin.setValue(defaults.font_size_px)
        self.min_size_spin.setValue(defaults.min_font_size_px)
        self.text_color.set_color(defaults.text_color)
        self.background_color.set_color(defaults.background_color)
        self.opacity_slider.setValue(round(defaults.background_opacity * 100))
        self.padding_spin.setValue(defaults.padding_px)
        self.radius_spin.setValue(defaults.corner_radius_px)
        self.match_colors_check.setChecked(defaults.match_text_colors)
        self.diagnostics_check.setChecked(defaults.show_diagnostics)

    def _on_font_changed(self, font: QFont) -> None:
        self._font_family = font.family()
        self._refresh()

    def _refresh(self) -> None:
        self.opacity_label.setText(f"{self.opacity_slider.value()} %")
        self.preview.set_settings(self.values())
