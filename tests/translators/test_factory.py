"""Pruebas de la creación del motor según la configuración."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from overlay_translator.config.secrets import SecretName, SecretStoreError
from overlay_translator.config.settings import LlmSettings, TranslationSettings, TranslatorName
from overlay_translator.translators import TranslatorUnavailableError, create_translator
from overlay_translator.translators.deepl import DeepLTranslator
from overlay_translator.translators.google import GoogleTranslator
from overlay_translator.translators.llm import LlmTranslator
from overlay_translator.translators.nllb import NllbTranslator
from tests.fakes import FakeSecretStore

if TYPE_CHECKING:
    from pathlib import Path

    from overlay_translator.translators.base import Translator


def build(engine: TranslatorName, tmp_path: Path, **secrets: str) -> Translator:
    store = FakeSecretStore({SecretName(k): v for k, v in secrets.items()})
    settings = TranslationSettings(
        engine=engine, llm=LlmSettings(base_url="http://localhost:11434/v1", model="qwen3:8b")
    )

    async def go() -> Translator:
        translator = create_translator(settings, store, tmp_path)
        await translator.aclose()
        return translator

    return asyncio.run(go())


@pytest.mark.parametrize(
    ("engine", "secrets", "expected"),
    [
        (TranslatorName.DEEPL, {"deepl": "k:fx"}, DeepLTranslator),
        (TranslatorName.GOOGLE, {"google": "g"}, GoogleTranslator),
        (TranslatorName.LLM, {}, LlmTranslator),
        (TranslatorName.NLLB, {}, NllbTranslator),
    ],
)
def test_creates_each_engine(
    tmp_path: Path, engine: TranslatorName, secrets: dict[str, str], expected: type[Translator]
) -> None:
    assert isinstance(build(engine, tmp_path, **secrets), expected)


def test_off_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(TranslatorUnavailableError, match="desactivada"):
        build(TranslatorName.OFF, tmp_path)


def test_missing_key_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(TranslatorUnavailableError, match="falta la clave"):
        build(TranslatorName.DEEPL, tmp_path)


def test_unreadable_store_is_unavailable(tmp_path: Path) -> None:
    class BrokenStore(FakeSecretStore):
        def get(self, name: SecretName) -> str | None:
            msg = "bloqueado"
            raise SecretStoreError(msg)

    with pytest.raises(TranslatorUnavailableError, match="no se pudo leer"):
        create_translator(TranslationSettings(), BrokenStore(), tmp_path)
