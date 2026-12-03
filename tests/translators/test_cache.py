"""Pruebas de la caché LRU de traducciones."""

from __future__ import annotations

import threading

import pytest

from overlay_translator.translators.cache import TranslationCache


def test_get_put_and_stats() -> None:
    cache = TranslationCache(10)
    assert cache.get("deepl", "一") is None
    cache.put("deepl", "一", "uno")

    assert cache.get("deepl", "一") == "uno"
    assert cache.get("google", "一") is None
    stats = cache.stats()
    assert (stats.hits, stats.misses, stats.size) == (1, 2, 1)
    assert stats.hit_rate == pytest.approx(1 / 3)


def test_evicts_least_recently_used() -> None:
    cache = TranslationCache(2)
    cache.put("e", "a", "A")
    cache.put("e", "b", "B")
    cache.get("e", "a")
    cache.put("e", "c", "C")

    assert cache.get("e", "b") is None
    assert cache.get("e", "a") == "A"
    assert cache.get("e", "c") == "C"


def test_resize_and_clear() -> None:
    cache = TranslationCache(5)
    for text in "abcde":
        cache.put("e", text, text.upper())
    cache.resize(2)

    assert cache.stats().size == 2
    assert cache.get("e", "e") == "E"
    cache.clear()
    assert cache.stats().size == 0
    assert cache.stats().hit_rate == 0.0


def test_zero_size_disables_cache() -> None:
    cache = TranslationCache(0)
    cache.put("e", "a", "A")

    assert cache.get("e", "a") is None


def test_rejects_negative_size() -> None:
    with pytest.raises(ValueError, match=">= 0"):
        TranslationCache(-1)
    with pytest.raises(ValueError, match=">= 0"):
        TranslationCache().resize(-1)


def test_thread_safe_under_contention() -> None:
    cache = TranslationCache(100)

    def hammer(worker: int) -> None:
        for i in range(500):
            cache.put("e", f"{worker}-{i % 150}", "x")
            cache.get("e", f"{worker}-{(i * 7) % 150}")

    threads = [threading.Thread(target=hammer, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert cache.stats().size == 100
