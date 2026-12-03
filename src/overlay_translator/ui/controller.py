"""Orquestador de la interfaz: une configuración, atajos, bandeja, overlay y pipeline.

Todo lo que toca widgets ocurre en el hilo principal. El pipeline corre en hilos
propios y llega aquí por :class:`SlotBridge`::

    CaptureWorker ─▶ LatestSlot[Frame] ─▶ OcrWorker ─▶ LatestSlot[OcrResult] ─▶ overlay

Hasta el Módulo 4 el overlay muestra el texto japonés reconocido; después mostrará
la traducción.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication

from overlay_translator.config.settings import default_models_dir
from overlay_translator.core.capture import (
    CaptureWorker,
    LatestSlot,
    create_capture_backend,
)
from overlay_translator.core.models import Frame, Region
from overlay_translator.ocr import OcrResult, OcrWorker, create_ocr_engine
from overlay_translator.ui.hotkey_dialog import ACTION_LABELS, HotkeyDialog
from overlay_translator.ui.hotkeys import GlobalHotkeyManager
from overlay_translator.ui.overlay_window import OverlayBlock, OverlayWindow, screen_mapper_from_qt
from overlay_translator.ui.region_selector import RegionSelector
from overlay_translator.ui.slot_bridge import SlotBridge
from overlay_translator.ui.tray import DISPLAY_CHOICES, OCR_CHOICES, TrayMenu

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from overlay_translator.config.settings import (
        AppSettings,
        CaptureSettings,
        OcrSettings,
        SettingsStore,
    )
    from overlay_translator.core.capture import CaptureBackend, CaptureBackendName
    from overlay_translator.ocr import OcrEngine

logger = logging.getLogger(__name__)

DIAGNOSTICS_INTERVAL_MS: Final = 500

type BackendFactory = Callable[[CaptureBackendName], CaptureBackend]
type OcrEngineFactory = Callable[[OcrSettings], OcrEngine]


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

    def __init__(
        self,
        store: SettingsStore,
        *,
        backend_factory: BackendFactory | None = None,
        backend_override: CaptureBackendName | None = None,
        ocr_factory: OcrEngineFactory | None = None,
        models_dir: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._backend_override = backend_override
        self._settings = store.load()
        self._backend_factory: BackendFactory = backend_factory or _default_backend_factory
        resolved_models_dir = models_dir or default_models_dir()
        self._ocr_factory: OcrEngineFactory = ocr_factory or (
            lambda ocr: create_ocr_engine(ocr, resolved_models_dir)
        )

        self._capture: CaptureWorker | None = None
        self._capture_backend: CaptureBackendName | None = None
        self._frames: LatestSlot[Frame] | None = None
        self._ocr: OcrWorker | None = None
        self._bridge: SlotBridge | None = None
        self._last_result: OcrResult | None = None
        self._ocr_failure_reported = False

        self.overlay = OverlayWindow(self._settings.overlay)
        self.selector = RegionSelector(self)
        self.selector.finished.connect(self._on_region_selected)
        self.hotkeys = GlobalHotkeyManager(self)
        self.hotkeys.activated.connect(self.handle_action)
        self.tray = TrayMenu(self._settings, self)
        self._connect_tray()

        self._diagnostics_timer = QTimer(self)
        self._diagnostics_timer.setInterval(DIAGNOSTICS_INTERVAL_MS)
        self._diagnostics_timer.timeout.connect(self._on_diagnostics_tick)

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
    def last_result(self) -> OcrResult | None:
        """Último resultado de OCR mostrado."""
        return self._last_result

    def start(self) -> None:
        """Muestra la bandeja, registra los atajos y reanuda la última región."""
        self.tray.show()
        self._register_hotkeys()
        region = self._settings.capture.region
        if region is not None:
            self._start_capture(region)
        else:
            self.tray.notify(
                "overlay-translator",
                f"Pulsa {self._settings.hotkeys.select_region} para elegir la zona a traducir.",
            )
        self._diagnostics_timer.start()

    def shutdown(self) -> None:
        """Detiene hilos, libera atajos y guarda la configuración."""
        self._diagnostics_timer.stop()
        self.selector.cancel()
        self._stop_pipeline()
        self.hotkeys.close()
        self.tray.hide()
        self.overlay.close()
        self._save()

    # -------------------------------------------------------------- Acciones
    def handle_action(self, action: str) -> None:
        """Ejecuta una acción por nombre (la usan atajos y menú)."""
        match action:
            case "select_region":
                self.selector.start()
            case "toggle_overlay":
                self.set_overlay_visible(visible=not self.overlay.enabled)
            case "quit":
                self.request_quit()
            case _:
                logger.warning("Acción desconocida: %s", action)

    def set_overlay_visible(self, *, visible: bool) -> None:
        """Muestra u oculta el overlay y sincroniza la bandeja."""
        self.overlay.set_enabled(visible)
        self.tray.set_overlay_visible(visible)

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

    def configure_hotkeys(self) -> None:
        """Abre el diálogo de atajos. Los globales se suspenden mientras está abierto."""
        self.hotkeys.unregister_all()
        dialog = HotkeyDialog(self._settings.hotkeys)
        try:
            accepted = dialog.exec() == HotkeyDialog.DialogCode.Accepted
            new_hotkeys = dialog.result_settings() if accepted else None
        finally:
            dialog.deleteLater()
        if new_hotkeys is not None:
            self._update_settings(self._settings.model_copy(update={"hotkeys": new_hotkeys}))
        self._register_hotkeys()

    def request_quit(self) -> None:
        """Cierra la aplicación de forma ordenada."""
        app = QGuiApplication.instance()
        if app is not None:
            app.quit()

    def set_region(self, region: Region) -> None:
        """Fija la región de captura, la guarda y (re)inicia la captura."""
        capture = self._settings.capture.model_copy(update={"region": region})
        self._update_settings(self._settings.model_copy(update={"capture": capture}))
        self._start_capture(region)

    # -------------------------------------------------------------- Internos
    def _connect_tray(self) -> None:
        self.tray.select_region_requested.connect(lambda: self.handle_action("select_region"))
        self.tray.toggle_overlay_requested.connect(lambda: self.handle_action("toggle_overlay"))
        self.tray.display_choice_selected.connect(self.set_display_choice)
        self.tray.configure_hotkeys_requested.connect(self.configure_hotkeys)
        self.tray.diagnostics_toggled.connect(lambda on: self.set_diagnostics(enabled=bool(on)))
        self.tray.ocr_choice_selected.connect(self.set_ocr_choice)
        self.tray.furigana_toggled.connect(lambda on: self.set_furigana_filter(enabled=bool(on)))
        self.tray.match_colors_toggled.connect(
            lambda on: self.set_match_text_colors(enabled=bool(on))
        )
        self.tray.quit_requested.connect(self.request_quit)

    def _register_hotkeys(self) -> None:
        errors = self.hotkeys.register_all(self._settings.hotkeys.as_actions())
        if errors and self.hotkeys.supported:
            lines = [f"{ACTION_LABELS.get(a, a)}: {e}" for a, e in errors.items()]
            self.tray.notify("Algunos atajos no se registraron", "\n".join(lines))

    def _update_settings(self, settings: AppSettings) -> None:
        self._settings = settings
        self.overlay.set_settings(settings.overlay)
        self.tray.apply_settings(settings)
        self._save()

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
    def _start_capture(self, region: Region) -> None:
        capture: CaptureSettings = self._settings.capture
        configured = self._backend_override or capture.backend
        backend = choose_backend(configured, region, self._primary_physical_region())
        self.overlay.set_region(region)
        self._last_result = None
        self._render()

        worker = self._capture
        if worker is not None and worker.is_alive() and backend == self._capture_backend:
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
        factory = self._ocr_factory
        self._ocr = OcrWorker(lambda: factory(ocr_settings), frames, results, ocr_settings)
        self._bridge = SlotBridge(results, "ocr-bridge", self)
        self._bridge.item_ready.connect(self._on_ocr_result)
        self._ocr_failure_reported = False
        self._ocr.start()
        self._bridge.start()

    def _stop_ocr(self) -> None:
        if self._ocr is not None:
            self._ocr.stop()
            self._ocr = None
        if self._bridge is not None:
            self._bridge.stop()
            self._bridge.deleteLater()
            self._bridge = None

    def _stop_pipeline(self) -> None:
        if self._capture is not None:
            self._capture.stop()
            self._capture = None
        self._stop_ocr()
        self._frames = None
        self._capture_backend = None

    def _on_ocr_result(self, item: object) -> None:
        capture = self._capture
        if not isinstance(item, OcrResult) or capture is None:
            return
        # Un resultado de la región anterior puede llegar justo tras cambiarla.
        if item.region != capture.region:
            return
        self._last_result = item
        self._render()

    # ------------------------------------------------------------------ Vista
    def _render(self) -> None:
        blocks: list[OverlayBlock] = []
        result = self._last_result
        if result is not None:
            blocks.extend(
                OverlayBlock(text=block.text, anchor=block.box, colors=block.colors)
                for block in result.blocks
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
            f"p95 {stats.grab_latency.p95_ms:.1f} ms · errores {stats.errors}"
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
        return "\n".join(parts)


def _default_backend_factory(name: CaptureBackendName) -> CaptureBackend:
    return create_capture_backend(name)
