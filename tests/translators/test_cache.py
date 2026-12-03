"""Pruebas de la caché LRU de traducciones."""

from __future__ import annotations

import sqlite3
import threading
import time
from typing import TYPE_CHECKING

import pytest

from overlay_translator.core.database import Database
from overlay_translator.translators.cache import DiskCache, TranslationCache

if TYPE_CHECKING:
    from collections.abc import Iterator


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


# ------------------------------------------------------------ Caché en disco
@pytest.fixture
def db() -> Iterator[Database]:
    database = Database(None)
    yield database
    database.close()


def test_disk_cache_survives_new_memory_cache(db: Database) -> None:
    TranslationCache(10, DiskCache(db)).put("deepl", "一", "uno")
    fresh = TranslationCache(10, DiskCache(db))

    assert fresh.persistent
    assert fresh.get("deepl", "一") == "uno"
    stats = fresh.stats()
    assert (stats.hits, stats.disk_hits, stats.size) == (1, 1, 1)
    assert fresh.get("deepl", "一") == "uno"
    assert fresh.stats().disk_hits == 1
    assert fresh.disk_size() == 1


def test_disk_cache_updates_translation(db: Database) -> None:
    disk = DiskCache(db)
    disk.put("e", "一", "uno")
    disk.put("e", "一", "Uno")

    assert disk.get("e", "一") == "Uno"
    assert disk.size() == 1
    assert disk.get("otro", "一") is None


def test_disk_cache_prunes_least_recently_used(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = iter(range(100))
    monkeypatch.setattr(time, "time", lambda: float(next(clock)))
    disk = DiskCache(db, max_entries=2)
    disk.put("e", "a", "A")
    disk.put("e", "b", "B")
    disk.put("e", "c", "C")
    disk.get("e", "a")
    disk.prune()

    assert disk.get("e", "b") is None
    assert disk.get("e", "a") == "A"
    assert disk.get("e", "c") == "C"


def test_clear_also_clears_disk(db: Database) -> None:
    cache = TranslationCache(10, DiskCache(db))
    cache.put("e", "a", "A")
    cache.clear()

    assert cache.get("e", "a") is None
    assert cache.disk_size() == 0


def test_memory_only_cache_has_no_disk() -> None:
    cache = TranslationCache(10)
    assert not cache.persistent
    assert cache.disk_size() == 0


def test_disk_errors_behave_as_misses(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    disk = DiskCache(db)

    def broken() -> object:
        msg = "bloqueada"
        raise sqlite3.OperationalError(msg)

    monkeypatch.setattr(db, "connection", broken)
    disk.put("e", "a", "A")
    assert disk.get("e", "a") is None
    assert disk.size() == 0
    disk.clear()
    disk.prune()


def test_peek_does_not_count_or_promote(db: Database) -> None:
    cache = TranslationCache(max_entries=2, disk=DiskCache(db))
    cache.put("k", "一", "uno")
    cache.put("k", "二", "dos")
    before = cache.stats()

    assert cache.peek("k", "一") == "uno"
    assert cache.peek("k", "三") is None
    assert cache.stats() == before

    cache.put("k", "三", "tres")  # «一» sigue siendo la más antigua: sale de memoria
    assert cache.stats().size == 2
    assert TranslationCache(disk=DiskCache(db)).peek("k", "一") == "uno"
    assert TranslationCache().peek("k", "一") is None
