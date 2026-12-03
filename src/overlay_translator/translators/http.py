"""Peticiones HTTP comunes a los motores en la nube.

Centraliza el reintento y la traducción de errores HTTP a las dos excepciones del
módulo, para que cada motor solo describa su API:

- 401/403, cuota agotada (DeepL usa 456) y otros 4xx → :class:`TranslatorUnavailableError`:
  reintentar no sirve y hay que avisar al usuario.
- 429, 5xx, tiempo agotado o red caída → :class:`TranslationError`, con un
  reintento tras una breve espera.

Las claves viajan siempre en cabeceras, nunca en la URL, y los registros de
``httpx`` están limitados a WARNING: ninguna clave acaba en un log.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any, Final

import httpx

from overlay_translator.translators.base import TranslationError, TranslatorUnavailableError

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = logging.getLogger(__name__)

RETRY_DELAY_S: Final = 0.5
MAX_RETRY_AFTER_S: Final = 3.0
_ERROR_BODY_CHARS: Final = 200
_HTTP_TOO_MANY_REQUESTS: Final = 429
_HTTP_SERVER_ERROR: Final = 500
_HTTP_CLIENT_ERROR: Final = 400


def _detail(response: httpx.Response) -> str:
    """Mensaje de error del servicio, recortado (sin cabeceras ni claves)."""
    try:
        payload = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return response.text[:_ERROR_BODY_CHARS].strip()
    if isinstance(payload, dict):
        error = payload.get("error", payload.get("message", payload))
        if isinstance(error, dict):
            error = error.get("message", error)
        return str(error)[:_ERROR_BODY_CHARS]
    return str(payload)[:_ERROR_BODY_CHARS]


def _retry_after(response: httpx.Response) -> float:
    try:
        seconds = float(response.headers.get("Retry-After", RETRY_DELAY_S))
    except ValueError:
        seconds = RETRY_DELAY_S
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_S)


def classify(service: str, response: httpx.Response, messages: Mapping[int, str]) -> Exception:
    """Excepción adecuada para una respuesta de error de ``service``."""
    status = response.status_code
    detail = _detail(response)
    if status in messages:
        return TranslatorUnavailableError(f"{service}: {messages[status]}")
    if status == _HTTP_TOO_MANY_REQUESTS or status >= _HTTP_SERVER_ERROR:
        return TranslationError(f"{service}: error temporal {status} ({detail})")
    return TranslatorUnavailableError(f"{service}: error {status} ({detail})")


async def post_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    service: str,
    payload: Mapping[str, Any],
    headers: Mapping[str, str] | None = None,
    messages: Mapping[int, str] | None = None,
    retries: int = 1,
) -> Any:  # noqa: ANN401 - JSON arbitrario; cada motor valida su forma
    """``POST`` con cuerpo JSON; devuelve la respuesta decodificada.

    ``messages`` asocia códigos de estado a un mensaje para el usuario (p. ej. 456
    → «cuota mensual agotada»); esos códigos se tratan como no recuperables.
    """
    known = dict(messages or {})
    attempt = 0
    while True:
        try:
            response = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as error:
            failure: Exception = TranslationError(f"{service}: tiempo de espera agotado")
            cause: BaseException = error
            delay = RETRY_DELAY_S
        except httpx.TransportError as error:
            failure = TranslationError(f"{service}: no se pudo conectar ({error})")
            cause = error
            delay = RETRY_DELAY_S
        else:
            if response.is_success:
                try:
                    return response.json()
                except (json.JSONDecodeError, UnicodeDecodeError) as error:
                    msg = f"{service}: la respuesta no es JSON válido"
                    raise TranslationError(msg) from error
            failure = classify(service, response, known)
            cause = failure
            delay = _retry_after(response)
            if isinstance(failure, TranslatorUnavailableError):
                raise failure
        if attempt >= retries:
            raise failure from (cause if cause is not failure else None)
        attempt += 1
        logger.debug("%s: reintento %d tras %s", service, attempt, failure)
        await asyncio.sleep(delay)


def unexpected(service: str, what: str) -> TranslationError:
    """Error para una respuesta con una forma distinta de la documentada."""
    return TranslationError(f"{service}: respuesta inesperada ({what})")


def field_list(data: object, *path: str, service: str) -> list[object]:
    """``data[path[0]][path[1]]…`` como lista, o :class:`TranslationError`."""
    value = data
    for key in path:
        if not isinstance(value, dict):
            raise unexpected(service, f"falta {'.'.join(path)!r}")
        value = value.get(key)
    if not isinstance(value, list):
        raise unexpected(service, f"falta {'.'.join(path)!r}")
    return value


def field_text(item: object, key: str, *, service: str) -> str:
    """``item[key]`` como texto, o :class:`TranslationError`."""
    value = item.get(key) if isinstance(item, dict) else None
    if not isinstance(value, str):
        raise unexpected(service, f"elemento sin {key!r}")
    return value
