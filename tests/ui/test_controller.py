"""Pruebas del controlador con un backend de captura simulado."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from overlay_translator.config.settings import (
    AppSettings,
    CaptureSettings,
    DisplayMode,
    SettingsStore,
    SubtitlePosition,
)
from overlay_translator.core.models import Region
from overlay_translator.ui.controller import AppController, choose_backend
from overlay_translator.ui.hotkey_dialog import HotkeyDialog
from tests.fakes import ScriptedBackend

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytestqt.qtbot import QtBot

    from overlay_translator.core.capture import CaptureBackend, CaptureBackendName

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


@pytest.fixture
def controller(
    qtbot: QtBot, store: SettingsStore, recorder: BackendRecorder
) -> Iterator[AppController]:
    del qtbot
    ctrl = AppController(store, backend_factory=recorder)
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


def test_set_region_starts_capture_and_persists(
    qtbot: QtBot, controller: AppController, store: SettingsStore
) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(lambda: controller.frames_received >= 2, timeout=3000)
    assert store.load().capture.region == REGION
    text = controller.diagnostics_text()
    assert text is not None
    assert "scripted" in text
    assert "64x32" in text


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
    ctrl = AppController(store, backend_factory=recorder, backend_override="mss")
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
    ctrl = AppController(store, backend_factory=recorder)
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
    ctrl = AppController(store, backend_factory=recorder)
    ctrl.start()
    ctrl.set_region(REGION)
    worker = ctrl.worker
    assert worker is not None
    ctrl.shutdown()
    assert not worker.is_alive()
    assert ctrl.worker is None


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


def test_diagnostics_off_clears_overlay(qtbot: QtBot, controller: AppController) -> None:
    controller.set_region(REGION)
    qtbot.waitUntil(lambda: bool(controller.overlay.layouts), timeout=3000)
    controller.set_diagnostics(enabled=False)
    assert not controller.overlay.layouts
    assert controller.settings.overlay.show_diagnostics is False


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
