"""Caché en memoria de traducciones (LRU).

En un juego se repiten muchos textos: menús, nombres, frases hechas y, sobre
todo, el mismo diálogo mientras sigue en pantalla. Sin caché, cada uno costaría
una petición (cuota de DeepL, dinero en un LLM) o cientos de milisegundos de CPU
con el modelo local.

La clave incluye ``Translator.cache_key``, así que cambiar de motor o de idioma
no devuelve traducciones del anterior. Con 5000 entradas ocupa del orden de
unos pocos MB.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CacheStats:
    """Aciertos, fallos y tamaño actual."""

    hits: int
    misses: int
    size: int

    @property
    def hit_rate(self) -> float:
        """Fracción de consultas resueltas por la caché (0 si aún no hubo ninguna)."""
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


class TranslationCache:
    """LRU segura entre hilos; ``max_entries=0`` la desactiva."""

    def __init__(self, max_entries: int = 5000) -> None:
        if max_entries < 0:
            msg = "max_entries debe ser >= 0"
            raise ValueError(msg)
        self._max_entries = max_entries
        self._entries: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    def get(self, engine_key: str, text: str) -> str | None:
        """La traducción guardada, o ``None``. Marca la entrada como reciente."""
        key = (engine_key, text)
        with self._lock:
            value = self._entries.get(key)
            if value is None:
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return value

    def put(self, engine_key: str, text: str, translation: str) -> None:
        """Guarda una traducción y descarta la más antigua si se supera el límite."""
        if self._max_entries == 0:
            return
        key = (engine_key, text)
        with self._lock:
            self._entries[key] = translation
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def resize(self, max_entries: int) -> None:
        """Cambia el límite conservando las entradas más recientes."""
        if max_entries < 0:
            msg = "max_entries debe ser >= 0"
            raise ValueError(msg)
        with self._lock:
            self._max_entries = max_entries
            while len(self._entries) > max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        """Vacía la caché y reinicia las estadísticas."""
        with self._lock:
            self._entries.clear()
            self._hits = self._misses = 0

    def stats(self) -> CacheStats:
        """Estadísticas actuales."""
        with self._lock:
            return CacheStats(self._hits, self._misses, len(self._entries))
