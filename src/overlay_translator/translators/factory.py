"""Creación del motor de traducción a partir de la configuración."""

from __future__ import annotations

from typing import TYPE_CHECKING

from overlay_translator.config.secrets import SecretName, SecretStoreError
from overlay_translator.config.settings import TranslatorName
from overlay_translator.translators.base import TranslatorUnavailableError

if TYPE_CHECKING:
    from pathlib import Path

    from overlay_translator.config.secrets import SecretStore
    from overlay_translator.config.settings import TranslationSettings
    from overlay_translator.translators.base import Translator
    from overlay_translator.translators.download import DownloadProgress


def _secret(secrets: SecretStore, name: SecretName) -> str:
    try:
        return secrets.get(name) or ""
    except SecretStoreError as error:
        msg = f"no se pudo leer la clave guardada ({error})"
        raise TranslatorUnavailableError(msg) from error


def create_translator(
    settings: TranslationSettings,
    secrets: SecretStore,
    models_dir: Path,
    *,
    progress: DownloadProgress | None = None,
) -> Translator:
    """Instancia el motor elegido. Debe llamarse dentro del bucle que lo va a usar.

    Raises:
        TranslatorUnavailableError: falta la clave o el modelo, o el motor está desactivado.
    """
    source = settings.source_language
    target = settings.target_language
    match settings.engine:
        case TranslatorName.OFF:
            msg = "la traducción está desactivada"
            raise TranslatorUnavailableError(msg)
        case TranslatorName.DEEPL:
            from overlay_translator.translators.deepl import DeepLTranslator  # noqa: PLC0415

            return DeepLTranslator(
                _secret(secrets, SecretName.DEEPL),
                source=source,
                target=target,
                timeout_s=settings.timeout_s,
            )
        case TranslatorName.GOOGLE:
            from overlay_translator.translators.google import GoogleTranslator  # noqa: PLC0415

            return GoogleTranslator(
                _secret(secrets, SecretName.GOOGLE),
                source=source,
                target=target,
                timeout_s=settings.timeout_s,
            )
        case TranslatorName.LLM:
            from overlay_translator.translators.llm import (  # noqa: PLC0415
                MIN_TIMEOUT_S,
                LlmTranslator,
            )

            return LlmTranslator(
                base_url=settings.llm.base_url,
                model=settings.llm.model,
                api_key=_secret(secrets, SecretName.LLM) or None,
                source=source,
                target=target,
                temperature=settings.llm.temperature,
                timeout_s=max(settings.timeout_s, MIN_TIMEOUT_S),
            )
        case TranslatorName.NLLB:
            from overlay_translator.translators.nllb import NllbTranslator  # noqa: PLC0415

            return NllbTranslator(
                models_dir,
                source=source,
                target=target,
                threads=settings.nllb_threads,
                progress=progress,
            )
