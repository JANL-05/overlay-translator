"""Sugerencias de términos para el glosario a partir del historial.

Busca en el texto original lo que con más probabilidad es un nombre propio o un
término del juego, sin diccionarios ni modelos (nada que descargar ni que
ocupe memoria):

1. **Hablante:** una línea corta que solo contiene un nombre (la caja del
   nombre en una novela visual, 【アリス】) o un nombre seguido de 「…」.
2. **Tratamiento:** kanji o katakana justo antes de さん, くん, ちゃん, 様,
   先輩, 先生… («桜井さん» → 桜井).
3. **Katakana:** palabras en katakana repetidas (nombres extranjeros, lugares,
   técnicas). Pesan menos porque también hay préstamos comunes (ドア, テレビ).

Cada frase suma a un candidato el peso de la señal más fuerte que lo encontró
en ella; solo se proponen los que aparecen en varias frases.

Coste: unas pocas expresiones regulares por frase. Con el tope de
:data:`MAX_ENTRIES` frases termina en decenas de milisegundos, así que se puede
llamar desde la interfaz sin congelarla.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable

    from overlay_translator.core.history import HistoryEntry

MAX_ENTRIES: Final = 5000
"""Frases del historial (las más recientes) que se analizan."""
DEFAULT_MIN_COUNT: Final = 2
DEFAULT_LIMIT: Final = 200
EXAMPLE_LENGTH: Final = 120

_KANJI: Final = "一-鿿々"
_KATAKANA: Final = "ァ-ヺー"
_NAME: Final = f"{_KANJI}{_KATAKANA}・"
_HONORIFICS: Final = "さん|くん|君|ちゃん|様|さま|先輩|先生|殿|氏|たん"

_HONORIFIC_RE: Final = re.compile(
    rf"(?<![{_NAME}])([{_KANJI}]{{1,4}}|[{_KATAKANA}][{_KATAKANA}・]{{1,11}})(?:{_HONORIFICS})"
)
_SPEAKER_LINE_RE: Final = re.compile(
    rf"^\s*[【\[(（]?\s*([{_NAME}]{{1,12}})\s*[】\])）]?\s*[:：]?\s*$"
)
_SPEAKER_PREFIX_RE: Final = re.compile(rf"^\s*【?([{_NAME}]{{1,12}})】?\s*[:：]?\s*[「『]")
_KATAKANA_RE: Final = re.compile(rf"[{_KATAKANA}][{_KATAKANA}・]{{2,}}")

_COMMON_WITH_HONORIFIC: Final = frozenset(
    {
        "皆",
        "客",
        "王",
        "神",
        "奥",
        "姉",
        "兄",
        "母",
        "父",
        "爺",
        "婆",
        "坊",
        "嬢",
        "姫",
        "子",
        "主",
        "殿",
        "旦那",
        "女王",
        "王子",
        "王女",
        "魔王",
        "勇者",
        "店員",
        "先輩",
        "先生",
    }
)
"""Palabras comunes que llevan tratamiento sin ser nombres (皆さん, 王様, お兄さん…)."""


class SuggestionKind(StrEnum):
    """Señal que hizo proponer un término, de más a menos fiable."""

    SPEAKER = "hablante"
    HONORIFIC = "tratamiento"
    KATAKANA = "katakana"

    @property
    def weight(self) -> int:
        """Cuánto suma cada frase en la que aparece con esta señal."""
        return _WEIGHTS[self]


_WEIGHTS: Final = {
    SuggestionKind.SPEAKER: 3,
    SuggestionKind.HONORIFIC: 2,
    SuggestionKind.KATAKANA: 1,
}


@dataclass(frozen=True, slots=True)
class TermSuggestion:
    """Un candidato con la frase más reciente en la que aparece."""

    source: str
    kinds: frozenset[SuggestionKind]
    count: int
    """Frases del historial en las que aparece."""
    score: int
    example: str
    example_translation: str

    @property
    def kinds_label(self) -> str:
        """Señales en texto, de la más fiable a la menos."""
        return ", ".join(kind.value for kind in SuggestionKind if kind in self.kinds)


def _strip_dots(text: str) -> str:
    return text.strip("・")


def _is_valid(term: str) -> bool:
    return len(term) >= 1 and any(char != "ー" for char in term)


def find_candidates(text: str) -> dict[str, SuggestionKind]:
    """Candidatos de una frase con su señal más fuerte."""
    found: dict[str, SuggestionKind] = {}

    def add(term: str, kind: SuggestionKind) -> None:
        term = _strip_dots(term)
        if not _is_valid(term):
            return
        current = found.get(term)
        if current is None or kind.weight > current.weight:
            found[term] = kind

    for match in _KATAKANA_RE.finditer(text):
        add(match.group(0), SuggestionKind.KATAKANA)
    for match in _HONORIFIC_RE.finditer(text):
        name = match.group(1)
        if name not in _COMMON_WITH_HONORIFIC:
            add(name, SuggestionKind.HONORIFIC)
    speaker = _SPEAKER_LINE_RE.match(text) or _SPEAKER_PREFIX_RE.match(text)
    if speaker is not None:
        add(speaker.group(1), SuggestionKind.SPEAKER)
    return found


def _shorten(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= EXAMPLE_LENGTH else text[: EXAMPLE_LENGTH - 1] + "…"


def suggest_terms(
    entries: Iterable[HistoryEntry],
    *,
    exclude: Iterable[str] = (),
    min_count: int = DEFAULT_MIN_COUNT,
    limit: int = DEFAULT_LIMIT,
) -> list[TermSuggestion]:
    """Términos candidatos ordenados de más a menos probables.

    ``entries`` va de antigua a nueva (como :meth:`HistoryStore.recent`); el
    ejemplo de cada término es la frase más reciente que lo contiene.
    ``exclude`` son originales que ya están en el glosario o se ignoraron (sin
    distinguir mayúsculas).
    """
    excluded = {term.casefold() for term in exclude}
    counts: Counter[str] = Counter()
    scores: Counter[str] = Counter()
    kinds: dict[str, set[SuggestionKind]] = {}
    examples: dict[str, HistoryEntry] = {}
    for entry in entries:
        for term, kind in find_candidates(entry.source).items():
            if term.casefold() in excluded:
                continue
            counts[term] += 1
            scores[term] += kind.weight
            kinds.setdefault(term, set()).add(kind)
            examples[term] = entry
    ranked = sorted(
        (term for term, count in counts.items() if count >= min_count),
        key=lambda term: (-scores[term], -counts[term], term),
    )
    return [
        TermSuggestion(
            source=term,
            kinds=frozenset(kinds[term]),
            count=counts[term],
            score=scores[term],
            example=_shorten(examples[term].source),
            example_translation=_shorten(examples[term].translation),
        )
        for term in ranked[:limit]
    ]
