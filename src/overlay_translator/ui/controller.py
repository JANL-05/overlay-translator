"""Orquestador de la interfaz: une configuración, atajos, bandeja, overlay y pipeline.

Todo lo que toca widgets ocurre en el hilo principal. El pipeline corre en hilos
propios y llega aquí por :class:`SlotBridge`::

    CaptureWorker ─▶ LatestSlot[Frame] ─▶ OcrWorker ─▶ LatestSlot[OcrResult]
        ─▶ TranslationWorker ─▶ LatestSlot[TranslatedResult] ─▶ overlay

El overlay muestra primero el texto reconocido y lo sustituye por la traducción
en cuanto llega. Al aplicar ajustes solo se reinicia la etapa que cambia y las
posteriores: un motor de traducción nuevo no corta la captura ni el OCR.

La caché de traducciones y el historial viven en una base SQLite local. Si no se
puede abrir (disco lleno, archivo de una versión más nueva), la aplicación sigue
funcionando con una base en memoria y lo avisa.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from overlay_translator.config.languages import SOURCE_LANGUAGES
from overlay_translator.config.secrets import KeyringSecretStore, SecretName, SecretStoreError
from overlay_translator.config.settings import TranslatorName, default_models_dir
from overlay_translator.core.capture import (
    CaptureWorker,
    LatestSlot,
    create_capture_backend,
)
from overlay_translator.core.database import Database, DatabaseError, default_database_path
from overlay_translator.core.glossary import GlossaryError, GlossaryStore
from overlay_translator.core.history import HistoryStore
from overlay_translator.core.models import Frame, Region
from overlay_translator.core.updates import (
    Release,
    UpdateResult,
    check_in_background,
    fetch_latest_release,
    is_check_due,
)
from overlay_translator.ocr import OcrResult, OcrWorker, create_ocr_engine
from overlay_translator.translators import TranslationCache, create_translator
from overlay_translator.translators.cache import DiskCache
from overlay_translator.translators.worker import TranslatedResult, TranslationWorker
from overlay_translator.ui.capture_exclusion import CaptureExclusionFilter
from overlay_translator.ui.glossary_window import GlossaryWindow
from overlay_translator.ui.history_window import HistoryWindow
from overlay_translator.ui.hotkeys import GlobalHotkeyManager
from overlay_translator.ui.main_window import MainWindow
from overlay_translator.ui.overlay_window import OverlayBlock, OverlayWindow, screen_mapper_from_qt
from overlay_translator.ui.region_selector import RegionSelector
from overlay_translator.ui.settings import ACTION_LABELS, SettingsDialog
from overlay_translator.ui.slot_bridge import SlotBridge
from overlay_translator.ui.tray import DISPLAY_CHOICES, OCR_CHOICES, TrayMenu

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from overlay_translator.config.secrets import SecretStore
    from overlay_translator.config.settings import (
        AppSettings,
        CaptureSettings,
        OcrSettings,
        SettingsStore,
        TranslationSettings,
    )
    from overlay_translator.core.capture import CaptureBackend, CaptureBackendName
    from overlay_translator.ocr import OcrEngine
    from overlay_translator.translators import Translator
    from overlay_translator.translators.download import DownloadProgress

logger = logging.getLogger(__name__)

DIAGNOSTICS_INTERVAL_MS: Final = 500

type BackendFactory = Callable[[CaptureBackendName], CaptureBackend]
type OcrEngineFactory = Callable[[OcrSettings, str], OcrEngine]
"""Crea el motor OCR para unos ajustes y el idioma del juego."""
type TranslatorFactory = Callable[[TranslationSettings, DownloadProgress], Translator | None]


def choose_backend(
    configured: CaptureBackendName, region: Region, primary: Region | None
) -> CaptureBackendName:
    """Backend efectivo para ``region``.

    DXGI (vía dxcam) solo captura el monitor principal. Con ``auto`` y una región
    en otro monitor se usa ``mss``, que es más lento pero cubre todo el escritorio.
    """
    if configured == "auto" and primary is not None and not primary.contains(region):
        return "mss"
    return configured


class AppController(QObject):
    """Estado de la aplicación y reacción a las acciones del usuario."""

    update_checked = Signal(object)
    """Resultado (:class:`UpdateResult`) de la comprobación de versiones.

    Se emite desde el hilo de la consulta; la conexión en cola lo entrega en el
    hilo de la interfaz.
    """

    def __init__(
        self,
        store: SettingsStore,
        *,
        backend_factory: BackendFactory | None = None,
        backend_override: CaptureBackendName | None = None,
        ocr_factory: OcrEngineFactory | None = None,
        translator_factory: TranslatorFactory | None = None,
        secrets: SecretStore | None = None,
        models_dir: Path | None = None,
        database: Database | None = None,
        release_fetcher: Callable[[], Release] | None = None,
        clock: Callable[[], float] = time.time,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._backend_override = backend_override
        self._settings = store.load()
        self._backend_factory: BackendFactory = backend_factory or _default_backend_factory
        resolved_models_dir = models_dir or default_models_dir()
        self._ocr_factory: OcrEngineFactory = ocr_factory or (
            lambda ocr, language: create_ocr_engine(ocr, resolved_models_dir, language)
        )
        self._secrets: SecretStore = secrets or KeyringSecretStore()
        secret_store = self._secrets
        self._translator_factory: TranslatorFactory = translator_factory or (
            lambda translation, progress: _default_translator(
                translation, secret_store, resolved_models_dir, progress
            )
        )
        self._database_error: str | None = None
        self._database = database or self._open_database()
        self._cache = TranslationCache(
            self._settings.translation.cache_size, disk=DiskCache(self._database)
        )
        self._history = HistoryStore(self._database)
        self._history_window: HistoryWindow | None = None
        self._init_glossaries()
        self._release_fetcher: Callable[[], Release] = release_fetcher or fetch_latest_release
        self._clock = clock
        self._update_check_running = False
        self._available_update: Release | None = None

        self._capture: CaptureWorker | None = None
        self._capture_backend: CaptureBackendName | None = None
        self._frames: LatestSlot[Frame] | None = None
        self._ocr: OcrWorker | None = None
        self._ocr_results: LatestSlot[OcrResult] | None = None
        self._translation: TranslationWorker | None = None
        self._bridge: SlotBridge | None = None
        self._last_result: TranslatedResult | None = None
        self._ocr_failure_reported = False
        self._translation_failure_reported = False

        self.overlay = OverlayWindow(self._settings.overlay)
        self.selector = RegionSelector(self)
        self.selector.finished.connect(self._on_region_selected)
        self.hotkeys = GlobalHotkeyManager(self)
        self.hotkeys.activated.connect(self.handle_action)
        self.tray = TrayMenu(self._settings, self)
        self.main_window = MainWindow(self._settings)
        self._connect_controls(self.tray)
        self._connect_controls(self.main_window)
        self.tray.show_window_requested.connect(self.show_main_window)
        self._connect_main_window()
        self._tray_hint_shown = False
        # Ninguna ventana propia debe aparecer en la captura que lee el OCR.
        self._capture_exclusion = CaptureExclusionFilter(parent=self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._capture_exclusion)

        self._diagnostics_timer = QTimer(self)
        self._diagnostics_timer.setInterval(DIAGNOSTICS_INTERVAL_MS)
        self._diagnostics_timer.timeout.connect(self._on_diagnostics_tick)
        self.update_checked.connect(self._on_update_checked)

    # -------------------------------------------------------------- Ciclo de vida
    @property
    def settings(self) -> AppSettings:
        """Configuración vigente."""
        return self._settings

    @property
    def worker(self) -> CaptureWorker | None:
        """Hilo de captura activo, si hay región."""
        return self._capture

    @property
    def ocr_worker(self) -> OcrWorker | None:
        """Hilo de OCR activo, si hay región."""
        return self._ocr

    @property
    def translation_worker(self) -> TranslationWorker | None:
        """Hilo de traducción activo, si hay región."""
        return self._translation

    @property
    def cache(self) -> TranslationCache:
        """Caché de traducciones compartida entre reinicios del motor."""
        return self._cache

    @property
    def history(self) -> HistoryStore:
        """Historial de diálogos traducidos."""
        return self._history

    @property
    def glossaries(self) -> GlossaryStore:
        """Glosarios guardados y el activo."""
        return self._glossaries

    @property
    def glossary_window(self) -> GlossaryWindow | None:
        """Ventana de glosarios, si ya se abrió alguna vez."""
        return self._glossary_window

    @property
    def history_window(self) -> HistoryWindow | None:
        """Ventana del historial, si ya se abrió alguna vez."""
        return self._history_window

    @property
    def available_update(self) -> Release | None:
        """Versión más nueva encontrada en GitHub, si la hay."""
        return self._available_update

    @property
    def last_result(self) -> OcrResult | None:
        """Último resultado de OCR mostrado."""
        return self._last_result.ocr if self._last_result is not None else None

    @property
    def last_translation(self) -> TranslatedResult | None:
        """Último resultado mostrado, con sus traducciones."""
        return self._last_result

    def start(self, *, show_window: bool = True) -> None:
        """Muestra la bandeja (y la ventana principal), registra los atajos y reanuda la región.

        Con ``show_window=False`` (arranque con Windows) solo aparece el icono de la
        bandeja, para no abrir una ventana cada vez que se enciende el equipo.
        """
        self.tray.show()
        if show_window:
            self.main_window.present()
        self._register_hotkeys()
        region = self._settings.capture.region
        self.main_window.set_region(region)
        if region is not None:
            self._start_capture(region)
        elif not show_window:
            self.tray.notify(
                "overlay-translator",
                f"Pulsa {self._settings.hotkeys.select_region} para elegir la zona a traducir.",
            )
        if self._database_error is not None:
            self.tray.notify(
                "El historial no se guardará",
                f"{self._database_error}. La caché y el historial solo duran esta sesión.",
            )
        self._diagnostics_timer.start()
        self.check_for_updates()

    def check_for_updates(self, *, force: bool = False) -> bool:
        """Consulta en segundo plano si hay versión nueva; devuelve si se lanzó.

        Sin ``force`` respeta el ajuste y el intervalo diario. El resultado llega a
        :meth:`_on_update_checked` por :attr:`update_checked`.
        """
        updates = self._settings.updates
        if self._update_check_running:
            return False
        if not force and not (updates.check and is_check_due(updates.last_check, self._clock())):
            return False
        self._update_check_running = True
        check_in_background(self._release_fetcher, self.update_checked.emit, self._clock)
        return True

    def open_update_page(self) -> None:
        """Abre en el navegador la página de la release encontrada."""
        if self._available_update is not None:
            QDesktopServices.openUrl(QUrl(self._available_update.url))

    def shutdown(self) -> None:
        """Detiene hilos, libera atajos y guarda la configuración."""
        self._diagnostics_timer.stop()
        self.selector.cancel()
        self._stop_pipeline()
        self.hotkeys.close()
        self.tray.hide()
        self.main_window.close_for_quit()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self._capture_exclusion)
        self.overlay.close()
        if self._history_window is not None:
            self._history_window.close()
        if self._glossary_window is not None:
            self._glossary_window.close()
        self._save()
        self._database.close()

    # -------------------------------------------------------------- Acciones
    def handle_action(self, action: str) -> None:
        """Ejecuta una acción por nombre (la usan atajos y menú)."""
        match action:
            case "select_region":
                # La ventana principal se aparta para que se vea el juego al elegir la zona.
                if self.main_window.isVisible() and not self.main_window.isMinimized():
                    self.main_window.showMinimized()
                self.selector.start()
            case "toggle_overlay":
                self.set_overlay_visible(visible=not self.overlay.enabled)
            case "show_history":
                self.show_history()
            case "quit":
                self.request_quit()
            case _:
                logger.warning("Acción desconocida: %s", action)

    def set_overlay_visible(self, *, visible: bool) -> None:
        """Muestra u oculta el overlay y sincroniza la bandeja."""
        self.overlay.set_enabled(visible)
        self.tray.set_overlay_visible(visible)
        self.main_window.set_overlay_visible(visible)

    def set_display_choice(self, key: str) -> None:
        """Cambia entre subtítulo debajo/encima y sobre el texto original."""
        for choice_key, _label, mode, position in DISPLAY_CHOICES:
            if choice_key == key:
                overlay = self._settings.overlay.model_copy(
                    update={"display_mode": mode, "subtitle_position": position}
                )
                self._update_settings(self._settings.model_copy(update={"overlay": overlay}))
                return
        logger.warning("Modo de visualización desconocido: %s", key)

    def set_diagnostics(self, *, enabled: bool) -> None:
        """Activa o desactiva el texto de diagnóstico en el overlay."""
        overlay = self._settings.overlay.model_copy(update={"show_diagnostics": enabled})
        self._update_settings(self._settings.model_copy(update={"overlay": overlay}))
        self._render()

    def set_match_text_colors(self, *, enabled: bool) -> None:
        """Copia (o no) los colores del texto original en el modo sobre el texto."""
        overlay = self._settings.overlay.model_copy(update={"match_text_colors": enabled})
        self._update_settings(self._settings.model_copy(update={"overlay": overlay}))
        self._render()

    def set_ocr_choice(self, key: str) -> None:
        """Cambia el motor/modelo OCR y reinicia solo el hilo de OCR."""
        for choice_key, _label, engine, model in OCR_CHOICES:
            if choice_key == key:
                self.set_ocr_settings(
                    self._settings.ocr.model_copy(update={"engine": engine, "model": model})
                )
                return
        logger.warning("Opción de OCR desconocida: %s", key)

    def set_furigana_filter(self, *, enabled: bool) -> None:
        """Activa o desactiva el filtro de furigana."""
        self.set_ocr_settings(self._settings.ocr.model_copy(update={"filter_furigana": enabled}))

    def set_ocr_settings(self, ocr: OcrSettings) -> None:
        """Aplica nuevos ajustes de OCR; la captura sigue funcionando sin cortes."""
        if ocr == self._settings.ocr:
            return
        self._update_settings(self._settings.model_copy(update={"ocr": ocr}))
        if self._frames is not None:
            self._restart_ocr(self._frames)

    def set_translator(self, key: str) -> None:
        """Cambia de motor de traducción; la captura y el OCR no se detienen."""
        try:
            engine = TranslatorName(key)
        except ValueError:
            logger.warning("Motor de traducción desconocido: %s", key)
            return
        self.set_translation_settings(
            self._settings.translation.model_copy(update={"engine": engine})
        )

    def set_translation_settings(self, translation: TranslationSettings) -> None:
        """Aplica nuevos ajustes de traducción y reinicia solo ese hilo.

        Si cambia el idioma del juego se reinicia también el OCR, que lo usa.
        """
        old = self._settings.translation
        if translation == old:
            return
        self._update_settings(self._settings.model_copy(update={"translation": translation}))
        self._cache.resize(translation.cache_size)
        if translation.source_language != old.source_language and self._frames is not None:
            self._restart_ocr(self._frames)
        elif self._ocr_results is not None:
            self._restart_translation(self._ocr_results)

    def set_source_language(self, code: str) -> None:
        """Cambia el idioma del juego (OCR, traducción y reglas propias del idioma)."""
        if code not in SOURCE_LANGUAGES:
            logger.warning("Idioma del juego no admitido: %s", code)
            return
        self.set_translation_settings(self._settings.translation.with_source(code))

    def show_main_window(self) -> None:
        """Muestra la ventana principal al frente."""
        self.main_window.present()

    def show_history(self) -> None:
        """Abre (o trae al frente) la ventana del historial."""
        if self._history_window is None:
            self._history_window = HistoryWindow(self._history)
            self._history_window.add_to_glossary_requested.connect(self.add_glossary_term)
        self._history_window.present()

    def show_glossary(self) -> None:
        """Abre (o trae al frente) la ventana de glosarios."""
        self._ensure_glossary_window().present()

    def add_glossary_term(self, source: str, target: str) -> None:
        """Pide un término prerrellenado (desde el historial) y lo guarda."""
        parent = self._history_window if self._history_window is not None else None
        self._ensure_glossary_window().add_dialog(source, target, parent=parent)

    def set_active_glossary(self, name: str) -> None:
        """Usa ``name`` al traducir (``""`` = ninguno) y retraduce lo que hay en pantalla."""
        if not self._glossaries.activate(name):
            logger.warning("No existe el glosario %r", name)
            name = ""
        glossary = self._settings.glossary.model_copy(update={"active": name})
        self._update_settings(self._settings.model_copy(update={"glossary": glossary}))
        self._refresh_glossary_list()
        if self._glossary_window is not None:
            self._glossary_window.sync_active()
        self._retranslate()

    def clear_translation_cache(self) -> None:
        """Vacía la caché de traducciones, en memoria y en disco."""
        self._cache.clear()

    def open_settings(self, tab: str = "appearance") -> None:
        """Abre la ventana de ajustes. Los atajos globales se suspenden mientras tanto."""
        self.hotkeys.unregister_all()
        stored = {name: self._has_secret(name) for name in SecretName}
        dialog = SettingsDialog(
            self._settings, stored, disk_cache_entries=self._cache.disk_size(), tab=tab
        )

        def clear_cache() -> None:
            self.clear_translation_cache()
            dialog.performance.set_disk_cache_entries(self._cache.disk_size())

        dialog.performance.clear_cache_requested.connect(clear_cache)
        try:
            accepted = dialog.exec() == SettingsDialog.DialogCode.Accepted
            result = dialog.result_value() if accepted else None
        finally:
            dialog.deleteLater()
        if result is not None:
            self.apply_settings(result.settings, result.secrets)
        self._register_hotkeys()

    def apply_settings(
        self, settings: AppSettings, secrets: Mapping[SecretName, str] | None = None
    ) -> None:
        """Guarda claves y ajustes y reinicia solo las etapas del pipeline que cambian.

        La región no se toca: se elige con el selector, no desde los ajustes.
        """
        secrets_changed = self._store_secrets(secrets or {})
        old = self._settings
        capture = settings.capture.model_copy(update={"region": old.capture.region})
        updates = settings.updates.model_copy(update={"last_check": old.updates.last_check})
        # El glosario activo se elige fuera del diálogo de ajustes.
        new = settings.model_copy(
            update={"capture": capture, "updates": updates, "glossary": old.glossary}
        )
        self._update_settings(new)
        if updates.check and not old.updates.check:
            self.check_for_updates()
        if new.translation.cache_size != old.translation.cache_size:
            self._cache.resize(new.translation.cache_size)
        region = capture.region
        if new.capture != old.capture and region is not None:
            self._start_capture(region, force=True)
        elif (
            new.ocr != old.ocr or new.translation.source_language != old.translation.source_language
        ) and self._frames is not None:
            self._restart_ocr(self._frames)
        elif (new.translation != old.translation or secrets_changed) and (
            self._ocr_results is not None
        ):
            self._restart_translation(self._ocr_results)
        self._render()

    def _store_secrets(self, secrets: Mapping[SecretName, str]) -> bool:
        """Guarda las claves que cambian; devuelve si alguna se guardó."""
        errors: list[str] = []
        stored = False
        for name, value in secrets.items():
            try:
                self._secrets.set(name, value)
            except SecretStoreError as error:
                errors.append(str(error))
            else:
                stored = True
        if errors:
            self.tray.notify("No se pudieron guardar las claves", "\n".join(errors))
        return stored

    def _has_secret(self, name: SecretName) -> bool:
        try:
            return bool(self._secrets.get(name))
        except SecretStoreError:
            return False

    def request_quit(self) -> None:
        """Cierra la aplicación de forma ordenada."""
        app = QGuiApplication.instance()
        if app is not None:
            app.quit()

    def set_region(self, region: Region) -> None:
        """Fija la región de captura, la guarda y (re)inicia la captura."""
        capture = self._settings.capture.model_copy(update={"region": region})
        self._update_settings(self._settings.model_copy(update={"capture": capture}))
        self.main_window.set_region(region)
        self._start_capture(region)

    # -------------------------------------------------------------- Internos
    def _connect_controls(self, controls: TrayMenu | MainWindow) -> None:
        """Conecta la bandeja o la ventana principal: emiten las mismas señales."""
        controls.select_region_requested.connect(lambda: self.handle_action("select_region"))
        controls.toggle_overlay_requested.connect(lambda: self.handle_action("toggle_overlay"))
        controls.display_choice_selected.connect(self.set_display_choice)
        controls.settings_requested.connect(self.open_settings)
        controls.history_requested.connect(self.show_history)
        controls.glossary_requested.connect(self.show_glossary)
        controls.diagnostics_toggled.connect(lambda on: self.set_diagnostics(enabled=bool(on)))
        controls.ocr_choice_selected.connect(self.set_ocr_choice)
        controls.furigana_toggled.connect(lambda on: self.set_furigana_filter(enabled=bool(on)))
        controls.match_colors_toggled.connect(
            lambda on: self.set_match_text_colors(enabled=bool(on))
        )
        controls.translator_selected.connect(self.set_translator)
        controls.update_requested.connect(self.open_update_page)
        controls.quit_requested.connect(self.request_quit)

    def _connect_main_window(self) -> None:
        """Señales que solo tiene la ventana principal."""
        self.main_window.hidden_to_tray.connect(self._on_hidden_to_tray)
        self.main_window.glossary_selected.connect(self.set_active_glossary)
        self.main_window.source_language_selected.connect(self.set_source_language)
        self._refresh_glossary_list()

    def _on_hidden_to_tray(self) -> None:
        if self._tray_hint_shown:
            return
        self._tray_hint_shown = True
        self.tray.notify(
            "Overlay Translator sigue activo",
            "La traducción continúa. Abre la ventana desde el icono 訳 de la bandeja; "
            "para cerrar del todo, usa Salir.",
            icon=QSystemTrayIcon.MessageIcon.Information,
        )

    def _init_glossaries(self) -> None:
        self._glossaries = GlossaryStore(self._database)
        self._glossary_window: GlossaryWindow | None = None
        name = self._settings.glossary.active
        try:
            found = self._glossaries.activate(name)
        except GlossaryError:
            logger.exception("No se pudo cargar el glosario %r", name)
            found = False
        if not found:
            logger.warning("El glosario activo %r ya no existe; se traduce sin glosario", name)
            glossary = self._settings.glossary.model_copy(update={"active": ""})
            self._settings = self._settings.model_copy(update={"glossary": glossary})

    def _ensure_glossary_window(self) -> GlossaryWindow:
        if self._glossary_window is None:
            self._glossary_window = GlossaryWindow(
                self._glossaries,
                self._history,
                source_language=self._settings.translation.source_language,
            )
            self._glossary_window.changed.connect(self._on_glossaries_changed)
            self._glossary_window.active_changed.connect(self.set_active_glossary)
        return self._glossary_window

    def _on_glossaries_changed(self) -> None:
        self._refresh_glossary_list()
        self._retranslate()

    def _refresh_glossary_list(self) -> None:
        try:
            names = self._glossaries.names()
        except GlossaryError:
            logger.exception("No se pudo leer la lista de glosarios")
            names = []
        self.main_window.set_glossaries(names, self._glossaries.active_name)

    def _retranslate(self) -> None:
        """Vuelve a pasar la última lectura por la traducción (con el glosario nuevo)."""
        if self._ocr_results is not None and self._last_result is not None:
            self._ocr_results.put(self._last_result.ocr)

    def _open_database(self) -> Database:
        path = default_database_path()
        try:
            return Database(path)
        except DatabaseError as error:
            logger.exception("Se usará una base en memoria")
            self._database_error = str(error)
            return Database(None)

    def _register_hotkeys(self) -> None:
        errors = self.hotkeys.register_all(self._settings.hotkeys.as_actions())
        if errors and self.hotkeys.supported:
            lines = [f"{ACTION_LABELS.get(a, a)}: {e}" for a, e in errors.items()]
            self.tray.notify("Algunos atajos no se registraron", "\n".join(lines))

    def _update_settings(self, settings: AppSettings) -> None:
        self._settings = settings
        self.overlay.set_settings(settings.overlay)
        self.tray.apply_settings(settings)
        self.main_window.apply_settings(settings)
        if self._glossary_window is not None:
            self._glossary_window.set_source_language(settings.translation.source_language)
        self._save()

    def _on_update_checked(self, result: object) -> None:
        self._update_check_running = False
        if not isinstance(result, UpdateResult) or result.release is None:
            return
        updates = self._settings.updates.model_copy(update={"last_check": result.checked_at})
        self._settings = self._settings.model_copy(update={"updates": updates})
        self._save()
        if not result.update_available:
            return
        release = result.release
        self._available_update = release
        logger.info("Hay una versión nueva: %s", release.label)
        self.tray.show_update(release.label)
        self.main_window.show_update(release.label)
        self.tray.notify(
            f"Versión {release.label} disponible",
            "Pulsa aquí para abrir la página de descarga.",
            on_click=self.open_update_page,
            icon=QSystemTrayIcon.MessageIcon.Information,
        )

    def _save(self) -> None:
        try:
            self._store.save(self._settings)
        except OSError:
            logger.exception("No se pudo guardar la configuración en %s", self._store.path)

    def _on_region_selected(self, region: object) -> None:
        if region is None:
            logger.info("Selección de región cancelada")
            return
        if isinstance(region, Region):
            logger.info("Región seleccionada: %s", region)
            self.set_region(region)

    def _primary_physical_region(self) -> Region | None:
        if not QGuiApplication.screens():
            return None
        screen = QGuiApplication.primaryScreen()
        mapper = screen_mapper_from_qt()
        name = screen.name()
        info = next((s for s in mapper.screens if s.name == name), mapper.screens[0])
        return info.physical_region

    # ---------------------------------------------------------------- Pipeline
    def _start_capture(self, region: Region, *, force: bool = False) -> None:
        capture: CaptureSettings = self._settings.capture
        configured = self._backend_override or capture.backend
        backend = choose_backend(configured, region, self._primary_physical_region())
        self.overlay.set_region(region)
        self._last_result = None
        self._render()

        worker = self._capture
        reusable = worker is not None and worker.is_alive() and backend == self._capture_backend
        if worker is not None and reusable and not force:
            worker.set_region(region)
            return

        self._stop_pipeline()
        frames: LatestSlot[Frame] = LatestSlot()
        factory = self._backend_factory
        self._capture = CaptureWorker(
            lambda: factory(backend),
            region,
            frames,
            target_fps=capture.target_fps,
            settle_time_s=capture.settle_time_s,
            max_wait_s=capture.max_wait_s,
        )
        self._capture_backend = backend
        self._frames = frames
        self._capture.start()
        self._restart_ocr(frames)
        logger.info("Captura solicitada con backend %s para %s", backend, region)

    def _restart_ocr(self, frames: LatestSlot[Frame]) -> None:
        self._stop_ocr()
        results: LatestSlot[OcrResult] = LatestSlot()
        ocr_settings = self._settings.ocr
        language = self._settings.translation.source_language
        factory = self._ocr_factory
        self._ocr = OcrWorker(
            lambda: factory(ocr_settings, language),
            frames,
            results,
            ocr_settings,
            language=language,
        )
        self._ocr_results = results
        self._ocr_failure_reported = False
        self._ocr.start()
        self._restart_translation(results)

    def _restart_translation(self, results: LatestSlot[OcrResult]) -> None:
        self._stop_translation()
        translated: LatestSlot[TranslatedResult] = LatestSlot()
        translation = self._settings.translation
        factory = self._translator_factory
        self._translation = TranslationWorker(
            lambda progress: factory(translation, progress),
            results,
            translated,
            self._cache,
            context_lines=translation.context_lines,
            history=self._history,
            glossary=self._glossaries.snapshot,
        )
        self._bridge = SlotBridge(translated, "translation-bridge", self)
        self._bridge.item_ready.connect(self._on_translated)
        self._translation_failure_reported = False
        self._translation.start()
        self._bridge.start()
        # Lo que ya está en pantalla se vuelve a traducir con el motor nuevo.
        if self._last_result is not None:
            results.put(self._last_result.ocr)

    def _stop_translation(self) -> None:
        if self._translation is not None:
            self._translation.stop()
            self._translation = None
        if self._bridge is not None:
            self._bridge.stop()
            self._bridge.deleteLater()
            self._bridge = None

    def _stop_ocr(self) -> None:
        if self._ocr is not None:
            self._ocr.stop()
            self._ocr = None
        self._stop_translation()
        self._ocr_results = None

    def _stop_pipeline(self) -> None:
        if self._capture is not None:
            self._capture.stop()
            self._capture = None
        self._stop_ocr()
        self._frames = None
        self._capture_backend = None

    def _on_translated(self, item: object) -> None:
        if not isinstance(item, TranslatedResult):
            return
        window = self._history_window
        if item.recorded and window is not None and window.isVisible():
            window.add_entries(item.recorded)
        capture = self._capture
        if capture is None:
            return
        # Un resultado de la región anterior puede llegar justo tras cambiarla.
        if item.ocr.region != capture.region:
            return
        self._last_result = item
        self._render()

    # ------------------------------------------------------------------ Vista
    def _render(self) -> None:
        blocks: list[OverlayBlock] = []
        result = self._last_result
        if result is not None:
            blocks.extend(
                OverlayBlock(text=result.display_text(index), anchor=block.box, colors=block.colors)
                for index, block in enumerate(result.ocr.blocks)
            )
        capture = self._capture
        text = self.diagnostics_text()
        if self._settings.overlay.show_diagnostics and capture is not None and text is not None:
            blocks.append(OverlayBlock(text=text, anchor=capture.region))
        self.overlay.show_blocks(blocks)

    def _on_diagnostics_tick(self) -> None:
        ocr = self._ocr
        if ocr is not None and ocr.failure is not None and not self._ocr_failure_reported:
            self._ocr_failure_reported = True
            self.tray.notify("El OCR no se pudo iniciar", str(ocr.failure))
        translation = self._translation
        if (
            translation is not None
            and translation.failure is not None
            and not self._translation_failure_reported
        ):
            self._translation_failure_reported = True
            self.tray.notify("Traducción desactivada", translation.failure)
        if self._settings.overlay.show_diagnostics:
            self._render()

    def diagnostics_text(self) -> str | None:
        """Estado de captura y OCR, o ``None`` si no hay captura activa."""
        capture = self._capture
        if capture is None:
            return None
        if capture.failure is not None:
            return f"Captura detenida: {capture.failure}"
        stats = capture.stats()
        region = capture.region
        backend = capture.backend_name or "iniciando…"
        parts = [
            f"Captura {backend} · {region.width}x{region.height} px · "
            f"p95 {stats.grab_latency.p95_ms:.1f} ms · errores {stats.errors}",
            f"Enviadas al OCR {stats.published} · sin estabilizar {stats.forced}",
        ]
        ocr = self._ocr
        if ocr is not None:
            if ocr.failure is not None:
                parts.append(f"OCR no disponible: {ocr.failure}")
            elif ocr.engine_name is None:
                parts.append("OCR cargando modelo…")
            else:
                ocr_stats = ocr.stats()
                parts.append(
                    f"OCR {ocr.engine_name} · {ocr_stats.processed} lecturas · "
                    f"p50 {ocr_stats.latency.p50_ms:.0f} ms · p95 {ocr_stats.latency.p95_ms:.0f} ms"
                )
        translation_line = self._translation_diagnostics()
        if translation_line is not None:
            parts.append(translation_line)
        return "\n".join(parts)

    def _translation_diagnostics(self) -> str | None:
        worker = self._translation
        if worker is None or not worker.wait_ready(0):
            return None
        if worker.failure is not None:
            return f"Traducción desactivada: {worker.failure}"
        engine = worker.engine_name
        if engine is None:
            return "Traducción desactivada (solo texto original)"
        progress = worker.download_progress
        if progress is not None:
            return f"{engine}: descargando modelo {progress:.0%}"
        if worker.preparing:
            return f"{engine}: cargando modelo…"
        stats = worker.stats()
        line = (
            f"Traducción {engine} · {stats.translated} textos · "
            f"caché {stats.cache.hit_rate:.0%} · p50 {stats.latency.p50_ms:.0f} ms · "
            f"errores {stats.errors}"
        )
        if worker.last_error is not None:
            line += f"\nÚltimo fallo: {worker.last_error}"
        return line


def _default_translator(
    translation: TranslationSettings,
    secrets: SecretStore,
    models_dir: Path,
    progress: DownloadProgress,
) -> Translator | None:
    if translation.engine is TranslatorName.OFF:
        return None
    return create_translator(translation, secrets, models_dir, progress=progress)


def _default_backend_factory(name: CaptureBackendName) -> CaptureBackend:
    return create_capture_backend(name)
