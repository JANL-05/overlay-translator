"""Pestaña «OCR»: motor, filtro de furigana y preprocesamiento."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.config.settings import BinarizeMode, OcrDevice
from overlay_translator.ui.tray import OCR_CHOICES, ocr_choice_key

if TYPE_CHECKING:
    from overlay_translator.config.settings import OcrSettings

BINARIZE_LABELS: Final[dict[BinarizeMode, str]] = {
    BinarizeMode.NONE: "Ninguna (recomendado)",
    BinarizeMode.OTSU: "Otsu (fondo uniforme)",
    BinarizeMode.ADAPTIVE: "Adaptativa (fondo con degradados)",
}
DEVICE_LABELS: Final[dict[OcrDevice, str]] = {
    OcrDevice.CPU: "CPU (recomendado)",
    OcrDevice.DIRECTML: "GPU con DirectML (requiere onnxruntime-directml)",
}


class OcrPage(QWidget):
    """Motor OCR y ajustes del reconocimiento."""

    def __init__(self, current: OcrSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current = current

        self.engine_combo = QComboBox(self)
        for key, label, _engine, _model in OCR_CHOICES:
            self.engine_combo.addItem(label, key)
        self.engine_combo.setCurrentIndex(
            self.engine_combo.findData(ocr_choice_key(current.engine, current.model))
        )
        self.device_combo = QComboBox(self)
        for device, label in DEVICE_LABELS.items():
            self.device_combo.addItem(label, device.value)
        self.device_combo.setCurrentIndex(self.device_combo.findData(current.device.value))
        self.furigana_check = QCheckBox("Filtrar furigana", self)
        self.furigana_check.setChecked(current.filter_furigana)
        self.score_spin = QDoubleSpinBox(self)
        self.score_spin.setRange(0.0, 1.0)
        self.score_spin.setSingleStep(0.05)
        self.score_spin.setValue(current.min_score)
        self.score_spin.setToolTip("Las líneas con menos confianza se descartan")
        engine_box = QGroupBox("Reconocimiento", self)
        engine_form = QFormLayout(engine_box)
        engine_form.addRow("Motor", self.engine_combo)
        engine_form.addRow("Dispositivo", self.device_combo)
        engine_form.addRow("Confianza mínima", self.score_spin)
        engine_form.addRow(self.furigana_check)

        self.upscale_spin = QDoubleSpinBox(self)
        self.upscale_spin.setRange(1.0, 4.0)
        self.upscale_spin.setSingleStep(0.5)
        self.upscale_spin.setValue(current.upscale)
        self.upscale_spin.setSuffix(" x")
        self.grayscale_check = QCheckBox("Escala de grises", self)
        self.grayscale_check.setChecked(current.grayscale)
        self.binarize_combo = QComboBox(self)
        for mode, label in BINARIZE_LABELS.items():
            self.binarize_combo.addItem(label, mode.value)
        self.binarize_combo.setCurrentIndex(self.binarize_combo.findData(current.binarize.value))
        pre_box = QGroupBox("Preprocesamiento", self)
        pre_form = QFormLayout(pre_box)
        pre_form.addRow("Escalado", self.upscale_spin)
        pre_form.addRow("Binarización", self.binarize_combo)
        pre_form.addRow(self.grayscale_check)
        hint = QLabel(
            "Déjalo desactivado salvo con letra diminuta o fondos muy ruidosos: "
            "el modelo lee mejor la imagen original.",
            pre_box,
        )
        hint.setWordWrap(True)
        pre_form.addRow(hint)

        layout = QVBoxLayout(self)
        layout.addWidget(engine_box)
        layout.addWidget(pre_box)
        layout.addStretch(1)

    def values(self, base: OcrSettings | None = None) -> OcrSettings:
        """Ajustes de OCR con los valores de los controles, sobre ``base`` si se indica."""
        key = str(self.engine_combo.currentData())
        engine, model = next((e, m) for k, _label, e, m in OCR_CHOICES if k == key)
        return (base or self._current).model_copy(
            update={
                "engine": engine,
                "model": model,
                "device": OcrDevice(str(self.device_combo.currentData())),
                "min_score": self.score_spin.value(),
                "filter_furigana": self.furigana_check.isChecked(),
                "upscale": self.upscale_spin.value(),
                "grayscale": self.grayscale_check.isChecked(),
                "binarize": BinarizeMode(str(self.binarize_combo.currentData())),
            }
        )
