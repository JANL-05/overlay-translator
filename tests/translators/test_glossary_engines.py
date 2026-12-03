"""Cómo aplica cada motor los términos del glosario."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import httpx

from overlay_translator.core.glossary import Glossary, GlossaryTerm
from overlay_translator.translators import deepl, google
from overlay_translator.translators.deepl import DeepLTranslator
from overlay_translator.translators.google import GoogleTranslator
from overlay_translator.translators.llm import OLLAMA_URL, LlmTranslator, glossary_entries
from tests.fakes import FakeTranslator

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from overlay_translator.translators.base import Translator
    from tests.translators.conftest import Recorder

SAKURA = GlossaryTerm("桜", "Sakura", "protagonista")
TOM = GlossaryTerm("トム", "Tom & Jerry")


def run(translator: Translator, texts: Sequence[str], terms: Sequence[GlossaryTerm]) -> list[str]:
    async def go() -> list[str]:
        async with translator:
            return await translator.translate(texts, context=["前"], terms=terms)

    return asyncio.run(go())


def test_default_engine_substitutes_terms() -> None:
    translator = FakeTranslator()

    assert run(translator, ["桜が来た", "なし"], [SAKURA]) == ["[es] Sakuraが来た", "[es] なし"]
    assert translator.calls == [(["Sakuraが来た", "なし"], ["前"])]


def test_deepl_protect_and_unprotect() -> None:
    glossary = Glossary(terms=(SAKURA, TOM))

    protected = deepl.protect_terms("桜<トム>", glossary)

    assert protected == "<x>Sakura</x>&lt;<x>Tom &amp; Jerry</x>&gt;"
    assert deepl.unprotect("Hola <x>Tom &amp; Jerry</x> &lt;3") == "Hola Tom & Jerry <3"


def test_deepl_sends_terms_as_ignored_xml(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.Response(200, json={"translations": [{"text": "<x>Sakura</x> &amp; yo"}]}))
    translator = DeepLTranslator("k:fx", source="ja", target="es", transport=rec.transport)

    assert run(translator, ["桜と私"], [SAKURA]) == ["Sakura & yo"]
    body = rec.body()
    assert body["text"] == ["<x>Sakura</x>と私"]
    assert body["tag_handling"] == "xml"
    assert body["ignore_tags"] == ["x"]
    assert body["context"] == "前"


def test_deepl_without_terms_keeps_plain_text(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(httpx.Response(200, json={"translations": [{"text": "a < b"}]}))
    translator = DeepLTranslator("k:fx", source="ja", target="es", transport=rec.transport)

    assert run(translator, ["a < b"], []) == ["a < b"]
    assert "tag_handling" not in rec.body()


def test_google_protects_terms_with_html(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(
        httpx.Response(
            200,
            json={
                "data": {
                    "translations": [
                        {"translatedText": "<span translate='no'>Tom &amp; Jerry</span> &lt;3"}
                    ]
                }
            },
        )
    )
    translator = GoogleTranslator("g", source="ja", target="es", transport=rec.transport)

    assert run(translator, ["トム<3"], [TOM]) == ["Tom & Jerry <3"]
    body = rec.body()
    assert body["format"] == "html"
    assert body["q"] == ['<span translate="no">Tom &amp; Jerry</span>&lt;3']


def test_google_protect_helpers() -> None:
    glossary = Glossary(terms=(SAKURA,))

    assert google.protect_terms("桜", glossary) == '<span translate="no">Sakura</span>'
    assert google.unprotect('<span translate="no">Sakura</span>') == "Sakura"


def test_llm_puts_matching_terms_in_prompt(recorder: Callable[..., Recorder]) -> None:
    rec = recorder(
        httpx.Response(
            200, json={"choices": [{"message": {"content": '{"translations": ["Sakura"]}'}}]}
        )
    )
    translator = LlmTranslator(
        base_url=OLLAMA_URL,
        model="m",
        api_key=None,
        source="ja",
        target="es",
        transport=rec.transport,
    )

    assert run(translator, ["桜"], [SAKURA]) == ["Sakura"]
    messages = rec.body()["messages"]
    assert isinstance(messages, list)
    assert "- 桜 → Sakura (protagonista)" in messages[0]["content"]
    # El texto no se modifica: el modelo adapta el término a la frase.
    assert json.loads(messages[1]["content"])["lines"] == ["桜"]


def test_llm_prompt_without_terms_has_no_glossary() -> None:
    translator = LlmTranslator(
        base_url=OLLAMA_URL, model="m", api_key=None, source="ja", target="es"
    )

    assert "Glossary" not in translator.messages(["a"], [])[0]["content"]
    assert glossary_entries([TOM]) == "- トム → Tom & Jerry"
    asyncio.run(translator.aclose())
