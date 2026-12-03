"""Motor Google Cloud Translation (API básica v2).

La clave se envía en la cabecera ``X-goog-api-key`` y no en el parámetro ``key``
de la URL, que Google desaconseja porque deja la clave en registros y proxies.
La API v2 no admite contexto, así que se ignora.
"""

from __future__ import annotations

import html
from typing import Final

import httpx

from overlay_translator.translators.base import Translator, TranslatorUnavailableError
from overlay_translator.translators.http import field_list, field_text, post_json

URL: Final = "https://translation.googleapis.com/language/translate/v2"
MAX_TEXTS_PER_REQUEST: Final = 128
_SERVICE: Final = "Google"
_MESSAGES: Final = {
    401: "la clave no es válida",
    403: "la clave no es válida, no tiene la API habilitada o se agotó la cuota",
}


class GoogleTranslator(Translator):
    """Traducción con Cloud Translation v2 y una clave de API."""

    def __init__(
        self,
        api_key: str,
        *,
        source: str,
        target: str,
        timeout_s: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            msg = "Google: falta la clave de API (Traducción → Configurar traducción…)"
            raise TranslatorUnavailableError(msg)
        super().__init__("Google", f"google:{source}>{target}")
        self._source = source
        self._target = "zh-CN" if target == "zh" else target
        self._client = httpx.AsyncClient(
            headers={"X-goog-api-key": api_key.strip()},
            timeout=timeout_s,
            transport=transport,
        )

    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        del context
        result: list[str] = []
        for start in range(0, len(texts), MAX_TEXTS_PER_REQUEST):
            payload = {
                "q": texts[start : start + MAX_TEXTS_PER_REQUEST],
                "source": self._source,
                "target": self._target,
                "format": "text",
            }
            data = await post_json(
                self._client, URL, service=_SERVICE, payload=payload, messages=_MESSAGES
            )
            # Con format=text no debería haber entidades, pero alguna se cuela (&#39;).
            result.extend(
                html.unescape(field_text(item, "translatedText", service=_SERVICE))
                for item in field_list(data, "data", "translations", service=_SERVICE)
            )
        return result

    async def _aclose(self) -> None:
        await self._client.aclose()
