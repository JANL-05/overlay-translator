"""Motor DeepL (API Free y Pro).

- La clave gratuita termina en ``:fx`` y usa ``api-free.deepl.com``; el resto, la
  URL de pago. Así el usuario solo pega su clave.
- Se envían todos los bloques de la pantalla en una petición (hasta 50 textos).
- Los bloques anteriores viajan en ``context``: DeepL los usa para elegir género,
  registro y pronombres, y no los cobra.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import httpx

from overlay_translator.config.languages import language
from overlay_translator.translators.base import Translator, TranslatorUnavailableError
from overlay_translator.translators.http import field_list, field_text, post_json

if TYPE_CHECKING:
    from collections.abc import Sequence

FREE_URL: Final = "https://api-free.deepl.com"
PRO_URL: Final = "https://api.deepl.com"
MAX_TEXTS_PER_REQUEST: Final = 50
_SERVICE: Final = "DeepL"
_MESSAGES: Final = {
    401: "la clave no es válida",
    403: "la clave no es válida o no tiene permiso para traducir",
    456: "se agotó la cuota de caracteres del mes",
}


def base_url_for(api_key: str) -> str:
    """URL del plan que corresponde a la clave."""
    return FREE_URL if api_key.endswith(":fx") else PRO_URL


class DeepLTranslator(Translator):
    """Traducción con la API REST v2 de DeepL."""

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
            msg = "DeepL: falta la clave de API (Traducción → Configurar traducción…)"
            raise TranslatorUnavailableError(msg)
        super().__init__("DeepL", f"deepl:{source}>{target}")
        self._source = language(source).deepl_source
        self._target = language(target).deepl_target
        self._client = httpx.AsyncClient(
            base_url=base_url_for(api_key.strip()),
            headers={"Authorization": f"DeepL-Auth-Key {api_key.strip()}"},
            timeout=timeout_s,
            transport=transport,
        )

    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        result: list[str] = []
        for start in range(0, len(texts), MAX_TEXTS_PER_REQUEST):
            chunk = texts[start : start + MAX_TEXTS_PER_REQUEST]
            result.extend(await self._request(chunk, context))
        return result

    async def _request(self, texts: Sequence[str], context: Sequence[str]) -> list[str]:
        payload: dict[str, object] = {
            "text": list(texts),
            "source_lang": self._source,
            "target_lang": self._target,
        }
        if context:
            payload["context"] = "\n".join(context)
        data = await post_json(
            self._client, "/v2/translate", service=_SERVICE, payload=payload, messages=_MESSAGES
        )
        items = field_list(data, "translations", service=_SERVICE)
        return [field_text(item, "text", service=_SERVICE) for item in items]

    async def _aclose(self) -> None:
        await self._client.aclose()
