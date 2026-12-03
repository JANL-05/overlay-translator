"""Interfaz común de los motores de traducción.

El resto de la aplicación solo conoce :class:`Translator`: cambiar DeepL por un
modelo local no toca el pipeline ni la interfaz. Los motores son asíncronos
porque los de la nube pasan casi todo el tiempo esperando a la red; el local
ejecuta el modelo en un hilo auxiliar para no bloquear el bucle de eventos.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Self

from overlay_translator.core.glossary import Glossary

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import TracebackType

    from overlay_translator.core.glossary import GlossaryTerm
    from overlay_translator.translators.cache import TranslationCache


class TranslationError(RuntimeError):
    """Fallo puntual (red, límite de peticiones, respuesta inesperada): se reintenta."""


class TranslatorUnavailableError(TranslationError):
    """Fallo que no se arregla reintentando: falta la clave, está mal o no queda cuota."""


class Translator(ABC):
    """Motor que traduce varios textos de una vez.

    ``name`` es el nombre que se muestra al usuario. ``cache_key`` identifica todo
    lo que cambia el resultado (motor, modelo, idiomas): dos motores con la misma
    clave comparten traducciones en la caché.
    """

    def __init__(self, name: str, cache_key: str) -> None:
        self.name = name
        self.cache_key = cache_key
        self._closed = False

    @property
    def closed(self) -> bool:
        """``True`` tras :meth:`aclose`."""
        return self._closed

    async def translate(
        self,
        texts: Sequence[str],
        *,
        context: Sequence[str] = (),
        terms: Sequence[GlossaryTerm] = (),
    ) -> list[str]:
        """Traduce ``texts`` en orden.

        ``context`` son textos previos que no se traducen. ``terms`` son los
        términos del glosario que aparecen en ``texts`` y deben traducirse
        siempre igual.
        """
        if self._closed:
            msg = f"el motor {self.name} está cerrado"
            raise TranslationError(msg)
        if not texts:
            return []
        if terms:
            result = await self._translate_with_terms(list(texts), list(context), tuple(terms))
        else:
            result = await self._translate(list(texts), list(context))
        if len(result) != len(texts):
            msg = f"{self.name} devolvió {len(result)} traducciones para {len(texts)} textos"
            raise TranslationError(msg)
        return result

    def bind_cache(self, cache: TranslationCache) -> None:  # noqa: B027 - opcional
        """Recibe la caché del hilo de traducción. Por defecto no la usa.

        El motor de dos pasos guarda en ella el resultado del primero, para que un
        cambio en el segundo motor no obligue a repetir (y pagar) el primero.
        """

    def intermediate(self, text: str, terms: Sequence[GlossaryTerm] = ()) -> str | None:
        """Traducción intermedia de ``text`` si el motor la tiene; ``None`` si no hay.

        Solo la da el motor de dos pasos; se guarda en el historial junto a la final.
        """
        del text, terms
        return None

    async def prepare(self) -> None:  # noqa: B027 - opcional en las subclases
        """Deja el motor listo (descarga o carga de modelos). Por defecto no hace nada.

        El hilo de traducción lo llama al arrancar para que la primera frase no
        espere a cargar un modelo de cientos de MB.
        """

    async def aclose(self) -> None:
        """Libera conexiones o el modelo cargado. Es idempotente."""
        if not self._closed:
            self._closed = True
            await self._aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    @abstractmethod
    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        """Implementación del motor: tantas traducciones como textos, en orden."""

    async def _translate_with_terms(
        self, texts: list[str], context: list[str], terms: tuple[GlossaryTerm, ...]
    ) -> list[str]:
        """Traduce respetando el glosario.

        Por defecto se sustituye cada término por su traducción antes de
        traducir: funciona con cualquier motor, aunque el resultado puede quedar
        forzado. Los motores que saben proteger texto (DeepL, Google) o seguir
        instrucciones (LLM) lo sobrescriben.
        """
        glossary = Glossary(terms=terms)
        return await self._translate([glossary.replace(text, _target) for text in texts], context)

    async def _aclose(self) -> None:  # noqa: B027 - opcional en las subclases
        """Cierre específico del motor."""


def _target(term: GlossaryTerm) -> str:
    return term.target
