"""Hilo del OCR: recibe fotogramas estables y publica bloques de texto.

Encaja entre dos buzones "el último gana":

    CaptureWorker ──LatestSlot[Frame]──▶ OcrWorker ──LatestSlot[OcrResult]──▶ UI

Si el OCR tarda más que la captura, los fotogramas intermedios se sustituyen en
el buzón en lugar de encolarse: el texto mostrado nunca se queda atrás.
Solo se publica cuando el texto cambia, para no repintar ni retraducir lo mismo.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from overlay_translator.config.languages import can_be_vertical, uses_furigana
from overlay_translator.core.models import Region
from overlay_translator.ocr.base import OcrError, OcrResult, TextLine
from overlay_translator.ocr.colors import estimate_colors
from overlay_translator.ocr.postprocess import build_blocks
from overlay_translator.ocr.preprocess import PreprocessConfig, preprocess
from overlay_translator.utils.timing import LatencyStats, LatencySummary

if TYPE_CHECKING:
    from collections.abc import Callable

    from overlay_translator.config.settings import OcrSettings
    from overlay_translator.core.capture import LatestSlot
    from overlay_translator.core.models import Frame
    from overlay_translator.ocr.base import OcrEngine

logger = logging.getLogger(__name__)

_POLL_TIMEOUT_S: Final = 0.2
_ERROR_BACKOFF_S: Final = 0.5
_NS_PER_MS: Final = 1_000_000


@dataclass(frozen=True, slots=True)
class OcrStats:
    """Contadores del hilo de OCR."""

    processed: int
    published: int
    unchanged: int
    errors: int
    latency: LatencySummary


def to_screen(line: TextLine, region: Region, scale: float) -> TextLine:
    """Pasa una caja relativa a la imagen (quizá escalada) a coordenadas de pantalla."""
    box = line.box
    left = region.left + round(box.left / scale)
    top = region.top + round(box.top / scale)
    right = region.left + max(round(box.right / scale), round(box.left / scale) + 1)
    bottom = region.top + max(round(box.bottom / scale), round(box.top / scale) + 1)
    return TextLine(
        text=line.text,
        box=Region.from_ltrb(left, top, right, bottom),
        score=line.score,
        orientation=line.orientation,
    )


class OcrWorker(threading.Thread):
    """Ejecuta preprocesado → motor → posprocesado en su propio hilo."""

    def __init__(
        self,
        engine_factory: Callable[[], OcrEngine],
        source: LatestSlot[Frame],
        output: LatestSlot[OcrResult],
        settings: OcrSettings,
        *,
        language: str = "ja",
    ) -> None:
        super().__init__(name="ocr", daemon=True)
        # Furigana y texto vertical solo existen en japonés (y chino/coreano en vertical):
        # en otros idiomas esas reglas solo podrían quitar o girar texto válido.
        self._remove_furigana = settings.filter_furigana and uses_furigana(language)
        self._vertical = can_be_vertical(language)
        self._engine_factory = engine_factory
        self._source = source
        self._output = output
        self._settings = settings
        self._preprocess = PreprocessConfig.from_settings(settings)
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._failure: BaseException | None = None
        self._engine_name: str | None = None
        self._last_published: tuple[Region, str] | None = None

        self._latency = LatencyStats()
        self._lock = threading.Lock()
        self._processed = 0
        self._published = 0
        self._unchanged = 0
        self._errors = 0

    # ------------------------------------------------------------ API pública
    @property
    def failure(self) -> BaseException | None:
        """Error que impidió crear el motor o detuvo el hilo."""
        return self._failure

    @property
    def engine_name(self) -> str | None:
        """Nombre del motor, cuando ya está creado."""
        return self._engine_name

    def wait_ready(self, timeout: float | None = None) -> bool:
        """Espera a que el motor esté creado (o haya fallado)."""
        return self._ready_event.wait(timeout)

    def stop(self, timeout: float | None = 5.0) -> None:
        """Pide la parada y espera; una lectura en curso termina antes de salir."""
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout)

    def stats(self) -> OcrStats:
        """Instantánea de los contadores."""
        with self._lock:
            return OcrStats(
                processed=self._processed,
                published=self._published,
                unchanged=self._unchanged,
                errors=self._errors,
                latency=self._latency.summary(),
            )

    # ---------------------------------------------------------------- Hilo
    def run(self) -> None:
        try:
            engine = self._engine_factory()
        except BaseException as exc:
            self._failure = exc
            logger.exception("No se pudo crear el motor OCR")
            self._ready_event.set()
            return

        self._engine_name = engine.name
        self._ready_event.set()
        logger.info("OCR iniciado con %s", engine.name)
        try:
            self._loop(engine)
        except BaseException as exc:
            self._failure = exc
            logger.exception("El hilo de OCR se detuvo por un error inesperado")
        finally:
            engine.close()
            logger.info("OCR detenido")

    def _loop(self, engine: OcrEngine) -> None:
        while not self._stop_event.is_set():
            frame = self._source.take(timeout=_POLL_TIMEOUT_S)
            if frame is None or self._stop_event.is_set():
                continue
            try:
                result = self.process(engine, frame)
            except OcrError:
                with self._lock:
                    self._errors += 1
                logger.exception("Error de OCR en el fotograma %d", frame.sequence)
                self._stop_event.wait(_ERROR_BACKOFF_S)
                continue
            self._publish(result)

    def process(self, engine: OcrEngine, frame: Frame) -> OcrResult:
        """Procesa un fotograma de forma síncrona (también lo usan las pruebas)."""
        started = time.perf_counter_ns()
        prepared = preprocess(frame.image, self._preprocess)
        raw_lines = engine.recognize(prepared.image)
        lines = [to_screen(line, frame.region, prepared.scale) for line in raw_lines]
        blocks = build_blocks(
            lines,
            min_score=self._settings.min_score,
            remove_furigana=self._remove_furigana,
            vertical=self._vertical,
        )
        blocks = tuple(
            replace(block, colors=estimate_colors(frame.image, block.box, frame.region))
            for block in blocks
        )
        elapsed = time.perf_counter_ns() - started
        self._latency.add_ns(elapsed)
        with self._lock:
            self._processed += 1
        return OcrResult(
            blocks=blocks,
            region=frame.region,
            frame_sequence=frame.sequence,
            captured_at_ns=frame.captured_at_ns,
            elapsed_ms=elapsed / _NS_PER_MS,
            engine=engine.name,
        )

    def _publish(self, result: OcrResult) -> None:
        signature = (result.region, result.text)
        if signature == self._last_published:
            with self._lock:
                self._unchanged += 1
            return
        self._last_published = signature
        self._output.put(result)
        with self._lock:
            self._published += 1
        logger.debug("OCR %.0f ms: %r", result.elapsed_ms, result.text)
