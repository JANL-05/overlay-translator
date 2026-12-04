"""Pruebas del controlador con un backend de captura simulado."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from overlay_translator.config.secrets import SecretName
from overlay_translator.config.settings import (
    AppSettings,
    CaptureSettings,
    DisplayMode,
    GlossarySettings,
    OcrEngineName,
    OcrModelSize,
    OcrSettings,
    SettingsStore,
    SubtitlePosition,
    TranslationSettings,
    TranslatorName,
    UpdateSettings,
)
from overlay_translator.core.database import Database
from overlay_translator.core.glossary import GlossaryStore, GlossaryTerm
from overlay_translator.core.models import Region
from overlay_translator.core.updates import CHECK_INTERVAL_S, Release, UpdateCheckError
from overlay_translator.translators import TranslatorUnavailableError
from overlay_translator.ui.controller import AppController, choose_backend
from overlay_translator.ui.settings import SettingsDialog
from tests.fakes import FakeOcrEngine, FakeSecretStore, FakeTranslator, ScriptedBackend

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytestqt.qtbot import QtBot

    from overlay_translator.core.capture import CaptureBackend, CaptureBackendName
    from overlay_translator.ocr import OcrEngine
    from overlay_translator.translators import Translator
    from overlay_translator.translators.download import DownloadProgress

REGION = Region(0, 0, 64, 32)


class BackendRecorder:
    """Fábrica que crea backends simulados y anota qué nombre se pidió."""

    def __init__(self) -> None:
        self.requested: list[str] = []

    def __call__(self, name: CaptureBackendName) -> CaptureBackend:
        self.requested.append(name)
        # Alterna colores: cada captura es un cambio y se publica.
        return ScriptedBackend([1, 200] * 10_000)


@pytest.fixture
def store(tmp_path: Path) -> SettingsStore:
    store = SettingsStore(tmp_path / "settings.json")
    fast = CaptureSettings(target_fps=240, settle_time_s=0)
    store.save(AppSettings(capture=fast))
    return store


@pytest.fixture
def recorder() -> BackendRecorder:
    return BackendRecorder()


class OcrRecorder:
    """Fábrica de motores OCR simulados que anota los ajustes recibidos."""

    def __init__(self) -> None:
        self.requested: list[OcrSettings] = []
        self.languages: list[str] = []

    def __call__(self, settings: OcrSettings, language: str) -> OcrEngine:
        self.requested.append(settings)
        self.languages.append(language)
        return FakeOcrEngine()


@pytest.fixture
def ocr_recorder() -> OcrRecorder:
    return OcrRecorder()


class TranslatorRecorder:
    """Fábrica de motores de traducción simulados que anota los ajustes recibidos."""

    def __init__(self) -> None:
        self.requested: list[TranslationSettings] = []

    def __call__(
        self, settings: TranslationSettings, _progress: DownloadProgress
    ) -> Translator | None:
        self.requested.append(settings)
        if settings.engine is TranslatorName.OFF:
            return None
        return FakeTranslator()


@pytest.fixture
def translator_recorder() -> TranslatorRecorder:
    return TranslatorRecorder()


def _no_release() -> Release:
    msg = "sin red en los tests"
    raise UpdateCheckError(msg)


def make_controller(
    store: SettingsStore,
    recorder: BackendRecorder,
    ocr: OcrRecorder | None = None,
    translator: TranslatorRecorder | None = None,
    **kwargs: object,
) -> AppController:
    kwargs.setdefault("secrets", FakeSecretStore())
    kwargs.setdefault("ocr_factory", ocr or OcrRecorder())
    kwargs.setdefault("translator_factory", translator or TranslatorRecorder())
    kwargs.setdefault("database", Database(None))
    kwargs.setdefault("release_fetcher", _no_release)
    # Con el reloj en 0 nunca «toca» comprobar: ningún test lanza hilos de red sin pedirlo.
    kwargs.setdefault("clock", lambda: 0.0)
    return AppController(store, backend_factory=recorder, **kwargs)  # type: ignore[arg-type]


@pytest.fixture
def controller(
    qtbot: QtBot,
    store: SettingsStore,
    recorder: BackendRecorder,
    ocr_recorder: OcrRecorder,
    translator_recorder: TranslatorRecorder,
) -> Iterator[AppController]:
    del qtbot
    ctrl = make_controller(store, recorder, ocr_recorder, translator_recorder)
    ctrl.start()
    yield ctrl
    ctrl.shutdown()


PRIMARY = Region(0, 0, 1920, 1080)


@pytest.mark.parametrize(
    ("configured", "region", "primary", "expected"),
    [
        ("auto", Region(10, 10, 100, 100), PRIMARY, "auto"),
        ("auto", Region(2000, 10, 100, 100), PRIMARY, "mss"),
        ("dxgi", Region(2000, 10, 100, 100), PRIMARY, "dxgi"),
        ("auto", Region(2000, 10, 100, 100), None, "auto"),
    ],
)
def test_choose_backend(
    configured: CaptureBackendName, region: Region, primary: Region | None, expected: str
) -> None:
    assert choose_backend(configured, region, primary) == expected


def test_no_capture_without_region(controller: AppController) -> None:
    assert controller.worker is None
    assert controller.diagnostics_text() is None


def test_set_region_runs_capture_and_ocr(
    qtbot: QtBot, controller: AppController, store: SettingsStore
) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(lambda: controller.last_result is not None, timeout=3000)
    assert store.load().capture.region == REGION
    result = controller.last_result
    assert result is not None
    assert result.region == REGION
    assert result.text.startswith("テキスト")
    shown = [layout.text for layout in controller.overlay.layouts]
    assert any("テキスト" in text for text in shown)
    text = controller.diagnostics_text()
    assert text is not None
    assert "scripted" in text
    assert "64x32" in text
    assert "Enviadas al OCR" in text
    assert "fake-ocr" in text


def test_new_region_reuses_worker(qtbot: QtBot, controller: AppController) -> None:
    controller.set_region(REGION)
    worker = controller.worker
    controller.set_region(Region(0, 0, 32, 32))
    assert controller.worker is worker
    assert worker is not None
    qtbot.waitUntil(lambda: worker.region == Region(0, 0, 32, 32), timeout=1000)


def test_backend_override_wins(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    del qtbot
    ctrl = make_controller(store, recorder, backend_override="mss")
    try:
        ctrl.set_region(REGION)
        worker = ctrl.worker
        assert worker is not None
        assert worker.wait_ready(2.0)
        assert recorder.requested == ["mss"]
    finally:
        ctrl.shutdown()


def test_saved_region_resumes_on_start(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    del qtbot
    settings = store.load()
    store.save(
        settings.model_copy(
            update={"capture": settings.capture.model_copy(update={"region": REGION})}
        )
    )
    ctrl = make_controller(store, recorder)
    try:
        ctrl.start()
        assert ctrl.worker is not None
        assert ctrl.worker.region == REGION
    finally:
        ctrl.shutdown()


def test_shutdown_stops_capture(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    del qtbot
    ctrl = make_controller(store, recorder)
    ctrl.start()
    ctrl.set_region(REGION)
    worker, ocr = ctrl.worker, ctrl.ocr_worker
    assert worker is not None
    assert ocr is not None
    ctrl.shutdown()
    assert not worker.is_alive()
    assert not ocr.is_alive()
    assert ctrl.worker is None
    assert ctrl.ocr_worker is None


def test_toggle_overlay(controller: AppController) -> None:
    states = [(controller.overlay.enabled, controller.tray.toggle_action.isChecked())]
    for _ in range(2):
        controller.handle_action("toggle_overlay")
        states.append((controller.overlay.enabled, controller.tray.toggle_action.isChecked()))
    assert states == [(True, True), (False, False), (True, True)]


def test_display_choice_is_saved(controller: AppController, store: SettingsStore) -> None:
    controller.set_display_choice("inline")
    assert store.load().overlay.display_mode is DisplayMode.INLINE
    controller.set_display_choice("subtitle_above")
    overlay = store.load().overlay
    assert overlay.display_mode is DisplayMode.SUBTITLE
    assert overlay.subtitle_position is SubtitlePosition.ABOVE
    assert controller.overlay.settings == overlay


def test_diagnostics_off_keeps_ocr_text(qtbot: QtBot, controller: AppController) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(lambda: controller.last_result is not None, timeout=3000)
    controller.set_diagnostics(enabled=False)
    shown = "\n".join(layout.text for layout in controller.overlay.layouts)
    assert "テキスト" in shown
    assert "Captura" not in shown
    assert controller.settings.overlay.show_diagnostics is False


def test_ocr_choice_restarts_only_ocr(
    qtbot: QtBot, controller: AppController, store: SettingsStore, ocr_recorder: OcrRecorder
) -> None:
    controller.set_region(REGION)
    capture, ocr = controller.worker, controller.ocr_worker
    assert ocr is not None
    assert ocr.wait_ready(2.0)
    controller.set_ocr_choice("rapidocr_medium")
    assert controller.worker is capture
    assert controller.ocr_worker is not ocr
    new_ocr = controller.ocr_worker
    assert new_ocr is not None
    assert new_ocr.wait_ready(2.0)
    assert ocr_recorder.requested[-1].model is OcrModelSize.MEDIUM
    assert store.load().ocr.model is OcrModelSize.MEDIUM
    controller.set_ocr_choice("windows")
    assert store.load().ocr.engine is OcrEngineName.WINDOWS
    qtbot.waitUntil(
        lambda: ocr_recorder.requested[-1].engine is OcrEngineName.WINDOWS, timeout=2000
    )


def test_match_colors_toggle_is_saved(controller: AppController, store: SettingsStore) -> None:
    assert controller.tray.match_colors_action.isChecked()
    controller.set_match_text_colors(enabled=False)
    assert store.load().overlay.match_text_colors is False
    assert not controller.tray.match_colors_action.isChecked()
    assert controller.overlay.settings.match_text_colors is False


def test_furigana_toggle_is_saved(controller: AppController, store: SettingsStore) -> None:
    controller.set_furigana_filter(enabled=False)
    assert store.load().ocr.filter_furigana is False
    assert not controller.tray.furigana_action.isChecked()


def test_ocr_failure_is_shown_in_diagnostics(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    del qtbot

    def broken(_settings: OcrSettings, _language: str) -> OcrEngine:
        from overlay_translator.ocr import OcrEngineUnavailableError  # noqa: PLC0415

        msg = "falta el idioma"
        raise OcrEngineUnavailableError(msg)

    ctrl = make_controller(store, recorder, ocr_factory=broken)
    try:
        ctrl.set_region(REGION)
        ocr = ctrl.ocr_worker
        assert ocr is not None
        assert ocr.wait_ready(2.0)
        text = ctrl.diagnostics_text()
        assert text is not None
        assert "OCR no disponible: falta el idioma" in text
    finally:
        ctrl.shutdown()


def test_settings_saves_new_hotkey(
    controller: AppController, store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_exec(dialog: SettingsDialog) -> int:
        assert dialog.current_tab() == "hotkeys"
        dialog.hotkeys.set_binding("select_region", "Ctrl+Shift+S")
        dialog.accept()
        return int(SettingsDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    controller.open_settings("hotkeys")
    assert store.load().hotkeys.select_region == "Ctrl+Shift+S"
    assert "Ctrl+Shift+S" in controller.tray.select_action.text()


def test_settings_cancel_keeps_settings(
    controller: AppController, store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = store.load()
    monkeypatch.setattr(
        SettingsDialog, "exec", lambda _dialog: int(SettingsDialog.DialogCode.Rejected.value)
    )
    controller.open_settings()
    assert store.load() == before


def test_style_change_keeps_pipeline_running(
    qtbot: QtBot, controller: AppController, monkeypatch: pytest.MonkeyPatch
) -> None:
    del qtbot
    controller.set_region(REGION)
    capture, ocr, translation = (
        controller.worker,
        controller.ocr_worker,
        controller.translation_worker,
    )

    def fake_exec(dialog: SettingsDialog) -> int:
        dialog.appearance.size_spin.setValue(31)
        dialog.accept()
        return int(SettingsDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    controller.open_settings()
    assert controller.settings.overlay.font_size_px == 31
    assert controller.settings.capture.region == REGION
    assert controller.worker is capture
    assert controller.ocr_worker is ocr
    assert controller.translation_worker is translation


def test_capture_change_restarts_whole_pipeline(
    qtbot: QtBot,
    controller: AppController,
    recorder: BackendRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del qtbot
    controller.set_region(REGION)
    capture = controller.worker

    def fake_exec(dialog: SettingsDialog) -> int:
        page = dialog.performance
        page.backend_combo.setCurrentIndex(page.backend_combo.findData("mss"))
        dialog.accept()
        return int(SettingsDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    controller.open_settings("performance")
    assert controller.worker is not capture
    assert controller.worker is not None
    assert recorder.requested[-1] == "mss"


def test_ocr_change_keeps_capture(
    qtbot: QtBot,
    controller: AppController,
    ocr_recorder: OcrRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del qtbot
    controller.set_region(REGION)
    capture, ocr = controller.worker, controller.ocr_worker

    def fake_exec(dialog: SettingsDialog) -> int:
        dialog.ocr.score_spin.setValue(0.9)
        dialog.accept()
        return int(SettingsDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    controller.open_settings("ocr")
    assert controller.worker is capture
    assert controller.ocr_worker is not ocr
    worker = controller.ocr_worker
    assert worker is not None
    assert worker.wait_ready(2.0)
    assert ocr_recorder.requested[-1].min_score == pytest.approx(0.9)


def test_clear_cache_from_settings(
    controller: AppController, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller.cache.put("deepl:es", "猫", "gato")
    assert controller.cache.disk_size() == 1

    def fake_exec(dialog: SettingsDialog) -> int:
        dialog.performance.clear_button.click()
        assert "0" in dialog.performance.disk_label.text()
        return int(SettingsDialog.DialogCode.Rejected.value)

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    controller.open_settings("performance")
    assert controller.cache.disk_size() == 0
    assert controller.cache.get("deepl:es", "猫") is None


def test_unknown_action_is_ignored(controller: AppController) -> None:
    controller.handle_action("does_not_exist")


def test_overlay_shows_translation(qtbot: QtBot, controller: AppController) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(
        lambda: controller.last_translation is not None and controller.last_translation.complete,
        timeout=3000,
    )
    qtbot.waitUntil(
        lambda: any(
            layout.text.startswith("[es] テキスト") for layout in controller.overlay.layouts
        ),
        timeout=3000,
    )
    text = controller.diagnostics_text()
    assert text is not None
    assert "Traducción Fake" in text


def test_translations_go_to_history_window(qtbot: QtBot, controller: AppController) -> None:
    controller.handle_action("show_history")
    window = controller.history_window
    assert window is not None
    assert window.isVisible()
    controller.set_region(REGION)
    qtbot.waitUntil(lambda: controller.history.count() > 0, timeout=3000)
    qtbot.waitUntil(lambda: window.model.rowCount() > 0, timeout=3000)
    entry = window.model.entries[-1]
    assert entry.translation.startswith("[es] ")
    assert entry.engine == "Fake"


def test_history_window_is_reused(controller: AppController) -> None:
    controller.show_history()
    first = controller.history_window
    controller.tray.history_action.trigger()
    assert controller.history_window is first


def test_glossary_applies_and_retranslates(qtbot: QtBot, controller: AppController) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(
        lambda: controller.last_translation is not None and controller.last_translation.complete,
        timeout=3000,
    )
    controller.glossaries.create("Juego")
    controller.glossaries.set_term("Juego", GlossaryTerm("テキスト", "TEXTO"))

    controller.set_active_glossary("Juego")

    assert controller.settings.glossary.active == "Juego"
    assert controller.main_window.glossary_combo.currentData() == "Juego"
    qtbot.waitUntil(
        lambda: any(layout.text.startswith("[es] TEXTO") for layout in controller.overlay.layouts),
        timeout=3000,
    )

    controller.set_active_glossary("Falta")
    assert controller.settings.glossary.active == ""
    assert controller.glossaries.active_name == ""


def test_glossary_window_and_history_shortcut(
    controller: AppController, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller.tray.glossary_action.trigger()
    window = controller.glossary_window
    assert window is not None
    assert window.isVisible()
    requested: list[tuple[str, str]] = []

    def fake_add(source: str, target: str, *, parent: object = None) -> bool:
        del parent
        requested.append((source, target))
        return True

    monkeypatch.setattr(window, "add_dialog", fake_add)

    controller.show_history()
    history = controller.history_window
    assert history is not None
    history.add_to_glossary_requested.emit("猫", "Gato")

    assert requested == [("猫", "Gato")]


def test_glossary_window_changes_update_main_window(controller: AppController) -> None:
    controller.show_glossary()
    window = controller.glossary_window
    assert window is not None

    window.save_term("Juego", GlossaryTerm("猫", "Gato"))

    assert controller.settings.glossary.active == "Juego"
    combo = controller.main_window.glossary_combo
    assert [combo.itemData(i) for i in range(combo.count())] == ["", "Juego"]
    assert window.active_check.isChecked()
    # La ventana recibe el historial: las sugerencias están disponibles.
    assert window.suggest_button.isEnabled()


def test_saved_glossary_is_restored(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    del qtbot
    database = Database(None)
    GlossaryStore(database).create("Juego")
    settings = store.load()
    store.save(settings.model_copy(update={"glossary": GlossarySettings(active="Juego")}))
    ctrl = make_controller(store, recorder, database=database)
    assert ctrl.glossaries.active_name == "Juego"
    ctrl.shutdown()

    missing = make_controller(store, recorder, database=Database(None))
    assert missing.settings.glossary.active == ""
    missing.shutdown()


def test_unusable_database_falls_back_to_memory(
    qtbot: QtBot,
    tmp_path: Path,
    store: SettingsStore,
    recorder: BackendRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del qtbot
    blocker = tmp_path / "archivo"
    blocker.write_text("no es una carpeta")
    monkeypatch.setattr(
        "overlay_translator.ui.controller.default_database_path",
        lambda: blocker / "data.sqlite3",
    )
    notices: list[str] = []
    ctrl = make_controller(store, recorder, database=None)
    monkeypatch.setattr(ctrl.tray, "notify", lambda title, _message: notices.append(title))
    try:
        ctrl.start()
        assert "El historial no se guardará" in notices
        ctrl.cache.put("k", "猫", "gato")
        assert ctrl.cache.disk_size() == 1
    finally:
        ctrl.shutdown()


def test_translator_choice_restarts_only_translation(
    qtbot: QtBot,
    controller: AppController,
    store: SettingsStore,
    translator_recorder: TranslatorRecorder,
) -> None:
    controller.set_region(REGION)
    capture, ocr, translation = (
        controller.worker,
        controller.ocr_worker,
        controller.translation_worker,
    )
    assert translation is not None
    assert translation.wait_ready(2.0)

    controller.set_translator("off")

    assert controller.worker is capture
    assert controller.ocr_worker is ocr
    assert controller.translation_worker is not translation
    assert store.load().translation.engine is TranslatorName.OFF
    assert controller.tray._translation_actions[TranslatorName.OFF].isChecked()
    qtbot.waitUntil(
        lambda: translator_recorder.requested[-1].engine is TranslatorName.OFF, timeout=2000
    )
    qtbot.waitUntil(
        lambda: any(layout.text.startswith("テキスト") for layout in controller.overlay.layouts),
        timeout=3000,
    )
    text = controller.diagnostics_text()
    assert text is not None
    assert "solo texto original" in text


def test_unknown_translator_is_ignored(controller: AppController, store: SettingsStore) -> None:
    controller.set_translator("babelfish")
    assert store.load().translation.engine is TranslatorName.DEEPL


def test_translation_failure_is_notified_once(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_settings: TranslationSettings, _progress: DownloadProgress) -> Translator:
        msg = "DeepL: falta la clave de API"
        raise TranslatorUnavailableError(msg)

    ctrl = make_controller(store, recorder, translator_factory=broken)
    notes: list[str] = []
    monkeypatch.setattr(ctrl.tray, "notify", lambda title, _message: notes.append(title))
    try:
        ctrl.set_region(REGION)
        qtbot.waitUntil(lambda: ctrl.last_result is not None, timeout=3000)
        ctrl._on_diagnostics_tick()
        ctrl._on_diagnostics_tick()
        assert notes == ["Traducción desactivada"]
        text = ctrl.diagnostics_text()
        assert text is not None
        assert "Traducción desactivada: DeepL: falta la clave de API" in text
        shown = [layout.text for layout in ctrl.overlay.layouts]
        assert any(t.startswith("テキスト") for t in shown)
    finally:
        ctrl.shutdown()


def test_settings_saves_translation_and_keys(
    qtbot: QtBot,
    store: SettingsStore,
    recorder: BackendRecorder,
    translator_recorder: TranslatorRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del qtbot
    secrets = FakeSecretStore({SecretName.GOOGLE: "vieja"})
    ctrl = make_controller(store, recorder, translator=translator_recorder, secrets=secrets)

    def fake_exec(dialog: SettingsDialog) -> int:
        assert dialog.current_tab() == "translation"
        page = dialog.translation
        page.target_combo.setCurrentIndex(page.target_combo.findData("en"))
        page.secret_field(SecretName.DEEPL).setText(" nueva:fx ")
        page.clear_secret(SecretName.GOOGLE)
        dialog.accept()
        return int(SettingsDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    try:
        ctrl.set_region(REGION)
        ctrl.tray.translation_settings_action.trigger()
        assert store.load().translation.target_language == "en"
        assert secrets.values == {SecretName.DEEPL: "nueva:fx"}
        assert ctrl.translation_worker is not None
        assert ctrl.translation_worker.wait_ready(2.0)
        assert translator_recorder.requested[-1].target_language == "en"
    finally:
        ctrl.shutdown()


def test_new_key_alone_restarts_translation(
    store: SettingsStore,
    recorder: BackendRecorder,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del qtbot
    secrets = FakeSecretStore()
    ctrl = make_controller(store, recorder, secrets=secrets)

    def fake_exec(dialog: SettingsDialog) -> int:
        dialog.translation.secret_field(SecretName.DEEPL).setText("k:fx")
        dialog.accept()
        return int(SettingsDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    try:
        ctrl.set_region(REGION)
        before = ctrl.translation_worker
        ctrl.open_settings("translation")
        assert ctrl.translation_worker is not before
        assert secrets.values[SecretName.DEEPL] == "k:fx"
    finally:
        ctrl.shutdown()


# ------------------------------------------------------------- Actualizaciones
NOW = 10 * CHECK_INTERVAL_S


def test_update_check_announces_newer_release(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(
        "overlay_translator.ui.controller.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()),
    )
    release = Release(
        (99, 0, 0), "https://github.com/JANL-05/overlay-translator/releases/tag/v99.0.0"
    )
    ctrl = make_controller(store, recorder, release_fetcher=lambda: release, clock=lambda: NOW)
    ctrl.start()
    try:
        qtbot.waitUntil(lambda: ctrl.available_update is not None, timeout=3000)
        assert ctrl.tray.update_action.isVisible()
        assert store.load().updates.last_check == NOW
        ctrl.tray.update_action.trigger()
        assert opened == [release.url]
    finally:
        ctrl.shutdown()


def test_update_check_respects_interval_and_toggle(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    del qtbot
    calls: list[int] = []

    def fetch() -> Release:
        calls.append(1)
        return Release((0, 0, 1), "u")

    store.save(AppSettings(updates=UpdateSettings(last_check=NOW - 60)))
    recent = make_controller(store, recorder, release_fetcher=fetch, clock=lambda: NOW)
    assert not recent.check_for_updates()
    store.save(AppSettings(updates=UpdateSettings(check=False)))
    disabled = make_controller(store, recorder, release_fetcher=fetch, clock=lambda: NOW)
    assert not disabled.check_for_updates()
    assert calls == []


def test_update_check_ignores_older_release_and_errors(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    ctrl = make_controller(
        store, recorder, release_fetcher=lambda: Release((0, 0, 1), "u"), clock=lambda: NOW
    )
    with qtbot.waitSignal(ctrl.update_checked, timeout=3000):
        assert ctrl.check_for_updates()
    assert ctrl.available_update is None
    assert not ctrl.tray.update_action.isVisible()
    assert store.load().updates.last_check == NOW

    failing = make_controller(store, recorder, clock=lambda: 2 * NOW)
    with qtbot.waitSignal(failing.update_checked, timeout=3000):
        assert failing.check_for_updates()
    assert store.load().updates.last_check == NOW, "un error no cuenta como comprobación"


def test_enabling_updates_in_settings_triggers_check(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    store.save(AppSettings(updates=UpdateSettings(check=False, last_check=0.0)))
    ctrl = make_controller(
        store, recorder, release_fetcher=lambda: Release((0, 0, 1), "u"), clock=lambda: NOW
    )
    with qtbot.waitSignal(ctrl.update_checked, timeout=3000):
        ctrl.apply_settings(ctrl.settings.model_copy(update={"updates": UpdateSettings()}))
    assert ctrl.settings.updates.check


# ------------------------------------------------------------ Ventana principal
def test_start_shows_main_window_unless_minimized(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> None:
    shown = make_controller(store, recorder)
    shown.start()
    hidden = make_controller(store, recorder)
    hidden.start(show_window=False)
    try:
        qtbot.waitUntil(shown.main_window.isVisible, timeout=1000)
        assert not hidden.main_window.isVisible()
    finally:
        shown.shutdown()
        hidden.shutdown()


def test_main_window_controls_change_settings(
    qtbot: QtBot, controller: AppController, store: SettingsStore
) -> None:
    window = controller.main_window
    window.display_combo.activated.emit(window.display_combo.findData("inline"))
    assert store.load().overlay.display_mode is DisplayMode.INLINE
    assert controller.tray._display_actions["inline"].isChecked()

    controller.set_display_choice("subtitle_above")
    assert window.display_combo.currentData() == "subtitle_above", "bandeja → ventana"

    window.overlay_check.click()
    assert not controller.overlay.enabled
    assert not controller.tray.toggle_action.isChecked()
    del qtbot


def test_select_region_minimizes_main_window(qtbot: QtBot, controller: AppController) -> None:
    controller.show_main_window()
    qtbot.waitUntil(controller.main_window.isVisible, timeout=1000)
    controller.main_window.select_button.click()
    assert controller.main_window.isMinimized()
    controller.selector.cancel()


def test_region_is_shown_in_main_window(
    qtbot: QtBot, controller: AppController, store: SettingsStore
) -> None:
    del qtbot
    controller.set_region(REGION)
    assert f"{REGION.width} x {REGION.height}" in controller.main_window.status_label.text()
    assert store.load().capture.region == REGION


def test_closing_main_window_keeps_app_in_tray(
    qtbot: QtBot, controller: AppController, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "overlay_translator.ui.main_window.QSystemTrayIcon.isSystemTrayAvailable",
        staticmethod(lambda: True),
    )
    notes: list[str] = []
    monkeypatch.setattr(controller.tray, "notify", lambda title, *_a, **_k: notes.append(title))
    controller.show_main_window()
    qtbot.waitUntil(controller.main_window.isVisible, timeout=1000)
    controller.main_window.close()
    controller.show_main_window()
    controller.main_window.close()
    assert not controller.main_window.isVisible()
    assert notes == ["Overlay Translator sigue activo"], "el aviso sale una sola vez"
    controller.tray.show_window_requested.emit()
    assert controller.main_window.isVisible()


def test_game_language_restarts_ocr_and_updates_windows(
    qtbot: QtBot, controller: AppController, ocr_recorder: OcrRecorder, store: SettingsStore
) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(lambda: controller.last_result is not None, timeout=3000)
    controller.show_glossary()
    window = controller.glossary_window
    assert window is not None
    assert ocr_recorder.languages == ["ja"]

    controller.main_window.source_language_selected.emit("en")

    qtbot.waitUntil(lambda: ocr_recorder.languages == ["ja", "en"], timeout=3000)
    translation = store.load().translation
    assert (translation.source_language, translation.target_language) == ("en", "es")
    assert controller.main_window.source_combo.currentData() == "en"
    assert window.source_language == "en"

    controller.set_source_language("fr")
    controller.set_source_language("en")
    assert controller.settings.translation.source_language == "en"
    assert ocr_recorder.languages == ["ja", "en"]


def test_settings_dialog_language_change_restarts_ocr(
    qtbot: QtBot, controller: AppController, ocr_recorder: OcrRecorder
) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(lambda: controller.last_result is not None, timeout=3000)
    settings = controller.settings
    english = settings.model_copy(update={"translation": settings.translation.with_source("en")})

    controller.apply_settings(english)

    qtbot.waitUntil(lambda: ocr_recorder.languages[-1:] == ["en"], timeout=3000)
