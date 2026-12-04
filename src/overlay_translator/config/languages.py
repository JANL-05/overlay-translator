"""Idiomas admitidos y su código en cada motor de traducción.

Cada servicio nombra los idiomas a su manera: DeepL usa ``ES`` o ``EN-US``, NLLB
usa códigos FLORES-200 como ``spa_Latn`` y a un LLM se le pide por su nombre. La
configuración guarda solo el código ISO 639-1 (``es``) y cada motor lo traduce
con esta tabla.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class Language:
    """Un idioma y sus nombres en cada motor."""

    code: str
    """ISO 639-1, el que se guarda en la configuración."""
    label: str
    """Nombre en español para la interfaz."""
    english_name: str
    """Nombre en inglés, para las instrucciones del LLM."""
    deepl_source: str
    deepl_target: str
    nllb: str


LANGUAGES: Final[dict[str, Language]] = {
    language.code: language
    for language in (
        Language("ja", "Japonés", "Japanese", "JA", "JA", "jpn_Jpan"),
        Language("es", "Español", "Spanish", "ES", "ES", "spa_Latn"),
        Language("en", "Inglés", "English", "EN", "EN-US", "eng_Latn"),
        Language("pt", "Portugués", "Portuguese", "PT", "PT-BR", "por_Latn"),
        Language("fr", "Francés", "French", "FR", "FR", "fra_Latn"),
        Language("it", "Italiano", "Italian", "IT", "IT", "ita_Latn"),
        Language("de", "Alemán", "German", "DE", "DE", "deu_Latn"),
        Language("zh", "Chino simplificado", "Simplified Chinese", "ZH", "ZH-HANS", "zho_Hans"),
        Language("ko", "Coreano", "Korean", "KO", "KO", "kor_Hang"),
    )
}


def language(code: str) -> Language:
    """Idioma por su código; ``KeyError`` si no está admitido."""
    return LANGUAGES[code]


SOURCE_LANGUAGES: Final = ("ja", "en")
"""Idiomas del juego que se pueden leer (OCR) y traducir desde la interfaz."""

_VERTICAL_SCRIPTS: Final = frozenset({"ja", "zh", "ko"})
_OCR_FALLBACKS: Final[dict[str, tuple[str, ...]]] = {
    # Un reconocedor de cualquier idioma con alfabeto latino lee texto en inglés.
    "en": ("en", "es", "pt", "fr", "it", "de"),
}


def can_be_vertical(code: str) -> bool:
    """Si el idioma se escribe a veces en vertical (columnas de derecha a izquierda)."""
    return code in _VERTICAL_SCRIPTS


def uses_furigana(code: str) -> bool:
    """Si los textos del idioma pueden llevar furigana (lectura en kana sobre los kanji)."""
    return code == "ja"


def ocr_language_candidates(code: str) -> tuple[str, ...]:
    """Idiomas de reconocimiento aceptables para leer ``code``, del mejor al peor."""
    return _OCR_FALLBACKS.get(code, (code,))
