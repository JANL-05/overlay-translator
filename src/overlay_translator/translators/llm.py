"""Motor LLM con la API de chat de OpenAI (o cualquier servidor compatible).

Sirve tanto para servicios de pago (OpenAI y otros proveedores compatibles)
como para modelos locales con Ollama (``http://localhost:11434/v1``) o
LM Studio (``http://localhost:1234/v1``), que no necesitan clave.

Ventaja frente a un traductor clásico: recibe las líneas anteriores como
contexto y puede mantener los nombres y el tono de los personajes. A cambio, la
respuesta es texto libre: se pide JSON y se valida que haya exactamente una
traducción por línea; si no, se trata como un error temporal.

Glosario: solo los términos que aparecen en las líneas van en el prompt. El
modelo los adapta a la gramática de la frase (plural, género) y no se gastan
tokens en cientos de entradas que no vienen al caso.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Final

import httpx

from overlay_translator.config.languages import language
from overlay_translator.translators.base import Translator, TranslatorUnavailableError
from overlay_translator.translators.http import field_list, post_json, unexpected

if TYPE_CHECKING:
    from collections.abc import Sequence

    from overlay_translator.core.glossary import GlossaryTerm

OPENAI_URL: Final = "https://api.openai.com/v1"
OLLAMA_URL: Final = "http://localhost:11434/v1"
LM_STUDIO_URL: Final = "http://localhost:1234/v1"
MIN_TIMEOUT_S: Final = 60.0
"""Un modelo local puede tardar decenas de segundos en cargarse la primera vez."""

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)

SYSTEM_PROMPT: Final = """\
You are a professional translator of {source} video games and visual novels.
Translate every string in "lines" into natural, fluent {target}.
"context" holds lines shown earlier on screen. Use them only to keep names, \
gender, tone and register consistent. Never translate or repeat them.
Keep the meaning and the speaker's voice. Translate titles and names \
consistently. Do not add notes or explanations.
Reply with JSON only, exactly: {{"translations": [...]}} \
with one string per line, in the same order ({count} strings)."""

GLOSSARY_PROMPT: Final = """
Glossary: always translate these terms exactly as given (adapt only grammar \
such as plural or case). Notes explain who or what the term is.
{entries}"""


def glossary_entries(terms: Sequence[GlossaryTerm]) -> str:
    """Líneas del glosario para el prompt: ``- original → traducción (nota)``."""
    return "\n".join(
        f"- {term.source} → {term.target}" + (f" ({term.note})" if term.note else "")
        for term in terms
    )


def parse_translations(content: str, count: int, service: str) -> list[str]:
    """Extrae la lista de traducciones de la respuesta del modelo.

    Tolera lo que suelen añadir los modelos: bloques ``<think>`` de los modelos
    de razonamiento, cercas de código Markdown o texto antes y después del JSON.
    """
    text = _THINK_BLOCK.sub("", content)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise unexpected(service, "la respuesta no contiene JSON")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise unexpected(service, "JSON mal formado") from error
    items = field_list(data, "translations", service=service)
    if len(items) != count or not all(isinstance(item, str) for item in items):
        raise unexpected(service, f"se esperaban {count} traducciones de texto")
    return [str(item).strip() for item in items]


class LlmTranslator(Translator):
    """Traducción pidiendo a un LLM una lista JSON de traducciones."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None,
        source: str,
        target: str,
        temperature: float = 0.2,
        timeout_s: float = MIN_TIMEOUT_S,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        base_url = base_url.rstrip("/")
        if not model.strip():
            msg = "LLM: elige un modelo en Traducción → Configurar traducción…"
            raise TranslatorUnavailableError(msg)
        if base_url == OPENAI_URL and not api_key:
            msg = "LLM: OpenAI necesita una clave de API (Traducción → Configurar traducción…)"
            raise TranslatorUnavailableError(msg)
        model = model.strip()
        super().__init__(f"LLM {model}", f"llm:{base_url}:{model}:{source}>{target}")
        self._model = model
        self._temperature = temperature
        self._service = f"LLM ({base_url})"
        self._source_name = language(source).english_name
        self._target_name = language(target).english_name
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            timeout=max(timeout_s, MIN_TIMEOUT_S),
            transport=transport,
        )

    def messages(
        self, texts: list[str], context: list[str], terms: Sequence[GlossaryTerm] = ()
    ) -> list[dict[str, str]]:
        """Mensajes de chat para traducir ``texts`` (público para las pruebas)."""
        system = SYSTEM_PROMPT.format(
            source=self._source_name, target=self._target_name, count=len(texts)
        )
        if terms:
            system += GLOSSARY_PROMPT.format(entries=glossary_entries(terms))
        user = json.dumps({"context": context, "lines": texts}, ensure_ascii=False)
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        return await self._chat(self.messages(texts, context), len(texts))

    async def _translate_with_terms(
        self, texts: list[str], context: list[str], terms: tuple[GlossaryTerm, ...]
    ) -> list[str]:
        return await self._chat(self.messages(texts, context, terms), len(texts))

    async def _chat(self, messages: list[dict[str, str]], count: int) -> list[str]:
        payload = {
            "model": self._model,
            "temperature": self._temperature,
            "messages": messages,
        }
        data = await post_json(
            self._client,
            "/chat/completions",
            service=self._service,
            payload=payload,
            messages={
                401: "la clave no es válida",
                403: "la clave no tiene acceso a este modelo",
                404: f"no se encontró el modelo {self._model!r} ni la ruta /chat/completions",
            },
        )
        choices = field_list(data, "choices", service=self._service)
        first = choices[0] if choices else None
        message = first.get("message") if isinstance(first, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise unexpected(self._service, "respuesta sin contenido")
        return parse_translations(content, count, self._service)

    async def _aclose(self) -> None:
        await self._client.aclose()
