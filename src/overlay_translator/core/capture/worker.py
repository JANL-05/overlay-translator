"""Hilo de captura: obtiene fotogramas a ritmo fijo y publica solo los que cambian."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from overlay_translator.core.capture.base import CaptureError
from overlay_translator.core.frame_diff import FrameChangeDetector
from overlay_translator.utils.timing import LatencyStats, LatencySummary

if TYPE_CHECKING:
    from collections.abc import Callable

    from overlay_translator.core.capture.base import CaptureBackend
    from overlay_translator.core.models import Frame, Region

logger = logging.getLogger(__name__)

_MAX_BACKOFF_S: Final = 1.0
_BASE_BACKOFF_S: Final = 0.05
_LOG_EVERY_N_ERRORS: Final = 100


class LatestSlot[T]:
    """Buzón de un solo elemento en el que el último en llegar gana.

    Une un productor rápido (captura) con un consumidor lento (OCR) sin acumular
    latencia: si el consumidor no recogió el elemento anterior, se sustituye y se
    contabiliza como descartado. Una cola normal haría que el OCR procesara
    pantallas cada vez más antiguas.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._item: T | None = None
        self._dropped = 0

    def put(self, item: T) -> None:
        """Deposita ``item``, reemplazando el anterior si nadie lo recogió."""
        with self._condition:
            if self._item is not None:
                self._dropped += 1
            self._item = item
            self._condition.notify()

    def take(self, timeout: float | None = None) -> T | None:
        """Retira el elemento, esperando hasta ``timeout`` segundos. ``None`` si no llegó."""
        with self._condition:
            if not self._condition.wait_for(lambda: self._item is not None, timeout):
                return None
            item = self._item
            self._item = None
            return item

    @property
    def dropped(self) -> int:
        """Elementos reemplazados antes de que el consumidor los recogiera."""
        with self._condition:
            return self._dropped


@dataclass(frozen=True, slots=True)
class CaptureStats:
    """Instantánea de las métricas del hilo de captura.

    Attributes:
        grabs: Llamadas al backend.
        new_frames: Capturas que devolvieron un fotograma (no ``None``).
        changed_frames: Fotogramas que el detector consideró distintos.
        published: Fotogramas entregados al consumidor tras estabilizarse.
        errors: Errores de captura recuperables.
        grab_latency: Latencia de cada llamada al backend.
    """

    grabs: int
    new_frames: int
    changed_frames: int
    published: int
    forced: int
    """Publicaciones hechas sin que la imagen se estabilizara (límite ``max_wait_s``)."""
    errors: int
    grab_latency: LatencySummary


class CaptureWorker(threading.Thread):
    """Ejecuta la captura en un hilo propio con un ritmo objetivo.

    Además de descartar fotogramas idénticos, espera a que la imagen se
    **estabilice** durante ``settle_time_s`` antes de publicarla. En los juegos, el
    texto de los diálogos suele aparecer letra a letra; sin esta espera se
    lanzaría el OCR en cada letra nueva.

    La espera tiene un límite, ``max_wait_s``: en un juego con animación (personajes
    que se mueven, partículas, un fondo animado) la región cambia en *todos* los
    fotogramas y nunca llegaría a estabilizarse, así que el OCR no recibiría nada.
    Pasado ese tiempo se publica el último fotograma aunque siga cambiando. ``0``
    desactiva el límite.

    El backend se construye dentro del hilo mediante ``backend_factory`` porque
    GDI y COM ligan sus recursos al hilo que los crea.
    """

    def __init__(
        self,
        backend_factory: Callable[[], CaptureBackend],
        region: Region,
        output: LatestSlot[Frame],
        *,
        target_fps: float = 30.0,
        settle_time_s: float = 0.15,
        max_wait_s: float = 1.0,
        detector: FrameChangeDetector | None = None,
    ) -> None:
        if target_fps <= 0:
            msg = "target_fps debe ser > 0"
            raise ValueError(msg)
        if settle_time_s < 0:
            msg = "settle_time_s debe ser >= 0"
            raise ValueError(msg)
        if max_wait_s < 0:
            msg = "max_wait_s debe ser >= 0"
            raise ValueError(msg)
        super().__init__(name="capture", daemon=True)
        self._backend_factory = backend_factory
        self._output = output
        self._interval_s = 1.0 / target_fps
        self._settle_time_s = settle_time_s
        self._max_wait_s = max_wait_s
        self._detector = detector or FrameChangeDetector()

        self._region = region
        self._region_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._failure: BaseException | None = None
        self._backend_name: str | None = None

        self._latency = LatencyStats()
        self._counters_lock = threading.Lock()
        self._grabs = 0
        self._new_frames = 0
        self._changed_frames = 0
        self._published = 0
        self._forced = 0
        self._errors = 0

    # ------------------------------------------------------------ API pública

    @property
    def region(self) -> Region:
        """Región que se está capturando."""
        with self._region_lock:
            return self._region

    def set_region(self, region: Region) -> None:
        """Cambia la región. El detector se reinicia en la siguiente iteración."""
        with self._region_lock:
            self._region = region

    @property
    def failure(self) -> BaseException | None:
        """Excepción que detuvo el hilo, si la hubo."""
        return self._failure

    @property
    def backend_name(self) -> str | None:
        """Nombre del backend en uso, disponible tras :meth:`wait_ready`."""
        return self._backend_name

    def wait_ready(self, timeout: float | None = None) -> bool:
        """Espera a que el backend esté creado (o haya fallado al crearse)."""
        return self._ready_event.wait(timeout)

    def stop(self, timeout: float | None = 2.0) -> None:
        """Pide al hilo que termine y espera a que lo haga."""
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout)

    def stats(self) -> CaptureStats:
        """Métricas acumuladas hasta ahora."""
        with self._counters_lock:
            return CaptureStats(
                grabs=self._grabs,
                new_frames=self._new_frames,
                changed_frames=self._changed_frames,
                published=self._published,
                forced=self._forced,
                errors=self._errors,
                grab_latency=self._latency.summary(),
            )

    # ------------------------------------------------------------ hilo

    def run(self) -> None:
        try:
            backend = self._backend_factory()
        except BaseException as exc:
            self._failure = exc
            logger.exception("No se pudo crear el backend de captura")
            self._ready_event.set()
            return

        self._backend_name = backend.name
        self._ready_event.set()
        logger.info("Captura iniciada con backend %s", backend.name)
        try:
            self._loop(backend)
        except BaseException as exc:
            self._failure = exc
            logger.exception("El hilo de captura se detuvo por un error inesperado")
        finally:
            backend.close()
            logger.info("Captura detenida")

    def _loop(self, backend: CaptureBackend) -> None:
        active_region = self.region
        pending: Frame | None = None
        last_change_at = 0.0
        waiting_since = 0.0
        warned_animation = False
        consecutive_errors = 0
        next_tick = time.perf_counter()

        while not self._stop_event.is_set():
            region = self.region
            if region != active_region:
                active_region = region
                pending = None
                warned_animation = False
                self._detector.reset()

            started_ns = time.perf_counter_ns()
            try:
                frame = backend.grab(region)
            except CaptureError as exc:
                consecutive_errors += 1
                self._count_error(exc, consecutive_errors)
                self._stop_event.wait(
                    min(_MAX_BACKOFF_S, _BASE_BACKOFF_S * 2 ** (consecutive_errors - 1))
                )
                next_tick = time.perf_counter()
                continue
            consecutive_errors = 0
            self._latency.add_ns(time.perf_counter_ns() - started_ns)

            now = time.perf_counter()
            changed = frame is not None and self._detector.has_changed(frame.image)
            if changed:
                last_change_at = now
            if frame is not None and (changed or pending is not None):
                if pending is None:
                    waiting_since = now
                pending = frame
            self._count_grab(got_frame=frame is not None, changed=changed)

            if pending is not None:
                settled = now - last_change_at >= self._settle_time_s
                forced = not settled and self._wait_expired(now - waiting_since)
                if settled or forced:
                    self._publish(pending, forced=forced, warn=forced and not warned_animation)
                    warned_animation = warned_animation or forced
                    pending = None

            next_tick += self._interval_s
            delay = next_tick - time.perf_counter()
            if delay > 0:
                # time.sleep usa temporizadores de alta resolución en Windows desde
                # Python 3.11; Event.wait tiene una granularidad de ~15 ms.
                time.sleep(delay)
            else:
                # Si vamos atrasados no intentamos recuperar los ticks perdidos:
                # eso solo provocaría ráfagas de capturas.
                next_tick = time.perf_counter()

    def _wait_expired(self, waited_s: float) -> bool:
        return self._max_wait_s > 0 and waited_s >= self._max_wait_s

    def _publish(self, frame: Frame, *, forced: bool, warn: bool) -> None:
        self._output.put(frame)
        with self._counters_lock:
            self._published += 1
            self._forced += int(forced)
        if warn:
            logger.info(
                "La región no deja de cambiar (¿animación?): se lee cada %.1f s "
                "sin esperar a que se estabilice",
                self._max_wait_s,
            )

    def _count_grab(self, *, got_frame: bool, changed: bool) -> None:
        with self._counters_lock:
            self._grabs += 1
            self._new_frames += int(got_frame)
            self._changed_frames += int(changed)

    def _count_error(self, exc: CaptureError, consecutive: int) -> None:
        with self._counters_lock:
            self._errors += 1
        if consecutive == 1 or consecutive % _LOG_EVERY_N_ERRORS == 0:
            logger.warning("Error de captura (%d seguidos): %s", consecutive, exc)
