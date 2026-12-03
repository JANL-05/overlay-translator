"""Pruebas de los motores en la nube con un transporte HTTP simulado."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import httpx
import pytest

from overlay_translator.translators.base import TranslationError, TranslatorUnavailableError
from overlay_translator.translators.deepl import FREE_URL, PRO_URL, DeepLTranslator, base_url_for
from overlay_translator.translators.google import GoogleTranslator
from overlay_translator.translators.llm import (
    OLLAMA_URL,
    OPENAI_URL,
    LlmTranslator,
    parse_translations,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from overlay_translator.translators.base import Translator
    from tests.translators.conftest import Recorder

FREE_KEY = "abc123:fx"


def run(translator: Translator, texts: Sequence[str], context: Sequence[str] = ()) -> list[str]:
    async def go() -> list[str]:
        async with translator:
            return await translator.translate(texts, context=context)

    return asyncio.run(go())


def deepl_ok(*texts: str) -> httpx.Response:
    return httpx.Response(
        200, json={"translations": [{"detected_source_language": "JA", "text": t} for t in texts]}
    )


# ------------------------------------------------------------------ DeepL
def test_deepl_free_and_pro_urls() -> None:
    assert base_url_for(FREE_KEY) == FREE_URL
    assert base_url_for("abc123") == PRO_URL


def test_deepl_request_and_response(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(deepl_ok("Hola", "Jefe"))
    translator = DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport)

    result = run(translator, ["こんにちは", "村長"], context=["前の行"])

    assert result == ["Hola", "Jefe"]
    request = rec.requests[0]
    assert str(request.url) == f"{FREE_URL}/v2/translate"
    assert request.headers["Authorization"] == f"DeepL-Auth-Key {FREE_KEY}"
    assert FREE_KEY not in str(request.url)
    assert rec.body() == {
        "text": ["こんにちは", "村長"],
        "source_lang": "JA",
        "target_lang": "ES",
        "context": "前の行",
    }


def test_deepl_without_context_omits_field(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(deepl_ok("Hola"))
    run(DeepLTranslator(FREE_KEY, source="ja", target="en", transport=rec.transport), ["やあ"])

    assert "context" not in rec.body()
    assert rec.body()["target_lang"] == "EN-US"


def test_deepl_splits_large_batches(recorder: Callable[..., Recorder]) -> None:
    texts = [f"文{i}" for i in range(60)]
    rec = recorder(deepl_ok(*texts[:50]), deepl_ok(*texts[50:]))

    result = run(
        DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport), texts
    )

    assert result == texts
    assert len(rec.requests) == 2


def test_deepl_missing_key() -> None:
    with pytest.raises(TranslatorUnavailableError, match="falta la clave"):
        DeepLTranslator("  ", source="ja", target="es")


@pytest.mark.parametrize(
    ("status", "message"),
    [(403, "no es válida"), (456, "cuota"), (400, "error 400")],
)
def test_deepl_permanent_errors(
    recorder: Callable[..., Recorder], status: int, message: str
) -> None:
    rec = recorder(httpx.Response(status, json={"message": "nope"}))
    translator = DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport)

    with pytest.raises(TranslatorUnavailableError, match=message):
        run(translator, ["一"])
    assert len(rec.requests) == 1


def test_deepl_retries_transient_error_once(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.Response(503, text="busy"), deepl_ok("Uno"))

    result = run(
        DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport), ["一"]
    )

    assert result == ["Uno"]
    assert len(rec.requests) == 2


def test_deepl_gives_up_after_retry(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.Response(429), httpx.Response(429))
    translator = DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport)

    with pytest.raises(TranslationError, match="temporal 429") as info:
        run(translator, ["一"])
    assert not isinstance(info.value, TranslatorUnavailableError)


def test_deepl_network_error_is_transient(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.ConnectError("sin red"), httpx.ConnectError("sin red"))
    translator = DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport)

    with pytest.raises(TranslationError, match="no se pudo conectar"):
        run(translator, ["一"])


def test_deepl_malformed_response(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.Response(200, json={"oops": []}))
    translator = DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport)

    with pytest.raises(TranslationError, match="respuesta inesperada"):
        run(translator, ["一"])


def test_deepl_count_mismatch(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(deepl_ok("Uno"))
    translator = DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport)

    with pytest.raises(TranslationError, match="1 traducciones para 2"):
        run(translator, ["一", "二"])


def test_closed_translator_rejects_calls(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(deepl_ok("Uno"))
    translator = DeepLTranslator(FREE_KEY, source="ja", target="es", transport=rec.transport)
    run(translator, ["一"])

    assert translator.closed
    with pytest.raises(TranslationError, match="cerrado"):
        run(translator, ["一"])


# ------------------------------------------------------------------ Google
def test_google_request_and_unescape(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(
        httpx.Response(200, json={"data": {"translations": [{"translatedText": "It&#39;s"}]}})
    )
    translator = GoogleTranslator("gkey", source="ja", target="zh", transport=rec.transport)

    assert run(translator, ["それ"], context=["無視"]) == ["It's"]
    request = rec.requests[0]
    assert request.headers["X-goog-api-key"] == "gkey"
    assert "gkey" not in str(request.url)
    assert rec.body() == {"q": ["それ"], "source": "ja", "target": "zh-CN", "format": "text"}


def test_google_bad_key(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.Response(403, json={"error": {"message": "API key not valid"}}))
    translator = GoogleTranslator("gkey", source="ja", target="es", transport=rec.transport)

    with pytest.raises(TranslatorUnavailableError, match="Google"):
        run(translator, ["一"])


def test_google_missing_key() -> None:
    with pytest.raises(TranslatorUnavailableError):
        GoogleTranslator("", source="ja", target="es")


# --------------------------------------------------------------------- LLM
def chat(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_llm_request_and_response(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(chat('<think>hmm</think>```json\n{"translations": ["Hola", "Adiós"]}\n```'))
    translator = LlmTranslator(
        base_url=OLLAMA_URL,
        model="qwen3:8b",
        api_key=None,
        source="ja",
        target="es",
        transport=rec.transport,
    )

    result = run(translator, ["こんにちは", "さようなら"], context=["前"])

    assert result == ["Hola", "Adiós"]
    request = rec.requests[0]
    assert str(request.url) == f"{OLLAMA_URL}/chat/completions"
    assert "Authorization" not in request.headers
    body = rec.body()
    assert body["model"] == "qwen3:8b"
    messages = body["messages"]
    assert isinstance(messages, list)
    assert "Japanese" in messages[0]["content"]
    assert "Spanish" in messages[0]["content"]
    assert json.loads(messages[1]["content"]) == {
        "context": ["前"],
        "lines": ["こんにちは", "さようなら"],
    }
    assert translator.name == "LLM qwen3:8b"


def test_llm_sends_bearer_key(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(chat('{"translations": ["Hola"]}'))
    translator = LlmTranslator(
        base_url=OPENAI_URL,
        model="gpt-x",
        api_key="sk-test",
        source="ja",
        target="es",
        transport=rec.transport,
    )

    run(translator, ["やあ"])

    assert rec.requests[0].headers["Authorization"] == "Bearer sk-test"


def test_llm_requires_model() -> None:
    with pytest.raises(TranslatorUnavailableError, match="elige un modelo"):
        LlmTranslator(base_url=OLLAMA_URL, model=" ", api_key=None, source="ja", target="es")


def test_llm_openai_requires_key() -> None:
    with pytest.raises(TranslatorUnavailableError, match="clave"):
        LlmTranslator(base_url=OPENAI_URL, model="m", api_key=None, source="ja", target="es")


def test_llm_unknown_model(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.Response(404, json={"error": "model not found"}))
    translator = LlmTranslator(
        base_url=OLLAMA_URL,
        model="nope",
        api_key=None,
        source="ja",
        target="es",
        transport=rec.transport,
    )

    with pytest.raises(TranslatorUnavailableError, match="no se encontró el modelo"):
        run(translator, ["一"])


def test_llm_cache_key_depends_on_model_and_url() -> None:
    first = LlmTranslator(base_url=OLLAMA_URL, model="a", api_key=None, source="ja", target="es")
    second = LlmTranslator(base_url=OLLAMA_URL, model="b", api_key=None, source="ja", target="es")

    assert first.cache_key != second.cache_key
    asyncio.run(first.aclose())
    asyncio.run(second.aclose())


@pytest.mark.parametrize(
    "content",
    ["sin json", '{"translations": ["solo uno"]}', '{"translations": [1, 2]}', "{roto"],
)
def test_parse_translations_rejects_bad_output(content: str) -> None:
    with pytest.raises(TranslationError):
        parse_translations(content, 2, "LLM")


def test_parse_translations_strips_whitespace() -> None:
    assert parse_translations('Aquí: {"translations": [" a ", "b"]} fin', 2, "LLM") == ["a", "b"]
