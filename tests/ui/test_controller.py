"""Pruebas del controlador con un backend de captura simulado."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from overlay_translator.config.settings import (
    AppSettings,
    CaptureSettings,
    DisplayMode,
    OcrEngineName,
    OcrModelSize,
    OcrSettings,
    SettingsStore,
    SubtitlePosition,
)
from overlay_translator.core.models import Region
from overlay_translator.ui.controller import AppController, choose_backend
from overlay_translator.ui.hotkey_dialog import HotkeyDialog
from tests.fakes import FakeOcrEngine, ScriptedBackend

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytestqt.qtbot import QtBot

    from overlay_translator.core.capture import CaptureBackend, CaptureBackendName
    from overlay_translator.ocr import OcrEngine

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

    def __call__(self, settings: OcrSettings) -> OcrEngine:
        self.requested.append(settings)
        return FakeOcrEngine()


@pytest.fixture
def ocr_recorder() -> OcrRecorder:
    return OcrRecorder()


def make_controller(
    store: SettingsStore,
    recorder: BackendRecorder,
    ocr: OcrRecorder | None = None,
    **kwargs: object,
) -> AppController:
    return AppController(
        store,
        backend_factory=recorder,
        ocr_factory=ocr or OcrRecorder(),
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.fixture
def controller(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder, ocr_recorder: OcrRecorder
) -> Iterator[AppController]:
    del qtbot
    ctrl = make_controller(store, recorder, ocr_recorder)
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

    def broken(_settings: OcrSettings) -> OcrEngine:
        from overlay_translator.ocr import OcrEngineUnavailableError  # noqa: PLC0415

        msg = "falta el idioma"
        raise OcrEngineUnavailableError(msg)

    ctrl = AppController(store, backend_factory=recorder, ocr_factory=broken)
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


def test_configure_hotkeys_saves_new_binding(
    controller: AppController, store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_exec(dialog: HotkeyDialog) -> int:
        dialog.set_binding("select_region", "Ctrl+Shift+S")
        dialog.accept()
        return int(HotkeyDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(HotkeyDialog, "exec", fake_exec)
    controller.configure_hotkeys()
    assert store.load().hotkeys.select_region == "Ctrl+Shift+S"
    assert "Ctrl+Shift+S" in controller.tray.select_action.text()


def test_configure_hotkeys_cancel_keeps_settings(
    controller: AppController, store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        HotkeyDialog, "exec", lambda _dialog: int(HotkeyDialog.DialogCode.Rejected.value)
    )
    controller.configure_hotkeys()
    assert store.load().hotkeys == AppSettings().hotkeys


def test_unknown_action_is_ignored(controller: AppController) -> None:
    controller.handle_action("does_not_exist")
