"""Pruebas del canal que activa la instancia en marcha."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from overlay_translator.ui.activation import (
    SERVER_PREFIX,
    ActivationServer,
    request_activation,
    server_name,
)

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot


def test_server_name_is_per_user_and_safe() -> None:
    name = server_name("Joaquín Pérez")
    assert name.startswith(SERVER_PREFIX)
    assert " " not in name
    assert name == server_name("Joaquín Pérez")
    assert name != server_name("otra persona")


def test_second_launch_activates_first(qtbot: QtBot) -> None:
    name = f"{SERVER_PREFIX}-test-{uuid.uuid4().hex}"
    server = ActivationServer(name)
    assert server.listen()
    try:
        with qtbot.waitSignal(server.activation_requested, timeout=3000):
            assert request_activation(name)
    finally:
        server.close()
    assert not server.listening


def test_activation_without_server_fails_fast() -> None:
    assert not request_activation(f"{SERVER_PREFIX}-nadie-{uuid.uuid4().hex}", timeout_ms=200)
