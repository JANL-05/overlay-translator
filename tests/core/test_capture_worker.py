"""Pruebas del hilo de captura con un backend simulado."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import pytest

from overlay_translator.core.capture import (
    CaptureBackendUnavailableError,
    CaptureError,
    CaptureWorker,
    LatestSlot,
)
from overlay_translator.core.models import Frame, Region
from tests.fakes import ScriptedBackend

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

REGION = Region(0, 0, 64, 32)
FAST_FPS = 500.0


def wait_until(condition: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture
def slot() -> LatestSlot[Frame]:
    return LatestSlot()


@pytest.fixture
def run_worker(slot: LatestSlot[Frame]) -> Iterator[Callable[..., CaptureWorker]]:
    workers: list[CaptureWorker] = []

    def start(
        backend_factory: Callable[[], ScriptedBackend],
        settle_time_s: float = 0.15,
        max_wait_s: float = 1.0,
    ) -> CaptureWorker:
        worker = CaptureWorker(
            backend_factory,
            REGION,
            slot,
            target_fps=FAST_FPS,
            settle_time_s=settle_time_s,
            max_wait_s=max_wait_s,
        )
        workers.append(worker)
        worker.start()
        assert worker.wait_ready(2.0)
        return worker

    yield start
    for worker in workers:
        worker.stop()


class TestLatestSlot:
    def test_take_returns_none_on_timeout(self) -> None:
        assert LatestSlot[int]().take(timeout=0.01) is None

    def test_latest_wins_and_counts_dropped(self) -> None:
        box = LatestSlot[int]()
        box.put(1)
        box.put(2)
        assert box.take(timeout=0) == 2
        assert box.dropped == 1
        assert box.take(timeout=0) is None

    def test_take_wakes_up_when_item_arrives(self) -> None:
        box = LatestSlot[int]()
        threading.Timer(0.05, box.put, args=(42,)).start()
        assert box.take(timeout=1.0) == 42


class TestCaptureWorker:
    def test_static_screen_is_published_once(
        self, run_worker: Callable[..., CaptureWorker], slot: LatestSlot[Frame]
    ) -> None:
        worker = run_worker(lambda: ScriptedBackend([10]), settle_time_s=0.0)
        assert wait_until(lambda: worker.stats().grabs > 50)
        assert worker.stats().published == 1
        frame = slot.take(timeout=0)
        assert frame is not None
        assert int(frame.image[0, 0, 0]) == 10

    def test_typewriter_text_is_published_after_it_settles(
        self, run_worker: Callable[..., CaptureWorker], slot: LatestSlot[Frame]
    ) -> None:
        # Diez cambios seguidos (el texto apareciendo) y luego pantalla estable.
        worker = run_worker(lambda: ScriptedBackend(list(range(0, 250, 25))), settle_time_s=0.05)
        assert wait_until(lambda: worker.stats().published >= 1)
        time.sleep(0.1)
        stats = worker.stats()
        assert stats.changed_frames == 10
        assert stats.published == 1
        frame = slot.take(timeout=0)
        assert frame is not None
        assert int(frame.image[0, 0, 0]) == 225  # el estado final, no uno intermedio

    def test_animated_region_is_read_after_max_wait(
        self, run_worker: Callable[..., CaptureWorker], slot: LatestSlot[Frame]
    ) -> None:
        # Un juego animado: la imagen cambia en todos los fotogramas y nunca se estabiliza.
        animation: list[int | CaptureError | None] = [
            value % 250 for value in range(0, 100_000, 25)
        ]
        worker = run_worker(lambda: ScriptedBackend(animation), settle_time_s=0.05, max_wait_s=0.1)
        assert wait_until(lambda: worker.stats().published >= 2)
        stats = worker.stats()
        assert stats.forced == stats.published
        assert slot.take(timeout=0) is not None

    def test_without_max_wait_an_animated_region_is_never_read(
        self, run_worker: Callable[..., CaptureWorker]
    ) -> None:
        animation: list[int | CaptureError | None] = [
            value % 250 for value in range(0, 100_000, 25)
        ]
        worker = run_worker(lambda: ScriptedBackend(animation), settle_time_s=0.05, max_wait_s=0)
        assert wait_until(lambda: worker.stats().changed_frames > 50)
        assert worker.stats().published == 0

    def test_typewriter_is_not_forced_when_it_settles_in_time(
        self, run_worker: Callable[..., CaptureWorker]
    ) -> None:
        worker = run_worker(
            lambda: ScriptedBackend(list(range(0, 250, 25))), settle_time_s=0.05, max_wait_s=5
        )
        assert wait_until(lambda: worker.stats().published >= 1)
        assert worker.stats().forced == 0

    def test_no_new_frame_is_not_published(self, run_worker: Callable[..., CaptureWorker]) -> None:
        worker = run_worker(lambda: ScriptedBackend([None]), settle_time_s=0.0)
        assert wait_until(lambda: worker.stats().grabs > 20)
        stats = worker.stats()
        assert stats.new_frames == 0
        assert stats.published == 0

    def test_recovers_from_transient_errors(self, run_worker: Callable[..., CaptureWorker]) -> None:
        script: list[int | CaptureError | None] = [CaptureError("x"), CaptureError("y"), 5]
        worker = run_worker(lambda: ScriptedBackend(script), settle_time_s=0.0)
        assert wait_until(lambda: worker.stats().published == 1)
        assert worker.stats().errors == 2
        assert worker.is_alive()

    def test_region_change_republishes(
        self, run_worker: Callable[..., CaptureWorker], slot: LatestSlot[Frame]
    ) -> None:
        worker = run_worker(lambda: ScriptedBackend([3]), settle_time_s=0.0)
        assert wait_until(lambda: worker.stats().published == 1)
        slot.take(timeout=0)
        new_region = Region(10, 10, 32, 16)
        worker.set_region(new_region)
        frame = slot.take(timeout=2.0)
        assert frame is not None
        assert frame.region == new_region

    def test_backend_lives_in_worker_thread(self, run_worker: Callable[..., CaptureWorker]) -> None:
        backends: list[ScriptedBackend] = []

        def factory() -> ScriptedBackend:
            backend = ScriptedBackend([1])
            backends.append(backend)
            return backend

        worker = run_worker(factory, settle_time_s=0.0)
        worker.stop()
        assert not worker.is_alive()
        (backend,) = backends
        assert backend.closed
        assert backend.created_in_thread == worker.ident
        assert backend.closed_in_thread == worker.ident
        assert backend.created_in_thread != threading.get_ident()

    def test_factory_failure_is_reported(self, run_worker: Callable[..., CaptureWorker]) -> None:
        def failing_factory() -> ScriptedBackend:
            raise CaptureBackendUnavailableError("sin pantalla")

        worker = run_worker(failing_factory)
        worker.join(1.0)
        assert isinstance(worker.failure, CaptureBackendUnavailableError)
        assert worker.backend_name is None

    @pytest.mark.parametrize(
        ("fps", "settle", "max_wait"), [(0.0, 0.1, 1.0), (30.0, -1.0, 1.0), (30.0, 0.1, -1.0)]
    )
    def test_rejects_invalid_parameters(
        self, slot: LatestSlot[Frame], fps: float, settle: float, max_wait: float
    ) -> None:
        with pytest.raises(ValueError, match="debe"):
            CaptureWorker(
                lambda: ScriptedBackend([1]),
                REGION,
                slot,
                target_fps=fps,
                settle_time_s=settle,
                max_wait_s=max_wait,
            )
