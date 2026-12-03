"""Ventana de ajustes unificada: una pestaña por sección de la configuración.

Las pestañas solo leen y escriben controles; la ventana junta sus valores en un
:class:`AppSettings` y lo valida entero al aceptar, así un error en una pestaña
(p. ej. un atajo repetido) no deja guardada la mitad de los cambios.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QMessageBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.config.settings import AppSettings
from overlay_translator.ui.settings.appearance import AppearancePage
from overlay_translator.ui.settings.hotkeys import HotkeyPage
from overlay_translator.ui.settings.ocr import OcrPage
from overlay_translator.ui.settings.performance import PerformancePage
from overlay_translator.ui.settings.translation import TranslationPage

if TYPE_CHECKING:
    from collections.abc import Mapping

    from overlay_translator.config.secrets import SecretName

TABS: Final[tuple[tuple[str, str], ...]] = (
    ("appearance", "Visualización"),
    ("translation", "Traducción"),
    ("ocr", "OCR"),
    ("hotkeys", "Atajos"),
    ("performance", "Rendimiento"),
)


@dataclass(frozen=True, slots=True)
class SettingsResult:
    """Lo que el usuario aceptó.

    ``secrets`` solo contiene las claves que cambian: un texto nuevo para guardar
    o una cadena vacía para borrarla.
    """

    settings: AppSettings
    secrets: dict[SecretName, str] = field(default_factory=dict)


class SettingsDialog(QDialog):
    """Ajustes de visualización, traducción, OCR, atajos y rendimiento."""

    def __init__(
        self,
        current: AppSettings,
        stored_secrets: Mapping[SecretName, bool],
        *,
        disk_cache_entries: int | None,
        tab: str = "appearance",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ajustes · Overlay Translator")
        self.setMinimumSize(560, 560)
        self._current = current
        self._result: SettingsResult | None = None

        self.appearance = AppearancePage(current.overlay, self)
        self.translation = TranslationPage(current.translation, stored_secrets, self)
        self.ocr = OcrPage(current.ocr, self)
        self.hotkeys = HotkeyPage(current.hotkeys, self)
        self.performance = PerformancePage(
            current.capture,
            current.ocr,
            current.translation,
            disk_cache_entries=disk_cache_entries,
            updates=current.updates,
            parent=self,
        )
        pages: dict[str, QWidget] = {
            "appearance": self.appearance,
            "translation": self.translation,
            "ocr": self.ocr,
            "hotkeys": self.hotkeys,
            "performance": self.performance,
        }
        self.tabs = QTabWidget(self)
        for key, label in TABS:
            self.tabs.addTab(pages[key], label)
        self.open_tab(tab)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)

    def open_tab(self, key: str) -> None:
        """Muestra la pestaña ``key`` (una de :data:`TABS`); las desconocidas se ignoran."""
        for index, (tab_key, _label) in enumerate(TABS):
            if tab_key == key:
                self.tabs.setCurrentIndex(index)
                return

    def current_tab(self) -> str:
        """Clave de la pestaña visible."""
        return TABS[self.tabs.currentIndex()][0]

    def collect(self) -> tuple[SettingsResult | None, str, list[str]]:
        """Junta y valida todas las pestañas.

        Returns:
            El resultado, o ``None`` junto con la pestaña que tiene el primer error
            y los mensajes para el usuario.
        """
        hotkeys, errors = self.hotkeys.values()
        if hotkeys is None:
            return None, "hotkeys", errors
        capture, perf_ocr, perf_translation = self.performance.values()
        ocr = self.ocr.values(perf_ocr)
        data = self._current.model_dump()
        data.update(
            hotkeys=hotkeys.model_dump(),
            overlay=self.appearance.values().model_dump(),
            capture=capture.model_dump(),
            ocr=ocr.model_dump(),
            translation=perf_translation.model_dump() | self.translation.values(),
            updates=self.performance.updates_value().model_dump(),
        )
        try:
            settings = AppSettings.model_validate(data)
        except ValidationError as error:
            first = str(error.errors()[0]["loc"][0]) if error.errors() else "appearance"
            tab = "appearance" if first == "overlay" else first
            if tab in {"capture", "updates"}:
                tab = "performance"
            messages = [str(item["msg"]) for item in error.errors()]
            return None, tab, messages
        return SettingsResult(settings, self.translation.secret_changes()), "", []

    def result_value(self) -> SettingsResult | None:
        """Lo aceptado, o ``None`` si se canceló."""
        return self._result

    def accept(self) -> None:
        """Solo cierra si todas las pestañas son válidas; si no, muestra la culpable."""
        result, tab, errors = self.collect()
        if result is None:
            self.open_tab(tab)
            QMessageBox.warning(self, "Ajustes no válidos", "\n".join(errors))
            return
        self._result = result
        super().accept()
