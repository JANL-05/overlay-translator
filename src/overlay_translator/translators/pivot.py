"""Traducción en dos pasos a través de un idioma intermedio (japonés → inglés → español).

Por qué un motor compuesto y no lógica en el hilo de traducción: para el resto de
la aplicación sigue siendo un :class:`Translator` con un nombre, una clave de caché
y un ``translate``. El hilo, la caché de frases finales y el glosario no cambian.

Decisiones:

- **El primer paso se guarda en la caché con la clave de su motor** (más la huella
  de los términos del glosario). Cambiar el motor del segundo paso no repite el
  primero, que suele ser el caro (un LLM), y el modo directo japonés → inglés
  comparte esas traducciones.
- **El glosario se aplica en el primer paso**; en el segundo se pide conservar las
  traducciones de los términos (``destino → destino``). Las traducciones del
  glosario ya están en el idioma final, así que llegan intactas al final.
- **El contexto del segundo paso** son las versiones intermedias de las frases
  anteriores que el motor recuerda; las que no conoce se omiten.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from typing import TYPE_CHECKING, Final

from overlay_translator.core.glossary import Glossary, GlossaryTerm, cache_key_with_terms
from overlay_translator.translators.base import Translator

if TYPE_CHECKING:
    from collections.abc import Sequence

    from overlay_translator.translators.cache import TranslationCache

RECENT_INTERMEDIATES: Final = 256
"""Frases cuya versión intermedia se recuerda para el contexto y el historial."""


def keep_terms(terms: Sequence[GlossaryTerm]) -> tuple[GlossaryTerm, ...]:
    """Términos para el segundo paso: cada traducción del glosario se conserva tal cual."""
    kept: dict[str, GlossaryTerm] = {}
    for term in terms:
        key = term.target.casefold()
        if term.target.strip() and key not in kept:
            kept[key] = GlossaryTerm(term.target, term.target, term.note)
    return tuple(kept.values())


class PivotTranslator(Translator):
    """Encadena ``first`` (origen → intermedio) y ``second`` (intermedio → destino)."""

    def __init__(
        self, first: Translator, second: Translator, *, memory: int = RECENT_INTERMEDIATES
    ) -> None:
        super().__init__(
            f"{first.name} → {second.name}",
            f"pivot[{first.cache_key}][{second.cache_key}]",
        )
        self.first = first
        self.second = second
        self._cache: TranslationCache | None = None
        self._recent: OrderedDict[str, str] = OrderedDict()
        self._memory = memory

    def bind_cache(self, cache: TranslationCache) -> None:
        self._cache = cache
        self.first.bind_cache(cache)
        self.second.bind_cache(cache)

    def intermediate(self, text: str, terms: Sequence[GlossaryTerm] = ()) -> str | None:
        """Versión intermedia recordada o guardada en la caché."""
        if text in self._recent:
            return self._recent[text]
        if self._cache is None:
            return None
        return self._cache.peek(cache_key_with_terms(self.first.cache_key, terms), text)

    async def prepare(self) -> None:
        # Los dos a la vez: si ambos descargan o cargan modelos, no se esperan.
        await asyncio.gather(self.first.prepare(), self.second.prepare())

    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        return await self._steps(texts, context, ())

    async def _translate_with_terms(
        self, texts: list[str], context: list[str], terms: tuple[GlossaryTerm, ...]
    ) -> list[str]:
        return await self._steps(texts, context, terms)

    async def _steps(
        self, texts: list[str], context: list[str], terms: tuple[GlossaryTerm, ...]
    ) -> list[str]:
        middle = await self._first_step(texts, context, terms)
        previous = [self._recent[line] for line in context if line in self._recent]
        found = Glossary(terms=keep_terms(terms)) if terms else None
        kept = (
            tuple({t.source: t for line in middle for t in found.find(line)}.values())
            if found is not None
            else ()
        )
        return await self.second.translate(middle, context=previous, terms=kept)

    async def _first_step(
        self, texts: list[str], context: list[str], terms: tuple[GlossaryTerm, ...]
    ) -> list[str]:
        glossary = Glossary(terms=terms) if terms else None
        keys = {
            text: cache_key_with_terms(
                self.first.cache_key, glossary.find(text) if glossary is not None else ()
            )
            for text in texts
        }
        known = {
            text: cached
            for text in texts
            if self._cache is not None and (cached := self._cache.get(keys[text], text)) is not None
        }
        missing = [text for text in dict.fromkeys(texts) if text not in known]
        if missing:
            translated = await self.first.translate(missing, context=context, terms=terms)
            for text, result in zip(missing, translated, strict=True):
                known[text] = result
                if self._cache is not None:
                    self._cache.put(keys[text], text, result)
        for text in texts:
            self._remember(text, known[text])
        return [known[text] for text in texts]

    def _remember(self, text: str, middle: str) -> None:
        self._recent[text] = middle
        self._recent.move_to_end(text)
        while len(self._recent) > self._memory:
            self._recent.popitem(last=False)

    async def _aclose(self) -> None:
        try:
            await self.first.aclose()
        finally:
            await self.second.aclose()
