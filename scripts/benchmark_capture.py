"""Benchmark de los backends de captura.

Uso (desde la raíz del repo):

    uv run python scripts/benchmark_capture.py
    uv run python scripts/benchmark_capture.py --region 0,800,1920,280 --seconds 10

Para medir fotogramas nuevos de verdad, deja algo en movimiento en la pantalla
(un vídeo o un juego) mientras se ejecuta: DXGI y WGC no entregan fotogramas si
la imagen no cambia.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import dataclass

from overlay_translator.core.capture import (
    CAPTURE_BACKEND_NAMES,
    CaptureBackendName,
    CaptureBackendUnavailableError,
    CaptureError,
    create_capture_backend,
)
from overlay_translator.core.frame_diff import FrameChangeDetector
from overlay_translator.core.models import Region
from overlay_translator.utils.log import configure_logging
from overlay_translator.utils.timing import LatencyStats, LatencySummary
from overlay_translator.utils.win32 import enable_per_monitor_dpi_awareness, primary_screen_size

_FALLBACK_REGION = Region(0, 0, 1280, 720)


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    """Resultado de un backend."""

    backend: str
    grab: LatencySummary
    diff: LatencySummary
    grabs: int
    new_frames: int
    errors: int
    cpu_percent: float
    achieved_fps: float


def parse_region(value: str) -> Region:
    """Convierte ``"left,top,width,height"`` en una :class:`Region`."""
    try:
        left, top, width, height = (int(part) for part in value.split(","))
    except ValueError as exc:
        msg = "La región debe tener el formato left,top,width,height"
        raise argparse.ArgumentTypeError(msg) from exc
    return Region(left, top, width, height)


def run_backend(
    name: CaptureBackendName, region: Region, seconds: float, target_fps: float
) -> BenchmarkResult | None:
    """Mide un backend durante ``seconds`` segundos. ``None`` si no está disponible."""
    try:
        backend = create_capture_backend(name)
    except CaptureBackendUnavailableError as exc:
        logging.getLogger(__name__).warning("%s no disponible: %s", name, exc)
        return None

    grab_stats = LatencyStats(window=100_000)
    diff_stats = LatencyStats(window=100_000)
    detector = FrameChangeDetector()
    grabs = new_frames = errors = 0
    interval = 1.0 / target_fps

    with backend:
        # Calentamiento: la primera captura inicializa buffers y no es representativa.
        try:
            backend.grab(region)
        except CaptureError:
            errors += 1
        wall_start = time.perf_counter()
        cpu_start = time.process_time()
        next_tick = wall_start
        while time.perf_counter() - wall_start < seconds:
            start_ns = time.perf_counter_ns()
            try:
                frame = backend.grab(region)
            except CaptureError:
                errors += 1
                continue
            grab_stats.add_ns(time.perf_counter_ns() - start_ns)
            grabs += 1
            if frame is not None:
                new_frames += 1
                diff_start_ns = time.perf_counter_ns()
                detector.has_changed(frame.image)
                diff_stats.add_ns(time.perf_counter_ns() - diff_start_ns)
            next_tick += interval
            delay = next_tick - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_tick = time.perf_counter()
        wall = time.perf_counter() - wall_start
        cpu = time.process_time() - cpu_start

    return BenchmarkResult(
        backend=name,
        grab=grab_stats.summary(),
        diff=diff_stats.summary(),
        grabs=grabs,
        new_frames=new_frames,
        errors=errors,
        cpu_percent=cpu / wall * 100,
        achieved_fps=grabs / wall,
    )


def format_table(results: list[BenchmarkResult], region: Region, target_fps: float) -> str:
    """Tabla Markdown lista para pegar en docs/benchmarks.md."""
    lines = [
        f"Región: {region.width}x{region.height} en ({region.left}, {region.top}) · "
        f"objetivo {target_fps:g} FPS",
        "",
        "| Backend | grab p50 | grab p95 | grab p99 | FPS real | Fotogramas nuevos "
        "| Detector p50 | CPU (1 núcleo) | Errores |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        ratio = r.new_frames / r.grabs * 100 if r.grabs else 0.0
        lines.append(
            f"| {r.backend} | {r.grab.p50_ms:.2f} ms | {r.grab.p95_ms:.2f} ms "
            f"| {r.grab.p99_ms:.2f} ms | {r.achieved_fps:.1f} | {ratio:.0f} % "
            f"| {r.diff.p50_ms:.2f} ms | {r.cpu_percent:.1f} % | {r.errors} |"
        )
    return "\n".join(lines)


def main() -> int:
    """Punto de entrada del benchmark."""
    parser = argparse.ArgumentParser(description="Benchmark de backends de captura")
    parser.add_argument(
        "--backends",
        nargs="+",
        choices=[n for n in CAPTURE_BACKEND_NAMES if n != "auto"],
        default=["dxgi", "winrt", "mss"],
    )
    parser.add_argument("--region", type=parse_region, help="left,top,width,height")
    parser.add_argument("--seconds", type=float, default=5.0)
    parser.add_argument("--fps", type=float, default=60.0)
    args = parser.parse_args()

    configure_logging("WARNING")
    enable_per_monitor_dpi_awareness()
    region: Region | None = args.region
    if region is None:
        size = primary_screen_size()
        region = Region(0, 0, *size) if size else _FALLBACK_REGION

    results: list[BenchmarkResult] = []
    for name in args.backends:
        print(f"Midiendo {name} durante {args.seconds:g} s…", flush=True)
        result = run_backend(name, region, args.seconds, args.fps)
        if result is not None:
            results.append(result)

    if not results:
        print("Ningún backend disponible.", file=sys.stderr)
        return 1
    print()
    print(format_table(results, region, args.fps))
    return 0


if __name__ == "__main__":
    sys.exit(main())
