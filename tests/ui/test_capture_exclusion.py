"""Pruebas del filtro que excluye de la captura las ventanas propias."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from overlay_translator.ui.capture_exclusion import CaptureExclusionFilter

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot


def test_every_shown_window_is_excluded(qtbot: QtBot) -> None:
    excluded: list[int] = []

    def record(hwnd: int) -> bool:
        excluded.append(hwnd)
        return True

    exclusion = CaptureExclusionFilter(record)
    app = QApplication.instance()
    assert app is not None
    app.installEventFilter(exclusion)
    try:
        window = QWidget()
        qtbot.addWidget(window)
        QVBoxLayout(window).addWidget(QLabel("hola"))
        window.show()
        qtbot.waitExposed(window)
        assert excluded == [int(window.winId())], "solo la ventana, no sus hijos"

        window.hide()
        window.show()
        assert excluded.count(int(window.winId())) == 2, "se vuelve a aplicar al reaparecer"
    finally:
        app.removeEventFilter(exclusion)
