"""Diálogo para cambiar los atajos globales.

Mientras está abierto, el controlador desactiva los atajos registrados: si no,
pulsar la combinación actual (p. ej. Ctrl+Alt+R) dispararía la acción en lugar de
llegar al campo de edición.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QKeySequenceEdit,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from overlay_translator.config.hotkeys import HotkeyParseError, parse_hotkey
from overlay_translator.config.settings import HotkeySettings

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

ACTION_LABELS: Final[dict[str, str]] = {
    "select_region": "Seleccionar región",
    "toggle_overlay": "Mostrar/ocultar overlay",
    "quit": "Salir",
}


def validate_bindings(bindings: dict[str, str]) -> tuple[HotkeySettings | None, list[str]]:
    """Valida y normaliza los atajos. Devuelve la configuración o la lista de errores."""
    errors: list[str] = []
    normalized: dict[str, str] = {}
    seen: dict[str, str] = {}
    for action, text in bindings.items():
        label = ACTION_LABELS.get(action, action)
        if not text.strip():
            errors.append(f"{label}: falta el atajo")
            continue
        try:
            hotkey = parse_hotkey(text)
        except HotkeyParseError as exc:
            errors.append(f"{label}: {exc}")
            continue
        if hotkey.text in seen:
            errors.append(f"{label}: {hotkey.text} ya se usa para «{seen[hotkey.text]}»")
            continue
        seen[hotkey.text] = label
        normalized[action] = hotkey.text
    if errors:
        return None, errors
    return HotkeySettings.model_validate(normalized), []


class HotkeyDialog(QDialog):
    """Tres campos de captura de atajo, botón de valores por defecto y validación."""

    def __init__(self, current: HotkeySettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Atajos de teclado")
        self.setMinimumWidth(380)
        self._result: HotkeySettings | None = None
        self._edits: dict[str, QKeySequenceEdit] = {}

        form = QFormLayout()
        for action, text in current.as_actions().items():
            edit = QKeySequenceEdit(QKeySequence(text), self)
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setObjectName(f"edit_{action}")
            self._edits[action] = edit
            form.addRow(ACTION_LABELS[action], edit)

        hint = QLabel(
            "Haz clic en un campo y pulsa la nueva combinación. "
            "Debe incluir al menos Ctrl, Alt, Shift o Win."
        )
        hint.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        reset = QPushButton("Restablecer valores por defecto", self)
        reset.setObjectName("reset_button")
        buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(self.reset_to_defaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def bindings(self) -> dict[str, str]:
        """Texto actual de cada campo, en el formato portable de Qt."""
        return {
            action: edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            for action, edit in self._edits.items()
        }

    def set_binding(self, action: str, text: str) -> None:
        """Escribe un atajo en un campo (útil para pruebas y para restablecer)."""
        self._edits[action].setKeySequence(QKeySequence(text))

    def reset_to_defaults(self) -> None:
        """Rellena los campos con los atajos por defecto (sin guardar todavía)."""
        for action, text in HotkeySettings().as_actions().items():
            self.set_binding(action, text)

    def result_settings(self) -> HotkeySettings | None:
        """Configuración aceptada, o ``None`` si se canceló."""
        return self._result

    def accept(self) -> None:
        """Solo cierra si todos los atajos son válidos y distintos."""
        settings, errors = validate_bindings(self.bindings())
        if settings is None:
            QMessageBox.warning(self, "Atajos no válidos", "\n".join(errors))
            return
        self._result = settings
        super().accept()
