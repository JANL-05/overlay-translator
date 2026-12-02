"""Medición de latencias con percentiles sobre una ventana deslizante."""

from __future__ import annotations

import math
import threading
from collections import deque
from dataclasses import dataclass
from typing import Final

_NS_PER_MS: Final = 1_000_000


@dataclass(frozen=True, slots=True)
class LatencySummary:
    """Resumen de latencias en milisegundos."""

    count: int
    mean_ms: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float

    @classmethod
    def empty(cls) -> LatencySummary:
        """Resumen sin muestras."""
        return cls(count=0, mean_ms=0.0, p50_ms=0.0, p95_ms=0.0, p99_ms=0.0, max_ms=0.0)


def _percentile(sorted_values: list[int], percent: float) -> int:
    """Percentil por el método de rango más cercano (sin interpolar)."""
    rank = max(1, math.ceil(percent / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


class LatencyStats:
    """Acumula duraciones en nanosegundos y calcula percentiles.

    Se guarda solo una ventana de las últimas ``window`` muestras para que el uso
    de memoria sea constante aunque la aplicación funcione durante horas. Es
    seguro entre hilos: el hilo de captura escribe y la UI lee.
    """

    def __init__(self, window: int = 1024) -> None:
        if window < 1:
            msg = "window debe ser >= 1"
            raise ValueError(msg)
        self._samples: deque[int] = deque(maxlen=window)
        self._lock = threading.Lock()

    def add_ns(self, duration_ns: int) -> None:
        """Registra una duración en nanosegundos."""
        with self._lock:
            self._samples.append(duration_ns)

    def summary(self) -> LatencySummary:
        """Calcula el resumen de la ventana actual."""
        with self._lock:
            values = sorted(self._samples)
        if not values:
            return LatencySummary.empty()
        return LatencySummary(
            count=len(values),
            mean_ms=sum(values) / len(values) / _NS_PER_MS,
            p50_ms=_percentile(values, 50) / _NS_PER_MS,
            p95_ms=_percentile(values, 95) / _NS_PER_MS,
            p99_ms=_percentile(values, 99) / _NS_PER_MS,
            max_ms=values[-1] / _NS_PER_MS,
        )
