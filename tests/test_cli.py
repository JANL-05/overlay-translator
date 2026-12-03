"""Pruebas del punto de entrada de línea de comandos."""

from __future__ import annotations

import logging
import sys
import threading
import tomllib
from pathlib import Path

import pytest

import overlay_translator
from overlay_translator.__main__ import main
from overlay_translator.app import GuiOptions
from overlay_translator.config.paths import app_paths

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class FakeGui:
    """Sustituye el arranque de Qt y recuerda las opciones recibidas."""

    def __init__(self, exit_code: int = 0) -> None:
        self.exit_code = exit_code
        self.options: list[GuiOptions] = []

    def __call__(self, options: GuiOptions) -> int:
        self.options.append(options)
        return self.exit_code


def test_version_is_semver() -> None:
    parts = overlay_translator.__version__.split(".")
    assert len(parts) == 3
    assert all(part.isdigit() for part in parts)


def test_version_matches_changelog() -> None:
    changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{overlay_translator.__version__}]" in changelog


def test_pyproject_reads_version_from_package() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as fh:
        pyproject = tomllib.load(fh)
    assert "version" in pyproject["project"]["dynamic"]


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert overlay_translator.__version__ in capsys.readouterr().out


def test_main_returns_zero_and_logs_startup(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--log-level", "INFO"], run_gui=FakeGui()) == 0
    stderr = capsys.readouterr().err
    assert f"overlay-translator {overlay_translator.__version__}" in stderr
    assert "MainThread" in stderr


def test_log_level_is_applied() -> None:
    main(["--log-level", "WARNING"], run_gui=FakeGui())
    assert logging.getLogger().level == logging.WARNING


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--log-level", "VERBOSE"])
    assert exc_info.value.code == 2


def test_gui_receives_options(tmp_path: Path) -> None:
    gui = FakeGui(exit_code=3)
    settings = tmp_path / "s.json"
    code = main(["--settings", str(settings), "--capture-backend", "mss"], run_gui=gui)
    assert code == 3
    assert gui.options == [GuiOptions(settings_path=settings, capture_backend="mss")]


def test_gui_defaults_to_user_settings() -> None:
    gui = FakeGui()
    main([], run_gui=gui)
    assert gui.options == [GuiOptions()]


def test_minimized_flag_reaches_gui() -> None:
    gui = FakeGui()
    main(["--minimized"], run_gui=gui)
    assert gui.options == [GuiOptions(minimized=True)]


def test_invalid_capture_backend_is_rejected() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--capture-backend", "opengl"], run_gui=FakeGui())
    assert exc_info.value.code == 2


def test_noisy_third_party_loggers_are_capped() -> None:
    main(["--log-level", "DEBUG"], run_gui=FakeGui())
    assert logging.getLogger("comtypes").getEffectiveLevel() == logging.WARNING
    assert logging.getLogger("comtypes._post_coinit.unknwn").isEnabledFor(logging.DEBUG) is False
    assert logging.getLogger("dxcam").getEffectiveLevel() == logging.WARNING
    assert logging.getLogger("overlay_translator").isEnabledFor(logging.DEBUG)


def test_smoke_test_flag_skips_gui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Path] = []

    def fake_smoke(path: Path) -> int:
        calls.append(path)
        return 1

    monkeypatch.setattr("overlay_translator.diagnostics.run_smoke_test", fake_smoke)
    gui = FakeGui()
    report = tmp_path / "smoke.json"
    assert main(["--smoke-test", str(report)], run_gui=gui) == 1
    assert calls == [report]
    assert gui.options == []


def test_frozen_exe_logs_to_file_without_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = tmp_path / "OverlayTranslator.exe"
    exe.write_bytes(b"")
    (tmp_path / "portable.txt").write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    app_paths.cache_clear()
    try:
        assert main([], run_gui=FakeGui()) == 0
        assert sys.stdout is not None
        for handler in logging.getLogger().handlers:
            handler.flush()
        log_file = tmp_path / "data" / "logs" / "overlay-translator.log"
        assert overlay_translator.__version__ in log_file.read_text(encoding="utf-8")
    finally:
        app_paths.cache_clear()
        logging.getLogger().handlers.clear()
