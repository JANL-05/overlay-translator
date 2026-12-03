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

    Con el pivote activado devuelve un :class:`PivotTranslator`: el motor del
    pivote traduce del origen al idioma intermedio y el principal, de ahí al destino.

    Raises:
        TranslatorUnavailableError: falta la clave o el modelo, o el motor está desactivado.
    """
    source = settings.source_language
    target = settings.target_language
    if not settings.uses_pivot:
        return _create(
            settings.engine,
            settings,
            secrets=secrets,
            models_dir=models_dir,
            source=source,
            target=target,
            progress=progress,
        )

    pivot = settings.pivot
    if pivot.engine is TranslatorName.OFF:
        msg = "elige el motor del primer paso de la traducción en dos pasos"
        raise TranslatorUnavailableError(msg)
    if pivot.engine is TranslatorName.NLLB and settings.engine is TranslatorName.NLLB:
        # Dos copias del mismo modelo en memoria para un resultado peor que el directo.
        msg = "NLLB ya traduce directamente; usa otro motor en uno de los dos pasos"
        raise TranslatorUnavailableError(msg)
    from overlay_translator.translators.pivot import PivotTranslator  # noqa: PLC0415

    # Si falla el segundo, el primero se descarta sin cerrar: aún no ha abierto
    # conexiones ni cargado modelos (eso ocurre en prepare() o al traducir).
    first = _create(
        pivot.engine,
        settings,
        secrets=secrets,
        models_dir=models_dir,
        source=source,
        target=pivot.language,
        progress=progress,
    )
    try:
        second = _create(
            settings.engine,
            settings,
            secrets=secrets,
            models_dir=models_dir,
            source=pivot.language,
            target=target,
            progress=progress,
        )
    except TranslatorUnavailableError as error:
        msg = f"segundo paso: {error}"
        raise TranslatorUnavailableError(msg) from error
    return PivotTranslator(first, second)


def _create(
    engine: TranslatorName,
    settings: TranslationSettings,
    *,
    secrets: SecretStore,
    models_dir: Path,
    source: str,
    target: str,
    progress: DownloadProgress | None,
) -> Translator:
    match engine:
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
