"""Pestaña «Rendimiento»: captura, hilos de CPU, caché y aviso de versiones."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.config.settings import UpdateSettings

if TYPE_CHECKING:
    from overlay_translator.config.settings import (
        CaptureSettings,
        OcrSettings,
        TranslationSettings,
    )
    from overlay_translator.core.capture import CaptureBackendName

BACKEND_CHOICES: Final[tuple[tuple[CaptureBackendName, str], ...]] = (
    ("auto", "Automático (recomendado)"),
    ("dxgi", "DXGI Desktop Duplication (solo monitor principal)"),
    ("winrt", "Windows Graphics Capture"),
    ("mss", "GDI / mss (compatible, más lento)"),
)


def _double(
    minimum: float, maximum: float, value: float, step: float, suffix: str
) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


def _int(minimum: int, maximum: int, value: int, suffix: str = "") -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(minimum, maximum)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


class PerformancePage(QWidget):
    """Ajustes que reparten la CPU entre el juego y el traductor."""

    clear_cache_requested = Signal()

    def __init__(
        self,
        capture: CaptureSettings,
        ocr: OcrSettings,
        translation: TranslationSettings,
        *,
        disk_cache_entries: int | None,
        updates: UpdateSettings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._updates = updates or UpdateSettings()
        self._capture = capture
        self._ocr = ocr
        self._translation = translation

        capture_box = self._build_capture_box(capture)

        self.ocr_threads_spin = _int(1, 16, ocr.threads)
        self.nllb_threads_spin = _int(1, 16, translation.nllb_threads)
        cpu_box = QGroupBox("Hilos de CPU", self)
        cpu_form = QFormLayout(cpu_box)
        cpu_form.addRow("OCR", self.ocr_threads_spin)
        cpu_form.addRow("NLLB local", self.nllb_threads_spin)
        cpu_hint = QLabel("Más hilos traducen antes, pero dejan menos CPU al juego.", cpu_box)
        cpu_hint.setWordWrap(True)
        cpu_form.addRow(cpu_hint)

        self.cache_spin = _int(0, 100_000, translation.cache_size, " frases")
        self.cache_spin.setSingleStep(500)
        self.timeout_spin = _double(1, 120, translation.timeout_s, 1, " s")
        self.disk_label = QLabel(self)
        self.clear_button = QPushButton("Borrar caché de traducciones", self)
        self.clear_button.clicked.connect(self.clear_cache_requested)
        clear_row = QHBoxLayout()
        clear_row.addWidget(self.disk_label, 1)
        clear_row.addWidget(self.clear_button)
        cache_box = QGroupBox("Traducción", self)
        cache_form = QFormLayout(cache_box)
        cache_form.addRow("Caché en memoria", self.cache_spin)
        cache_form.addRow("Tiempo máximo por petición", self.timeout_spin)
        cache_form.addRow(clear_row)
        self.set_disk_cache_entries(disk_cache_entries)

        self.updates_check = QCheckBox("Buscar nuevas versiones al iniciar (una vez al día)", self)
        updates_box = self._build_updates_box()

        layout = QVBoxLayout(self)
        layout.addWidget(capture_box)
        layout.addWidget(cpu_box)
        layout.addWidget(cache_box)
        layout.addWidget(updates_box)
        layout.addStretch(1)

    def _build_capture_box(self, capture: CaptureSettings) -> QGroupBox:
        self.backend_combo = QComboBox(self)
        for name, label in BACKEND_CHOICES:
            self.backend_combo.addItem(label, name)
        self.backend_combo.setCurrentIndex(max(self.backend_combo.findData(capture.backend), 0))
        self.fps_spin = _double(1, 240, capture.target_fps, 5, " fps")
        self.fps_spin.setToolTip(
            "Capturas por segundo. Más no acelera la traducción: el OCR manda."
        )
        self.settle_spin = _double(0, 5, capture.settle_time_s, 0.05, " s")
        self.settle_spin.setToolTip(
            "Espera a que el texto deje de cambiar (p. ej. el efecto máquina de escribir) "
            "antes de leerlo"
        )
        self.max_wait_spin = _double(0, 10, capture.max_wait_s, 0.25, " s")
        self.max_wait_spin.setSpecialValueText("Sin límite")
        self.max_wait_spin.setToolTip(
            "En juegos con animación la imagen nunca deja de cambiar: pasado este tiempo "
            "se lee igualmente. Con «Sin límite» solo se lee cuando la imagen se detiene."
        )
        capture_box = QGroupBox("Captura", self)
        capture_form = QFormLayout(capture_box)
        capture_form.addRow("Método", self.backend_combo)
        capture_form.addRow("Frecuencia", self.fps_spin)
        capture_form.addRow("Espera hasta que el texto se estabilice", self.settle_spin)
        capture_form.addRow("Si la imagen no deja de cambiar, leer cada", self.max_wait_spin)
        return capture_box

    def _build_updates_box(self) -> QGroupBox:
        self.updates_check.setChecked(self._updates.check)
        self.updates_check.setToolTip(
            "Consulta las releases públicas de GitHub. Solo avisa: nunca descarga nada."
        )
        box = QGroupBox("Actualizaciones", self)
        layout = QVBoxLayout(box)
        layout.addWidget(self.updates_check)
        return box

    def set_disk_cache_entries(self, count: int | None) -> None:
        """Muestra cuántas traducciones hay guardadas en disco (``None`` = sin disco)."""
        if count is None:
            self.disk_label.setText("La caché solo se guarda en memoria.")
        else:
            self.disk_label.setText(f"Guardadas en disco: {count} traducciones.")

    def values(self) -> tuple[CaptureSettings, OcrSettings, TranslationSettings]:
        """Las tres secciones con los valores de los controles."""
        capture = self._capture.model_copy(
            update={
                "backend": self.backend_combo.currentData(),
                "target_fps": self.fps_spin.value(),
                "settle_time_s": self.settle_spin.value(),
                "max_wait_s": self.max_wait_spin.value(),
            }
        )
        ocr = self._ocr.model_copy(update={"threads": self.ocr_threads_spin.value()})
        translation = self._translation.model_copy(
            update={
                "nllb_threads": self.nllb_threads_spin.value(),
                "cache_size": self.cache_spin.value(),
                "timeout_s": self.timeout_spin.value(),
            }
        )
        return capture, ocr, translation

    def updates_value(self) -> UpdateSettings:
        """Sección de actualizaciones con el estado de la casilla."""
        return self._updates.model_copy(update={"check": self.updates_check.isChecked()})
