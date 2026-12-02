"""Pruebas de LatencyStats."""

from __future__ import annotations

import pytest

from overlay_translator.utils.timing import LatencyStats, LatencySummary


def test_empty_summary() -> None:
    assert LatencyStats().summary() == LatencySummary.empty()


def test_percentiles_in_milliseconds() -> None:
    stats = LatencyStats()
    for ms in range(1, 101):
        stats.add_ns(ms * 1_000_000)
    summary = stats.summary()
    assert summary.count == 100
    assert summary.p50_ms == 50
    assert summary.p95_ms == 95
    assert summary.p99_ms == 99
    assert summary.max_ms == 100
    assert summary.mean_ms == pytest.approx(50.5)


def test_window_keeps_only_recent_samples() -> None:
    stats = LatencyStats(window=3)
    for ms in (100, 1, 2, 3):
        stats.add_ns(ms * 1_000_000)
    assert stats.summary().max_ms == 3


def test_rejects_invalid_window() -> None:
    with pytest.raises(ValueError, match="window"):
        LatencyStats(window=0)
