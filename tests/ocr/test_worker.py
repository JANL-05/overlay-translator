"""Pruebas del hilo de OCR con un motor simulado."""

from __future__ import annotations

import threading

import pytest

from overlay_translator.config.settings import OcrSettings
from overlay_translator.core.capture import LatestSlot
from overlay_translator.core.models import Frame, Region
from overlay_translator.ocr.base import (
    OcrEngine,
    OcrEngineUnavailableError,
    OcrError,
    OcrImage,
    OcrResult,
    TextLine,
)
from overlay_translator.ocr.worker import OcrWorker, to_screen
from tests.fakes import FakeOcrEngine, solid_image

REGION = Region(100, 200, 64, 32)


def make_frame(value: int, sequence: int, region: Region = REGION) -> Frame:
    return Frame(
        image=solid_image(region, value),
        region=region,
        captured_at_ns=sequence,
        sequence=sequence,
        backend="test",
    )


def make_worker(
    engine_factory: object = FakeOcrEngine, settings: OcrSettings | None = None
) -> tuple[OcrWorker, LatestSlot[Frame], LatestSlot[OcrResult]]:
    source: LatestSlot[Frame] = LatestSlot()
    output: LatestSlot[OcrResult] = LatestSlot()
    worker = OcrWorker(engine_factory, source, output, settings or OcrSettings())  # type: ignore[arg-type]
    return worker, source, output


def test_to_screen_offsets_and_unscales() -> None:
    raw = TextLine("x", Region(20, 10, 40, 20), 0.9)
    assert to_screen(raw, REGION, 2.0).box == Region(110, 205, 20, 10)


def test_process_places_blocks_on_screen() -> None:
    worker, _, _ = make_worker()
    engine = FakeOcrEngine()
    result = worker.process(engine, make_frame(60, 1))
    assert result.region == REGION
    assert result.engine == "fake-ocr"
    assert len(result.blocks) == 1
    assert result.blocks[0].box == Region(101, 201, 62, 30)
    assert result.frame_sequence == 1


def test_publishes_only_when_text_changes() -> None:
    worker, source, output = make_worker()
    worker.start()
    try:
        assert worker.wait_ready(2.0)
        source.put(make_frame(60, 1))
        first = output.take(timeout=2.0)
        assert first is not None
        source.put(make_frame(60, 2))
        source.put(make_frame(120, 3))
        second = output.take(timeout=2.0)
        assert second is not None
        assert second.text != first.text
    finally:
        worker.stop()
    stats = worker.stats()
    assert stats.published == 2
    assert stats.processed >= 2


def test_same_text_in_new_region_is_published() -> None:
    worker, source, output = make_worker()
    worker.start()
    try:
        assert worker.wait_ready(2.0)
        source.put(make_frame(60, 1))
        assert output.take(timeout=2.0) is not None
        other = Region(0, 0, 64, 32)
        source.put(make_frame(60, 2, other))
        result = output.take(timeout=2.0)
        assert result is not None
        assert result.region == other
    finally:
        worker.stop()


def test_engine_is_created_and_closed_in_worker_thread() -> None:
    engines: list[FakeOcrEngine] = []

    def factory() -> OcrEngine:
        engines.append(FakeOcrEngine())
        return engines[-1]

    worker, _, _ = make_worker(factory)
    worker.start()
    assert worker.wait_ready(2.0)
    worker.stop()
    assert engines[0].thread_id != threading.get_ident()
    assert engines[0].closed
    assert worker.engine_name == "fake-ocr"


def test_factory_failure_is_reported() -> None:
    def factory() -> OcrEngine:
        msg = "sin modelo"
        raise OcrEngineUnavailableError(msg)

    worker, _, _ = make_worker(factory)
    worker.start()
    assert worker.wait_ready(2.0)
    worker.join(2.0)
    assert isinstance(worker.failure, OcrEngineUnavailableError)
    assert not worker.is_alive()


def test_recognition_errors_are_counted_and_survived() -> None:
    worker, source, _ = make_worker(lambda: FakeOcrEngine(fail_with=OcrError("boom")))
    worker.start()
    try:
        assert worker.wait_ready(2.0)
        source.put(make_frame(60, 1))
        deadline = threading.Event()
        for _ in range(40):
            if worker.stats().errors:
                break
            deadline.wait(0.05)
        assert worker.stats().errors == 1
        assert worker.is_alive()
    finally:
        worker.stop()


@pytest.mark.parametrize("upscale", [1.0, 2.0])
def test_upscale_keeps_screen_coordinates(upscale: float) -> None:
    worker, _, _ = make_worker(settings=OcrSettings(upscale=upscale))
    result = worker.process(FakeOcrEngine(), make_frame(60, 1))
    box = result.blocks[0].box
    assert REGION.contains(box)


def test_language_controls_furigana_and_vertical_rules() -> None:
    class Scripted(FakeOcrEngine):
        def _recognize(self, image: OcrImage) -> list[TextLine]:
            return [
                TextLine("まおう", Region(10, 5, 60, 12), 0.9),
                TextLine("魔王", Region(10, 20, 60, 30), 0.9),
            ]

    frame = make_frame(0, 1, Region(0, 0, 100, 80))
    engine = Scripted()
    japanese = OcrWorker(lambda: engine, LatestSlot(), LatestSlot(), OcrSettings())
    english = OcrWorker(lambda: engine, LatestSlot(), LatestSlot(), OcrSettings(), language="en")

    assert [b.text for b in japanese.process(engine, frame).blocks] == ["魔王"]
    assert "まおう" in english.process(engine, frame).blocks[0].text
