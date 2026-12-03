"""Hilo de traducción: recibe resultados del OCR y publica sus traducciones.

    OcrWorker ──LatestSlot[OcrResult]──▶ TranslationWorker ──LatestSlot[TranslatedResult]──▶ UI

Por qué un hilo con su propio bucle ``asyncio``:

- Los motores en la nube pasan el 95 % del tiempo esperando a la red; un bucle
  asíncrono lo hace sin bloquear nada y reutiliza la conexión HTTP (keep-alive).
- La interfaz de Qt nunca espera: recibe resultados por el buzón.

Flujo de cada lectura ("japonés y luego traducción"):

1. Se publica al momento con lo que ya esté en caché; lo que falta se muestra en
   japonés. Un diálogo repetido aparece traducido sin esperar.
2. Antes de llamar al motor se mira si el OCR ya publicó algo más nuevo: si el
   texto cambió mientras tanto, se descarta el viejo (no se paga por traducirlo).
3. Se traducen solo los textos que faltan, sin repetidos, en una sola petición,
   con los bloques anteriores como contexto.

Un fallo persistente (clave inválida, sin cuota) desactiva la traducción hasta el
siguiente reinicio, pero el texto japonés se sigue mostrando.

El glosario activo se lee en cada lectura (es una instantánea inmutable): editarlo
no obliga a reiniciar el hilo. La clave de caché de cada frase lleva la huella de
sus términos, así que un término nuevo solo retraduce las frases que lo contienen.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from overlay_translator.core.glossary import EMPTY_GLOSSARY, cache_key_with_terms, merge_terms
from overlay_translator.translators.base import TranslationError, TranslatorUnavailableError
from overlay_translator.utils.timing import LatencyStats, LatencySummary

if TYPE_CHECKING:
    from collections.abc import Callable

    from overlay_translator.core.capture import LatestSlot
    from overlay_translator.core.glossary import Glossary, GlossaryTerm
    from overlay_translator.core.history import HistoryEntry, HistoryStore
    from overlay_translator.ocr.base import OcrResult
    from overlay_translator.translators.base import Translator
    from overlay_translator.translators.cache import CacheStats, TranslationCache
    from overlay_translator.translators.download import DownloadProgress

logger = logging.getLogger(__name__)

type TranslatorFactory = Callable[[DownloadProgress], Translator | None]
"""Crea el motor (``None`` si la traducción está desactivada)."""

_POLL_TIMEOUT_S: Final = 0.2
_NS_PER_MS: Final = 1_000_000


@dataclass(frozen=True, slots=True)
class TranslatedResult:
    """Un resultado del OCR con la traducción de cada bloque (``None`` = pendiente)."""

    ocr: OcrResult
    translations: tuple[str | None, ...]
    engine: str | None = None
    elapsed_ms: float = 0.0
    error: str | None = None
    recorded: tuple[HistoryEntry, ...] = ()
    """Entradas que este resultado añadió al historial."""

    @property
    def complete(self) -> bool:
        """Todas las traducciones están disponibles."""
        return all(text is not None for text in self.translations)

    def display_text(self, index: int) -> str:
        """Traducción del bloque ``index`` o, si aún no está, el texto original."""
        translated = self.translations[index] if index < len(self.translations) else None
        return translated if translated is not None else self.ocr.blocks[index].text


@dataclass(frozen=True, slots=True)
class TranslationStats:
    """Contadores del hilo de traducción."""

    requests: int
    translated: int
    skipped: int
    errors: int
    latency: LatencySummary
    cache: CacheStats


class TranslationWorker(threading.Thread):
    """Traduce cada :class:`OcrResult` y publica :class:`TranslatedResult`."""

    def __init__(
        self,
        translator_factory: TranslatorFactory,
        source: LatestSlot[OcrResult],
        output: LatestSlot[TranslatedResult],
        cache: TranslationCache,
        *,
        context_lines: int = 4,
        history: HistoryStore | None = None,
        glossary: Callable[[], Glossary] | None = None,
    ) -> None:
        super().__init__(name="translation", daemon=True)
        self._history = history
        self._glossary: Callable[[], Glossary] = glossary or (lambda: EMPTY_GLOSSARY)
        self._factory = translator_factory
        self._source = source
        self._output = output
        self._cache = cache
        self._context: deque[str] = deque(maxlen=context_lines)
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()

        self._lock = threading.Lock()
        self._latency = LatencyStats()
        self._engine_name: str | None = None
        self._failure: str | None = None
        self._preparing = False
        self._download: tuple[int, int] | None = None
        self._requests = 0
        self._translated = 0
        self._skipped = 0
        self._errors = 0
        self._last_error: str | None = None

    # ------------------------------------------------------------ API pública
    @property
    def engine_name(self) -> str | None:
        """Nombre del motor, o ``None`` si la traducción está desactivada."""
        with self._lock:
            return self._engine_name

    @property
    def failure(self) -> str | None:
        """Motivo por el que la traducción quedó desactivada."""
        with self._lock:
            return self._failure

    @property
    def last_error(self) -> str | None:
        """Último fallo puntual (se reintenta con la siguiente lectura)."""
        with self._lock:
            return self._last_error

    @property
    def preparing(self) -> bool:
        """El motor aún descarga o carga su modelo."""
        with self._lock:
            return self._preparing

    @property
    def download_progress(self) -> float | None:
        """Fracción descargada del modelo (0-1), o ``None`` si no se está descargando."""
        with self._lock:
            if self._download is None or not self._preparing:
                return None
            done, total = self._download
            return done / total if total else None

    def wait_ready(self, timeout: float | None = None) -> bool:
        """Espera a que el motor esté creado (o haya fallado)."""
        return self._ready_event.wait(timeout)

    def stop(self, timeout: float | None = 5.0) -> None:
        """Pide la parada; una petición en curso se cancela."""
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout)

    def stats(self) -> TranslationStats:
        """Instantánea de los contadores."""
        with self._lock:
            return TranslationStats(
                requests=self._requests,
                translated=self._translated,
                skipped=self._skipped,
                errors=self._errors,
                latency=self._latency.summary(),
                cache=self._cache.stats(),
            )

    # ---------------------------------------------------------------- Hilo
    def run(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception:
            logger.exception("El hilo de traducción se detuvo por un error inesperado")
            with self._lock:
                self._failure = "error interno; revisa el registro"
        finally:
            self._ready_event.set()
            logger.info("Traducción detenida")

    def _on_progress(self, done: int, total: int) -> None:
        with self._lock:
            self._download = (done, total)

    async def _main(self) -> None:
        translator: Translator | None = None
        try:
            translator = self._factory(self._on_progress)
        except TranslatorUnavailableError as error:
            self._disable(str(error))
        with self._lock:
            self._engine_name = translator.name if translator is not None else None
            # Antes de avisar de que está listo: quien espere ya ve «preparando».
            self._preparing = translator is not None
        self._ready_event.set()

        if translator is None:
            await self._run(None, None)
            return
        translator.bind_cache(self._cache)
        logger.info("Traducción iniciada con %s", translator.name)
        async with translator:
            prepare = asyncio.create_task(translator.prepare())
            try:
                await self._run(translator, prepare)
            finally:
                if not prepare.done():
                    prepare.cancel()
                    with contextlib.suppress(asyncio.CancelledError, TranslationError):
                        await prepare

    async def _run(self, translator: Translator | None, prepare: asyncio.Task[None] | None) -> None:
        pending: OcrResult | None = None
        last: OcrResult | None = None
        was_ready = prepare is None
        while not self._stop_event.is_set():
            item = pending or await asyncio.to_thread(self._source.take, _POLL_TIMEOUT_S)
            pending = None
            ready = self._check_prepared(prepare)
            if item is None and ready and not was_ready:
                # El modelo terminó de cargar: traduce lo que ya está en pantalla.
                item = last
            was_ready = ready
            if item is None or self._stop_event.is_set():
                continue
            last = item
            active = translator if ready and self.failure is None else None
            pending = await self._handle(active, item)

    def _check_prepared(self, prepare: asyncio.Task[None] | None) -> bool:
        if prepare is None:
            return True
        if not prepare.done():
            return False
        with self._lock:
            was_preparing = self._preparing
            self._preparing = False
        if was_preparing and not prepare.cancelled():
            error = prepare.exception()
            if error is not None:
                self._disable(str(error))
        return True

    def _disable(self, reason: str) -> None:
        logger.error("Traducción desactivada: %s", reason)
        with self._lock:
            self._failure = reason

    async def _handle(self, translator: Translator | None, item: OcrResult) -> OcrResult | None:
        """Publica ``item`` y lo traduce. Devuelve un resultado más nuevo si llegó antes."""
        texts = [block.text for block in item.blocks]
        key = translator.cache_key if translator is not None else None
        terms, keys = self._glossary_keys(key, texts)
        known = tuple(self._cache.get(keys[t], t) if t in keys else None for t in texts)
        engine = translator.name if translator is not None else None
        if translator is None or key is None or all(t is not None for t in known):
            recorded = self._record(texts, known, translator, terms)
            self._output.put(
                TranslatedResult(item, known, engine=engine, error=self.failure, recorded=recorded)
            )
            self._remember(texts)
            return None
        self._output.put(TranslatedResult(item, known, engine=engine, error=self.failure))

        newer = self._source.take(0)
        if newer is not None:
            with self._lock:
                self._skipped += 1
            return newer

        missing = list(dict.fromkeys(t for t, done in zip(texts, known, strict=True) if not done))
        started = time.perf_counter_ns()
        with self._lock:
            self._requests += 1
        batch_terms = merge_terms(terms[text] for text in missing)
        task = asyncio.ensure_future(
            translator.translate(missing, context=list(self._context), terms=batch_terms)
        )
        while not task.done():
            await asyncio.wait({task}, timeout=_POLL_TIMEOUT_S)
            if self._stop_event.is_set() and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, TranslationError):
                    await task
                return None
        try:
            translated = task.result()
        except TranslatorUnavailableError as error:
            self._disable(str(error))
            self._output.put(TranslatedResult(item, known, engine=engine, error=str(error)))
            return None
        except TranslationError as error:
            logger.warning("Fallo de traducción: %s", error)
            with self._lock:
                self._errors += 1
                self._last_error = str(error)
            self._output.put(TranslatedResult(item, known, engine=engine, error=str(error)))
            return None

        elapsed = time.perf_counter_ns() - started
        found = dict(zip(missing, translated, strict=True))
        for text, translation in found.items():
            self._cache.put(keys[text], text, translation)
        final = tuple(
            cached if cached is not None else found.get(text)
            for cached, text in zip(known, texts, strict=True)
        )
        self._latency.add_ns(elapsed)
        with self._lock:
            self._translated += len(missing)
            self._last_error = None
        self._output.put(
            TranslatedResult(
                item,
                final,
                engine=engine,
                elapsed_ms=elapsed / _NS_PER_MS,
                recorded=self._record(texts, final, translator, terms),
            )
        )
        self._remember(texts)
        return None

    def _glossary_keys(
        self, key: str | None, texts: list[str]
    ) -> tuple[dict[str, tuple[GlossaryTerm, ...]], dict[str, str]]:
        """Términos del glosario de cada texto y su clave de caché (nada si no hay motor)."""
        if key is None:
            return {}, {}
        glossary = self._glossary()
        terms = {text: glossary.find(text) for text in dict.fromkeys(texts)}
        return terms, {text: cache_key_with_terms(key, found) for text, found in terms.items()}

    def _record(
        self,
        texts: list[str],
        translations: tuple[str | None, ...],
        translator: Translator | None,
        terms: dict[str, tuple[GlossaryTerm, ...]],
    ) -> tuple[HistoryEntry, ...]:
        if self._history is None or translator is None:
            return ()
        pairs = [
            (text, translation)
            for text, translation in zip(texts, translations, strict=True)
            if translation is not None
        ]
        pivots = {
            text: middle
            for text, _translation in pairs
            if (middle := translator.intermediate(text, terms.get(text, ()))) is not None
        }
        return tuple(self._history.add(pairs, translator.name, pivots))

    def _remember(self, texts: list[str]) -> None:
        for text in texts:
            if not self._context or self._context[-1] != text:
                self._context.append(text)
