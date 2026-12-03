"""Pruebas de la traducción en dos pasos (japonés → inglés → destino)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from overlay_translator.config.secrets import SecretName
from overlay_translator.config.settings import (
    LlmSettings,
    PivotSettings,
    TranslationSettings,
    TranslatorName,
)
from overlay_translator.core.glossary import GlossaryTerm, cache_key_with_terms
from overlay_translator.translators import TranslatorUnavailableError, create_translator
from overlay_translator.translators.base import Translator
from overlay_translator.translators.cache import TranslationCache
from overlay_translator.translators.deepl import DeepLTranslator
from overlay_translator.translators.llm import LlmTranslator
from overlay_translator.translators.pivot import PivotTranslator, keep_terms
from tests.fakes import FakeSecretStore

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

SAKURA = GlossaryTerm("桜", "Sakura", "protagonista")


class Step(Translator):
    """Motor de un paso que antepone una etiqueta y registra cada llamada."""

    def __init__(self, tag: str, key: str) -> None:
        super().__init__(tag, key)
        self.tag = tag
        self.calls: list[tuple[list[str], list[str], tuple[GlossaryTerm, ...]]] = []
        self.prepared = False

    async def prepare(self) -> None:
        self.prepared = True

    async def translate(
        self,
        texts: Sequence[str],
        *,
        context: Sequence[str] = (),
        terms: Sequence[GlossaryTerm] = (),
    ) -> list[str]:
        self.calls.append((list(texts), list(context), tuple(terms)))
        return await super().translate(texts, context=context, terms=terms)

    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        return [f"{self.tag}({text})" for text in texts]


def pivot(cache: TranslationCache | None = None) -> tuple[PivotTranslator, Step, Step]:
    first, second = Step("en", "a:ja>en"), Step("es", "b:en>es")
    translator = PivotTranslator(first, second)
    if cache is not None:
        translator.bind_cache(cache)
    return translator, first, second


def test_chains_both_steps_and_names_them() -> None:
    translator, first, second = pivot()

    result = asyncio.run(translator.translate(["一", "二"]))

    assert result == ["es(en(一))", "es(en(二))"]
    assert translator.name == "en → es"
    assert translator.cache_key == "pivot[a:ja>en][b:en>es]"
    assert first.calls[0][0] == ["一", "二"]
    assert second.calls[0][0] == ["en(一)", "en(二)"]


def test_first_step_is_cached_under_its_own_key() -> None:
    cache = TranslationCache()
    cache.put("a:ja>en", "一", "one")
    translator, first, second = pivot(cache)

    result = asyncio.run(translator.translate(["一", "二"]))

    assert result == ["es(one)", "es(en(二))"]
    assert first.calls == [(["二"], [], ())]
    assert cache.peek("a:ja>en", "二") == "en(二)"
    assert second.calls[0][0] == ["one", "en(二)"]


def test_second_step_context_uses_known_intermediates() -> None:
    translator, _first, second = pivot()
    asyncio.run(translator.translate(["一"]))

    asyncio.run(translator.translate(["二"], context=["一", "desconocido"]))

    assert second.calls[-1][1] == ["en(一)"]


def test_glossary_applies_first_and_is_kept_in_second() -> None:
    cache = TranslationCache()
    translator, first, second = pivot(cache)

    result = asyncio.run(translator.translate(["桜が来た", "はい"], terms=[SAKURA]))

    assert first.calls[0][2] == (SAKURA,)
    assert second.calls[0][0] == ["en(Sakuraが来た)", "en(はい)"]
    assert second.calls[0][2] == (GlossaryTerm("Sakura", "Sakura", "protagonista"),)
    assert result[0] == "es(en(Sakuraが来た))"
    key = cache_key_with_terms("a:ja>en", (SAKURA,))
    assert cache.peek(key, "桜が来た") == "en(Sakuraが来た)"
    assert cache.peek("a:ja>en", "はい") == "en(はい)"


def test_keep_terms_dedupes_and_skips_blank_targets() -> None:
    terms = [SAKURA, GlossaryTerm("さくら", "sakura"), GlossaryTerm("x", " ")]

    assert keep_terms(terms) == (GlossaryTerm("Sakura", "Sakura", "protagonista"),)


def test_intermediate_from_memory_then_cache_without_counting() -> None:
    cache = TranslationCache()
    cache.put(cache_key_with_terms("a:ja>en", (SAKURA,)), "桜", "Sakura")
    translator, _first, _second = pivot(cache)
    asyncio.run(translator.translate(["一"]))
    before = cache.stats()

    assert translator.intermediate("一") == "en(一)"
    assert translator.intermediate("桜", (SAKURA,)) == "Sakura"
    assert translator.intermediate("無い") is None
    assert cache.stats() == before
    assert PivotTranslator(Step("a", "a"), Step("b", "b")).intermediate("一") is None


def test_memory_is_bounded() -> None:
    translator = PivotTranslator(Step("en", "a"), Step("es", "b"), memory=2)
    asyncio.run(translator.translate(["一", "二", "三"]))

    assert translator.intermediate("一") is None
    assert translator.intermediate("三") == "en(三)"


def test_prepare_and_close_reach_both_steps() -> None:
    translator, first, second = pivot()

    async def go() -> None:
        async with translator:
            await translator.prepare()

    asyncio.run(go())

    assert first.prepared
    assert second.prepared
    assert first.closed
    assert second.closed


def test_plain_translators_have_no_intermediate() -> None:
    step = Step("x", "x")
    step.bind_cache(TranslationCache())

    assert step.intermediate("一") is None


# ------------------------------------------------------------------ fábrica
def settings(**pivot_values: object) -> TranslationSettings:
    return TranslationSettings(
        engine=TranslatorName.DEEPL,
        llm=LlmSettings(base_url="http://localhost:11434/v1", model="qwen3:8b"),
        pivot=PivotSettings.model_validate({"enabled": True, **pivot_values}),
    )


def build(values: TranslationSettings, tmp_path: Path, **secrets: str) -> Translator:
    store = FakeSecretStore({SecretName(k): v for k, v in secrets.items()})

    async def go() -> Translator:
        translator = create_translator(values, store, tmp_path)
        await translator.aclose()
        return translator

    return asyncio.run(go())


def test_factory_builds_pivot_with_languages(tmp_path: Path) -> None:
    translator = build(settings(engine=TranslatorName.LLM), tmp_path, deepl="k:fx")

    assert isinstance(translator, PivotTranslator)
    assert isinstance(translator.first, LlmTranslator)
    assert isinstance(translator.second, DeepLTranslator)
    assert translator.first.cache_key.endswith(":ja>en")
    assert translator.second.cache_key == "deepl:en>es"


def test_factory_ignores_pivot_when_target_is_pivot_language(tmp_path: Path) -> None:
    values = settings().model_copy(update={"target_language": "en"})

    assert not values.uses_pivot
    assert isinstance(build(values, tmp_path, deepl="k:fx"), DeepLTranslator)


@pytest.mark.parametrize(
    ("values", "secrets", "message"),
    [
        (settings(engine=TranslatorName.OFF), {"deepl": "k"}, "motor del primer paso"),
        (
            settings(engine=TranslatorName.NLLB).model_copy(update={"engine": TranslatorName.NLLB}),
            {},
            "NLLB ya traduce",
        ),
        (settings(engine=TranslatorName.LLM), {}, "segundo paso: DeepL: falta la clave"),
    ],
)
def test_factory_rejects_unusable_combinations(
    tmp_path: Path, values: TranslationSettings, secrets: dict[str, str], message: str
) -> None:
    with pytest.raises(TranslatorUnavailableError, match=message):
        build(values, tmp_path, **secrets)


def test_uses_pivot_requires_enabled_and_engine() -> None:
    assert settings().uses_pivot
    assert not settings(enabled=False).uses_pivot
    assert not settings().model_copy(update={"engine": TranslatorName.OFF}).uses_pivot
    with pytest.raises(ValueError, match="idioma no admitido"):
        PivotSettings(language="xx")
