"""Pruebas de la configuración del registro."""

from __future__ import annotations

import io
import logging
import sys
import threading
from typing import TYPE_CHECKING

from overlay_translator.utils import log
from overlay_translator.utils.log import configure_logging, install_exception_hooks

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_log_file_receives_records(tmp_path: Path) -> None:
    target = tmp_path / "logs" / "app.log"
    configure_logging("INFO", target)
    logging.getLogger("overlay_translator.prueba").info("hola archivo")
    for handler in logging.getLogger().handlers:
        handler.flush()
    content = target.read_text(encoding="utf-8")
    assert "hola archivo" in content
    assert "MainThread" in content


def test_unwritable_log_file_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    console = io.StringIO()
    monkeypatch.setattr(sys, "stderr", console)
    blocker = tmp_path / "archivo"
    blocker.write_text("no es una carpeta", encoding="utf-8")
    configure_logging("INFO", blocker / "app.log")
    assert "No se pudo abrir el registro" in console.getvalue()


def test_without_console_or_file_nothing_breaks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stderr", None)
    configure_logging("INFO")
    handlers = logging.getLogger().handlers
    assert len(handlers) == 1
    assert isinstance(handlers[0], logging.NullHandler)
    logging.getLogger("overlay_translator").error("se descarta sin fallar")


def test_exception_hooks_log_uncaught_errors(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    install_exception_hooks()
    assert sys.excepthook is log._log_exception

    error = ValueError("sin capturar")
    with caplog.at_level(logging.CRITICAL, logger="overlay_translator.utils.log"):
        sys.excepthook(ValueError, error, None)
        thread = threading.Thread(target=lambda: None, name="Prueba")
        threading.excepthook(
            threading.ExceptHookArgs((RuntimeError, RuntimeError("x"), None, thread))
        )
    messages = [record.getMessage() for record in caplog.records]
    assert "Excepción no capturada" in messages
    assert "Excepción no capturada en el hilo Prueba" in messages
