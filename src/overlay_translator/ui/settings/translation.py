"""Pestaña «Traducción»: motor, idioma, traducción en dos pasos, claves y servidor LLM.

Las claves nunca se muestran ni se guardan en ``settings.json``: la pestaña solo
indica si hay una guardada, y el controlador las escribe en el Administrador de
credenciales de Windows a través de :class:`SecretStore`. Un campo vacío deja la
clave como estaba; para quitarla está el botón «Borrar».
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.config.languages import LANGUAGES, SOURCE_LANGUAGES
from overlay_translator.config.secrets import SecretName
from overlay_translator.config.settings import TranslatorName
from overlay_translator.translators.llm import LM_STUDIO_URL, OLLAMA_URL, OPENAI_URL
from overlay_translator.ui.tray import TRANSLATION_CHOICES

if TYPE_CHECKING:
    from collections.abc import Mapping

    from overlay_translator.config.settings import LlmSettings, TranslationSettings

LLM_PRESETS: Final[tuple[tuple[str, str], ...]] = (
    ("OpenAI", OPENAI_URL),
    ("Ollama (local)", OLLAMA_URL),
    ("LM Studio (local)", LM_STUDIO_URL),
)
SECRET_LABELS: Final[dict[SecretName, str]] = {
    SecretName.DEEPL: "Clave de DeepL",
    SecretName.GOOGLE: "Clave de Google Cloud",
    SecretName.LLM: "Clave del LLM",
}
PIVOT_HINT: Final = (
    "El primer motor traduce del idioma del juego al inglés y el de arriba, del inglés "
    "al idioma de destino. Úsalo para aprovechar el motor más fuerte en japonés "
    "(un LLM, DeepL) aunque otro dé mejor español."
)
STORED_PLACEHOLDER: Final = "guardada · escribe para sustituirla"
EMPTY_PLACEHOLDER: Final = "sin clave"


class SecretField(QWidget):
    """Campo de contraseña con botón de borrado; no muestra la clave guardada."""

    def __init__(self, name: SecretName, *, stored: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.name = name
        self._delete = False
        self.edit = QLineEdit(self)
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setObjectName(f"secret_{name.value}")
        self.clear_button = QPushButton("Borrar", self)
        self.clear_button.setObjectName(f"clear_{name.value}")
        self.clear_button.clicked.connect(self._mark_deleted)
        self.edit.textEdited.connect(self._on_edited)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.clear_button)
        self._set_stored(stored=stored)

    def _set_stored(self, *, stored: bool) -> None:
        self.edit.setPlaceholderText(STORED_PLACEHOLDER if stored else EMPTY_PLACEHOLDER)
        self.clear_button.setEnabled(stored)

    def _mark_deleted(self) -> None:
        self._delete = True
        self.edit.clear()
        self._set_stored(stored=False)

    def _on_edited(self, _text: str) -> None:
        self._delete = False

    def change(self) -> str | None:
        """Nuevo valor (``""`` = borrar) o ``None`` si no cambia."""
        value = self.edit.text().strip()
        if value:
            return value
        return "" if self._delete else None


class TranslationPage(QWidget):
    """Motor, idioma de destino, claves y servidor compatible con OpenAI."""

    def __init__(
        self,
        current: TranslationSettings,
        stored_secrets: Mapping[SecretName, bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._current = current

        self.engine_combo = QComboBox(self)
        for engine, label in TRANSLATION_CHOICES:
            self.engine_combo.addItem(label, engine.value)
        self.engine_combo.setCurrentIndex(max(self.engine_combo.findData(current.engine.value), 0))
        self.source_combo = QComboBox(self)
        for code in SOURCE_LANGUAGES:
            self.source_combo.addItem(LANGUAGES[code].label, code)
        self.source_combo.setCurrentIndex(
            max(self.source_combo.findData(current.source_language), 0)
        )
        self.target_combo = QComboBox(self)
        self._fill_targets(current.source_language, current.target_language)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        self.context_spin = QSpinBox(self)
        self.context_spin.setRange(0, 20)
        self.context_spin.setValue(current.context_lines)
        self.context_spin.setToolTip("Bloques anteriores que se envían como contexto (DeepL, LLM)")
        general = QFormLayout()
        general.addRow("Idioma del juego", self.source_combo)
        general.addRow("Motor", self.engine_combo)
        general.addRow("Traducir al", self.target_combo)
        general.addRow("Líneas de contexto", self.context_spin)

        self._secrets = {
            name: SecretField(name, stored=stored_secrets.get(name, False), parent=self)
            for name in SecretName
        }
        keys_box = QGroupBox("Servicios en la nube", self)
        keys = QFormLayout(keys_box)
        keys.addRow(SECRET_LABELS[SecretName.DEEPL], self._secrets[SecretName.DEEPL])
        keys.addRow(SECRET_LABELS[SecretName.GOOGLE], self._secrets[SecretName.GOOGLE])
        keys_hint = QLabel(
            "Las claves se guardan cifradas en el Administrador de credenciales de "
            "Windows, nunca en archivos de configuración.",
            keys_box,
        )
        keys_hint.setWordWrap(True)
        keys.addRow(keys_hint)

        layout = QVBoxLayout(self)
        layout.addLayout(general)
        layout.addWidget(self._build_pivot_box(current))
        layout.addWidget(keys_box)
        layout.addWidget(self._build_llm_box(current.llm))
        layout.addStretch(1)

    def _fill_targets(self, source: str, selected: str) -> None:
        """Idiomas de destino: todos menos el del juego."""
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for code, entry in LANGUAGES.items():
            if code != source:
                self.target_combo.addItem(entry.label, code)
        fallback = self.target_combo.findData("es" if source != "es" else "en")
        index = self.target_combo.findData(selected)
        self.target_combo.setCurrentIndex(index if index >= 0 else max(fallback, 0))
        self.target_combo.blockSignals(False)

    def _on_source_changed(self, _index: int) -> None:
        self._fill_targets(self.source, str(self.target_combo.currentData()))
        self._update_pivot()

    @property
    def source(self) -> str:
        """Idioma del juego elegido."""
        return str(self.source_combo.currentData())

    def _build_pivot_box(self, current: TranslationSettings) -> QGroupBox:
        box = QGroupBox("Traducción en dos pasos", self)
        form = QFormLayout(box)
        pivot = LANGUAGES[current.pivot.language].label.lower()
        self.pivot_check = QCheckBox(f"Pasar por el {pivot}", box)
        self.pivot_check.setChecked(current.pivot.enabled)
        self.pivot_engine_combo = QComboBox(box)
        for engine, label in TRANSLATION_CHOICES:
            if engine is not TranslatorName.OFF:
                self.pivot_engine_combo.addItem(label, engine.value)
        self.pivot_engine_combo.setCurrentIndex(
            max(self.pivot_engine_combo.findData(current.pivot.engine.value), 0)
        )
        hint = QLabel(PIVOT_HINT, box)
        hint.setWordWrap(True)
        self.pivot_warning = QLabel(box)
        self.pivot_warning.setWordWrap(True)
        self.pivot_engine_label = QLabel(box)
        form.addRow(self.pivot_check)
        form.addRow(self.pivot_engine_label, self.pivot_engine_combo)
        form.addRow(hint)
        form.addRow(self.pivot_warning)
        self.pivot_check.toggled.connect(self._update_pivot)
        self.pivot_engine_combo.currentIndexChanged.connect(self._update_pivot)
        self.engine_combo.currentIndexChanged.connect(self._update_pivot)
        self.target_combo.currentIndexChanged.connect(self._update_pivot)
        self._update_pivot()
        return box

    def _update_pivot(self, *_args: object) -> None:
        pivot = LANGUAGES[self._current.pivot.language].label.lower()
        source = LANGUAGES[self.source].label.lower()
        self.pivot_engine_label.setText(f"Primer paso ({source} → {pivot})")
        enabled = self.pivot_check.isChecked()
        self.pivot_engine_combo.setEnabled(enabled)
        self.pivot_warning.setText(self.pivot_warning_text() if enabled else "")

    def pivot_warning_text(self) -> str:
        """Aviso sobre la combinación elegida para los dos pasos (vacío si es razonable)."""
        first = TranslatorName(str(self.pivot_engine_combo.currentData()))
        second = TranslatorName(str(self.engine_combo.currentData()))
        pivot = self._current.pivot.language
        if second is TranslatorName.OFF:
            return "Con la traducción desactivada no se usa ningún paso."
        if self.source == pivot:
            return "El juego ya está en el idioma intermedio: se traducirá en un solo paso."
        if str(self.target_combo.currentData()) == pivot:
            return "El destino ya es el idioma intermedio: se traducirá en un solo paso."
        if first is TranslatorName.NLLB and second is TranslatorName.NLLB:
            return "⚠ NLLB en los dos pasos no funciona: cargaría el modelo dos veces."
        if first is second:
            return (
                "El mismo motor en los dos pasos rara vez mejora la traducción "
                "y gasta el doble de cuota o de tiempo."
            )
        return ""

    def _build_llm_box(self, current: LlmSettings) -> QGroupBox:
        llm_box = QGroupBox("LLM compatible con OpenAI", self)
        llm = QFormLayout(llm_box)
        self.url_combo = QComboBox(llm_box)
        self.url_combo.setEditable(True)
        for label, url in LLM_PRESETS:
            self.url_combo.addItem(f"{label} — {url}", url)
        self.url_combo.setEditText(current.base_url)
        self.url_combo.activated.connect(self._on_preset)
        self.model_edit = QLineEdit(current.model, llm_box)
        self.model_edit.setPlaceholderText("p. ej. qwen3:8b en Ollama")
        self.temperature_spin = QDoubleSpinBox(llm_box)
        self.temperature_spin.setRange(0.0, 2.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setValue(current.temperature)
        llm.addRow("URL base", self.url_combo)
        llm.addRow("Modelo", self.model_edit)
        llm.addRow("Temperatura", self.temperature_spin)
        llm.addRow(SECRET_LABELS[SecretName.LLM], self._secrets[SecretName.LLM])
        llm.addRow(QLabel("Ollama y LM Studio no necesitan clave.", llm_box))
        return llm_box

    def _on_preset(self, index: int) -> None:
        self.url_combo.setEditText(str(self.url_combo.itemData(index)))

    def secret_field(self, name: SecretName) -> QLineEdit:
        """Campo de texto de una clave."""
        return self._secrets[name].edit

    def clear_secret(self, name: SecretName) -> None:
        """Marca una clave para borrarla al aceptar."""
        self._secrets[name].clear_button.click()

    def values(self) -> dict[str, Any]:
        """Campos de :class:`TranslationSettings` que controla esta pestaña (sin validar)."""
        llm = {
            "base_url": self.url_combo.currentText().strip(),
            "model": self.model_edit.text().strip(),
            "temperature": self.temperature_spin.value(),
        }
        return {
            "engine": TranslatorName(str(self.engine_combo.currentData())),
            "source_language": self.source,
            "target_language": str(self.target_combo.currentData()),
            "context_lines": self.context_spin.value(),
            "llm": self._current.llm.model_dump() | llm,
            "pivot": self._current.pivot.model_dump()
            | {
                "enabled": self.pivot_check.isChecked(),
                "engine": TranslatorName(str(self.pivot_engine_combo.currentData())),
            },
        }

    def secret_changes(self) -> dict[SecretName, str]:
        """Claves que cambian: texto nuevo para guardar o ``""`` para borrar."""
        return {
            name: value
            for name, secret in self._secrets.items()
            if (value := secret.change()) is not None
        }
