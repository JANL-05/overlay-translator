"""Utilidades comunes de las pruebas de motores de traducción."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import httpx
import pytest

from overlay_translator.translators import http

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Los reintentos no esperan medio segundo en las pruebas."""
    monkeypatch.setattr(http, "RETRY_DELAY_S", 0.0)
    monkeypatch.setattr(http, "MAX_RETRY_AFTER_S", 0.0)


class Recorder:
    """Transporte simulado que guarda las peticiones y responde por guion."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.requests: list[httpx.Request] = []
        self._responses = list(responses)
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self._responses:
            return httpx.Response(500, json={"error": "sin respuesta preparada"})
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def body(self, index: int = -1) -> dict[str, object]:
        """Cuerpo JSON de una petición."""
        data = json.loads(self.requests[index].content)
        assert isinstance(data, dict)
        return data


@pytest.fixture
def recorder() -> Callable[..., Recorder]:
    return Recorder
