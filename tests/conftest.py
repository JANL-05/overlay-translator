"""Configuración compartida de pytest."""

from __future__ import annotations

import os
import sys

import pytest

# Las pruebas de interfaz usan el backend "offscreen" de Qt: no abren ventanas
# reales, funcionan en CI sin escritorio y no roban el foco mientras se desarrolla.
# Debe fijarse antes de que se cree la QApplication (lo hace pytest-qt).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Omite las pruebas ``hardware`` en CI y fuera de Windows.

    Los runners de GitHub no tienen una pantalla con GPU real, así que esas pruebas
    solo tienen sentido en el PC de desarrollo.
    """
    del config
    reason: str | None = None
    is_windows = sys.platform.startswith("win")
    if os.environ.get("CI"):
        reason = "requiere pantalla real (omitida en CI)"
    elif not is_windows:
        reason = "requiere Windows"
    if reason is None:
        return
    skip = pytest.mark.skip(reason=reason)
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)
