"""Diálogo de configuración de la traducción: idioma, claves y servidor LLM.

Las claves nunca se muestran ni se guardan en ``settings.json``: el diálogo solo
indica si hay una guardada, y el controlador las escribe en el Administrador de
credenciales de Windows a través de :class:`SecretStore`. Un campo vacío deja la
clave como estaba; para quitarla está el botón «Borrar».
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.config.languages import LANGUAGES
from overlay_translator.config.secrets import SecretName
from overlay_translator.config.settings import LlmSettings, TranslationSettings
from overlay_translator.translators.llm import LM_STUDIO_URL, OLLAMA_URL, OPENAI_URL

if TYPE_CHECKING:
    from collections.abc import Mapping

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
STORED_PLACEHOLDER: Final = "guardada · escribe para sustituirla"
EMPTY_PLACEHOLDER: Final = "sin clave"


@dataclass(frozen=True, slots=True)
class TranslationDialogResult:
    """Lo que el usuario aceptó.

    ``secrets`` solo contiene las claves que cambian: un texto nuevo para guardar
    o una cadena vacía para borrarla.
    """

    settings: TranslationSettings
    secrets: dict[SecretName, str] = field(default_factory=dict)


class _SecretField(QWidget):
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


class TranslationDialog(QDialog):
    """Idioma de destino, claves de API y servidor compatible con OpenAI."""

    def __init__(
        self,
        current: TranslationSettings,
        stored_secrets: Mapping[SecretName, bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configurar traducción")
        self.setMinimumWidth(480)
        self._current = current
        self._result: TranslationDialogResult | None = None

        self.target_combo = QComboBox(self)
        for code, entry in LANGUAGES.items():
            if code != current.source_language:
                self.target_combo.addItem(entry.label, code)
        self.target_combo.setCurrentIndex(
            max(self.target_combo.findData(current.target_language), 0)
        )
        self.context_spin = QSpinBox(self)
        self.context_spin.setRange(0, 20)
        self.context_spin.setValue(current.context_lines)
        self.context_spin.setToolTip("Bloques anteriores que se envían como contexto (DeepL, LLM)")
        general = QFormLayout()
        general.addRow("Traducir al", self.target_combo)
        general.addRow("Líneas de contexto", self.context_spin)

        self._secrets = {
            name: _SecretField(name, stored=stored_secrets.get(name, False), parent=self)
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

        llm_box = self._build_llm_box(current.llm)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(general)
        layout.addWidget(keys_box)
        layout.addWidget(llm_box)
        layout.addWidget(buttons)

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
        llm_hint = QLabel("Ollama y LM Studio no necesitan clave.", llm_box)
        llm.addRow(llm_hint)
        return llm_box

    def secret_field(self, name: SecretName) -> QLineEdit:
        """Campo de texto de una clave (para pruebas)."""
        return self._secrets[name].edit

    def clear_secret(self, name: SecretName) -> None:
        """Marca una clave para borrarla al aceptar."""
        self._secrets[name].clear_button.click()

    def _on_preset(self, index: int) -> None:
        self.url_combo.setEditText(str(self.url_combo.itemData(index)))

    def collect(self) -> TranslationDialogResult:
        """Lee los campos y valida.

        Raises:
            ValidationError: si la URL o algún valor no son válidos.
        """
        llm = LlmSettings(
            base_url=self.url_combo.currentText(),
            model=self.model_edit.text(),
            temperature=self.temperature_spin.value(),
        )
        settings = TranslationSettings.model_validate(
            self._current.model_dump()
            | {
                "target_language": str(self.target_combo.currentData()),
                "context_lines": self.context_spin.value(),
                "llm": llm.model_dump(),
            }
        )
        changes = {
            name: value
            for name, secret in self._secrets.items()
            if (value := secret.change()) is not None
        }
        return TranslationDialogResult(settings, changes)

    def result_value(self) -> TranslationDialogResult | None:
        """Lo aceptado, o ``None`` si se canceló."""
        return self._result

    def accept(self) -> None:
        """Solo cierra si los valores son válidos."""
        try:
            self._result = self.collect()
        except ValidationError as error:
            details = "\n".join(str(item["msg"]) for item in error.errors())
            QMessageBox.warning(self, "Configuración no válida", details)
            return
        super().accept()
