"""Pruebas del hilo de traducción."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import pytest

from overlay_translator.core.capture import LatestSlot
from overlay_translator.core.database import Database
from overlay_translator.core.glossary import Glossary, GlossaryTerm
from overlay_translator.core.history import HistoryStore
from overlay_translator.translators.base import TranslationError, TranslatorUnavailableError
from overlay_translator.translators.cache import TranslationCache
from overlay_translator.translators.pivot import PivotTranslator
from overlay_translator.translators.worker import TranslatedResult, TranslationWorker
from tests.fakes import FakeTranslator, ocr_result

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from overlay_translator.ocr.base import OcrResult
    from overlay_translator.translators.base import Translator
    from overlay_translator.translators.download import DownloadProgress

TIMEOUT_S = 3.0


class Pipeline:
    """Hilo de traducción conectado a dos buzones para las pruebas."""

    def __init__(
        self,
        translator: Translator | None,
        *,
        cache: TranslationCache | None = None,
        factory: Callable[[DownloadProgress], Translator | None] | None = None,
        history: HistoryStore | None = None,
        glossary: Callable[[], Glossary] | None = None,
    ) -> None:
        self.source: LatestSlot[OcrResult] = LatestSlot()
        self.output: LatestSlot[TranslatedResult] = LatestSlot()
        self.cache = cache or TranslationCache()
        self.worker = TranslationWorker(
            factory or (lambda _progress: translator),
            self.source,
            self.output,
            self.cache,
            context_lines=2,
            history=history,
            glossary=glossary,
        )

    def next(self) -> TranslatedResult:
        item = self.output.take(TIMEOUT_S)
        assert item is not None, "el hilo no publicó nada"
        return item

    def until(self, predicate: Callable[[TranslatedResult], bool]) -> TranslatedResult:
        deadline = time.monotonic() + TIMEOUT_S
        while time.monotonic() < deadline:
            item = self.output.take(0.1)
            if item is not None and predicate(item):
                return item
        pytest.fail("no llegó el resultado esperado")


@pytest.fixture
def make_pipeline() -> Iterator[Callable[..., Pipeline]]:
    created: list[Pipeline] = []

    def make(translator: Translator | None, **kwargs: object) -> Pipeline:
        pipeline = Pipeline(translator, **kwargs)  # type: ignore[arg-type]
        pipeline.worker.start()
        assert pipeline.worker.wait_ready(TIMEOUT_S)
        created.append(pipeline)
        return pipeline

    yield make
    for pipeline in created:
        pipeline.worker.stop()
        assert not pipeline.worker.is_alive()


def test_publishes_original_first_then_translation(
    make_pipeline: Callable[..., Pipeline],
) -> None:
    pipeline = make_pipeline(FakeTranslator())
    pipeline.source.put(ocr_result("村長", "こんにちは"))

    final = pipeline.until(lambda r: r.complete)

    assert final.translations == ("[es] 村長", "[es] こんにちは")
    assert final.engine == "Fake"
    assert final.display_text(1) == "[es] こんにちは"


def test_pending_result_shows_japanese(make_pipeline: Callable[..., Pipeline]) -> None:
    gate = threading.Event()
    pipeline = make_pipeline(FakeTranslator(gate=gate))
    pipeline.source.put(ocr_result("こんにちは"))

    pending = pipeline.next()
    gate.set()

    assert pending.translations == (None,)
    assert not pending.complete
    assert pending.display_text(0) == "こんにちは"
    assert pipeline.until(lambda r: r.complete).translations == ("[es] こんにちは",)


def test_cached_texts_are_not_translated_again(make_pipeline: Callable[..., Pipeline]) -> None:
    translator = FakeTranslator()
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result("はい", "いいえ", sequence=1))
    pipeline.until(lambda r: r.complete)

    pipeline.source.put(ocr_result("はい", "次へ", sequence=2))
    final = pipeline.until(lambda r: r.complete and r.ocr.frame_sequence == 2)

    assert final.translations == ("[es] はい", "[es] 次へ")
    assert translator.calls[-1][0] == ["次へ"]
    assert pipeline.worker.stats().cache.hits >= 1


def test_fully_cached_result_is_complete_immediately(
    make_pipeline: Callable[..., Pipeline],
) -> None:
    cache = TranslationCache()
    cache.put("fake:ja>es", "はい", "Sí")
    translator = FakeTranslator()
    pipeline = make_pipeline(translator, cache=cache)
    pipeline.source.put(ocr_result("はい"))

    first = pipeline.next()

    assert first.translations == ("Sí",)
    assert translator.calls == []


def test_duplicate_texts_sent_once(make_pipeline: Callable[..., Pipeline]) -> None:
    translator = FakeTranslator()
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result("はい", "はい"))

    final = pipeline.until(lambda r: r.complete)

    assert final.translations == ("[es] はい", "[es] はい")
    assert translator.calls == [(["はい"], [])]


def test_previous_blocks_sent_as_context(make_pipeline: Callable[..., Pipeline]) -> None:
    translator = FakeTranslator()
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result("一", "二", sequence=1))
    pipeline.until(lambda r: r.complete)
    pipeline.source.put(ocr_result("三", sequence=2))
    pipeline.until(lambda r: r.complete and r.ocr.frame_sequence == 2)

    assert translator.calls[-1] == (["三"], ["一", "二"])


def test_stale_result_is_skipped(make_pipeline: Callable[..., Pipeline]) -> None:
    gate = threading.Event()
    translator = FakeTranslator(gate=gate)
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result("古い", sequence=1))
    pipeline.until(lambda r: r.ocr.frame_sequence == 1)
    # Mientras se traduce el primero llegan dos más: solo se traduce el último.
    pipeline.source.put(ocr_result("中間", sequence=2))
    pipeline.source.put(ocr_result("新しい", sequence=3))
    gate.set()

    final = pipeline.until(lambda r: r.complete and r.ocr.frame_sequence == 3)

    assert final.translations == ("[es] 新しい",)
    assert ["中間"] not in [call[0] for call in translator.calls]


def test_transient_error_keeps_translating(make_pipeline: Callable[..., Pipeline]) -> None:
    translator = FakeTranslator(errors=[TranslationError("red caída")])
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result("一", sequence=1))
    failed = pipeline.until(lambda r: r.error is not None)
    pipeline.source.put(ocr_result("二", sequence=2))
    final = pipeline.until(lambda r: r.complete and r.ocr.frame_sequence == 2)

    assert failed.error == "red caída"
    assert failed.display_text(0) == "一"
    assert final.translations == ("[es] 二",)
    stats = pipeline.worker.stats()
    assert stats.errors == 1
    assert pipeline.worker.failure is None
    assert pipeline.worker.last_error is None


def test_persistent_error_disables_translation(make_pipeline: Callable[..., Pipeline]) -> None:
    translator = FakeTranslator(errors=[TranslatorUnavailableError("clave inválida")])
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result("一", sequence=1))
    pipeline.until(lambda r: r.error is not None)
    pipeline.source.put(ocr_result("二", sequence=2))
    after = pipeline.until(lambda r: r.ocr.frame_sequence == 2)

    assert pipeline.worker.failure == "clave inválida"
    assert after.translations == (None,)
    assert after.display_text(0) == "二"
    assert len(translator.calls) == 1


def test_factory_failure_passes_ocr_through(make_pipeline: Callable[..., Pipeline]) -> None:
    def failing(_progress: DownloadProgress) -> Translator:
        msg = "falta la clave"
        raise TranslatorUnavailableError(msg)

    pipeline = make_pipeline(None, factory=failing)
    pipeline.source.put(ocr_result("一"))

    result = pipeline.next()

    assert pipeline.worker.failure == "falta la clave"
    assert result.error == "falta la clave"
    assert result.display_text(0) == "一"


def test_disabled_translation_passes_ocr_through(
    make_pipeline: Callable[..., Pipeline],
) -> None:
    pipeline = make_pipeline(None)
    pipeline.source.put(ocr_result("一"))

    result = pipeline.next()

    assert pipeline.worker.engine_name is None
    assert result.translations == (None,)
    assert result.error is None


def test_translates_current_screen_once_model_is_ready(
    make_pipeline: Callable[..., Pipeline],
) -> None:
    translator = FakeTranslator()
    translator.release_prepare.clear()
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result("一"))

    while_loading = pipeline.next()
    assert pipeline.worker.preparing
    translator.release_prepare.set()
    final = pipeline.until(lambda r: r.complete)

    assert while_loading.translations == (None,)
    assert final.translations == ("[es] 一",)
    assert not pipeline.worker.preparing


def test_prepare_failure_disables_translation(make_pipeline: Callable[..., Pipeline]) -> None:
    translator = FakeTranslator(prepare_error=TranslatorUnavailableError("sin espacio"))
    pipeline = make_pipeline(translator)
    deadline = time.monotonic() + TIMEOUT_S
    while pipeline.worker.preparing and time.monotonic() < deadline:
        pipeline.source.put(ocr_result("一"))
        pipeline.output.take(0.1)

    assert pipeline.worker.failure == "sin espacio"
    assert translator.calls == []


def test_empty_screen_publishes_empty_result(make_pipeline: Callable[..., Pipeline]) -> None:
    translator = FakeTranslator()
    pipeline = make_pipeline(translator)
    pipeline.source.put(ocr_result())

    result = pipeline.next()

    assert result.translations == ()
    assert result.complete
    assert translator.calls == []


def test_stop_cancels_slow_translation() -> None:
    gate = threading.Event()
    translator = FakeTranslator(gate=gate)
    pipeline = Pipeline(translator)
    pipeline.worker.start()
    pipeline.source.put(ocr_result("一"))
    pipeline.next()

    started = time.monotonic()
    pipeline.worker.stop(timeout=TIMEOUT_S)

    assert not pipeline.worker.is_alive()
    assert time.monotonic() - started < 1.5
    assert translator.closed


def test_download_progress_reported() -> None:
    captured: list[DownloadProgress] = []
    translator = FakeTranslator()
    translator.release_prepare.clear()

    def factory(progress: DownloadProgress) -> Translator:
        captured.append(progress)
        return translator

    pipeline = Pipeline(None, factory=factory)
    pipeline.worker.start()
    try:
        assert pipeline.worker.wait_ready(TIMEOUT_S)
        captured[0](25, 100)
        assert pipeline.worker.download_progress == pytest.approx(0.25)
        translator.release_prepare.set()
        pipeline.source.put(ocr_result("一"))
        pipeline.until(lambda r: r.complete)
        assert pipeline.worker.download_progress is None
    finally:
        pipeline.worker.stop()


def test_completed_translations_are_recorded(make_pipeline: Callable[..., Pipeline]) -> None:
    db = Database(None)
    history = HistoryStore(db)
    cache = TranslationCache()
    cache.put("fake:ja>es", "はい", "Sí")
    try:
        pipeline = make_pipeline(FakeTranslator(), cache=cache, history=history)
        pipeline.source.put(ocr_result("はい", sequence=1))
        cached = pipeline.until(lambda r: r.complete)
        pipeline.source.put(ocr_result("はい", "次へ", sequence=2))
        final = pipeline.until(lambda r: r.complete and r.ocr.frame_sequence == 2)

        assert [e.source for e in cached.recorded] == ["はい"]
        assert [(e.source, e.translation) for e in final.recorded] == [("次へ", "[es] 次へ")]
        assert [e.engine for e in history.recent()] == ["Fake", "Fake"]
    finally:
        db.close()


def test_untranslated_results_are_not_recorded(make_pipeline: Callable[..., Pipeline]) -> None:
    db = Database(None)
    history = HistoryStore(db)
    try:
        pipeline = make_pipeline(None, history=history)
        pipeline.source.put(ocr_result("一"))
        assert pipeline.next().recorded == ()
        assert history.count() == 0
    finally:
        db.close()


def test_glossary_terms_reach_engine_and_change_cache_key(
    make_pipeline: Callable[..., Pipeline],
) -> None:
    translator = FakeTranslator()
    current = [Glossary()]
    pipeline = make_pipeline(translator, glossary=lambda: current[0])
    pipeline.source.put(ocr_result("桜が来た", "はい", sequence=1))
    first = pipeline.until(lambda r: r.complete)
    assert first.translations == ("[es] 桜が来た", "[es] はい")

    current[0] = Glossary("Juego", (GlossaryTerm("桜", "Sakura"),))
    pipeline.source.put(ocr_result("桜が来た", "はい", sequence=2))
    second = pipeline.until(lambda r: r.complete and r.ocr.frame_sequence == 2)

    # Solo se retraduce la frase con el término; «はい» sigue en caché.
    assert second.translations == ("[es] Sakuraが来た", "[es] はい")
    assert translator.calls[-1][0] == ["Sakuraが来た"]


def test_pivot_intermediate_is_recorded(make_pipeline: Callable[..., Pipeline]) -> None:
    db = Database(None)
    history = HistoryStore(db)
    cache = TranslationCache()
    first = FakeTranslator()
    first.cache_key = "fake:ja>en"
    translator = PivotTranslator(first, FakeTranslator())
    try:
        pipeline = make_pipeline(translator, cache=cache, history=history)
        pipeline.source.put(ocr_result("はい"))
        result = pipeline.until(lambda r: r.complete)

        assert result.translations == ("[es] [es] はい",)
        assert result.engine == "Fake → Fake"
        assert [(e.source, e.pivot) for e in result.recorded] == [("はい", "[es] はい")]
        assert cache.peek("fake:ja>en", "はい") == "[es] はい"
    finally:
        db.close()
