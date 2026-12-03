"""Caché de traducciones: LRU en memoria con respaldo opcional en disco.

En un juego se repiten muchos textos: menús, nombres, frases hechas y, sobre
todo, el mismo diálogo mientras sigue en pantalla. Sin caché, cada uno costaría
una petición (cuota de DeepL, dinero en un LLM) o cientos de milisegundos de CPU
con el modelo local.

Dos niveles:

1. **Memoria (LRU):** unas miles de entradas, consulta en nanosegundos.
2. **Disco (SQLite, opcional):** sobrevive a los reinicios; al volver a abrir el
   juego, lo ya traducido no se vuelve a pedir. Un fallo se busca en disco y,
   si está, sube a memoria.

La clave incluye ``Translator.cache_key``, así que cambiar de motor o de idioma
no devuelve traducciones del anterior.

Solo se consulta desde el hilo de traducción (nunca desde la interfaz), así que
el acceso a disco no puede congelar el overlay.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from overlay_translator.core.database import Database

logger = logging.getLogger(__name__)

DEFAULT_DISK_ENTRIES: Final = 200_000
"""Tope de frases en disco (~40 MB); se descartan las usadas hace más tiempo."""


@dataclass(frozen=True, slots=True)
class CacheStats:
    """Aciertos, fallos y tamaño actual."""

    hits: int
    misses: int
    size: int
    disk_hits: int = 0
    """Aciertos que vinieron del disco (traducciones de sesiones anteriores)."""

    @property
    def hit_rate(self) -> float:
        """Fracción de consultas resueltas por la caché (0 si aún no hubo ninguna)."""
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


class DiskCache:
    """Tabla ``translations`` de la base local.

    Los errores de SQLite se registran y se tratan como un fallo de caché: un
    disco lleno no debe impedir traducir.
    """

    def __init__(self, database: Database, max_entries: int = DEFAULT_DISK_ENTRIES) -> None:
        self._db = database
        self._max_entries = max_entries
        self.prune()

    def get(self, engine_key: str, text: str) -> str | None:
        """La traducción guardada, o ``None``. Marca la entrada como usada."""
        try:
            connection = self._db.connection()
            row = connection.execute(
                "SELECT translation FROM translations WHERE engine_key = ? AND source = ?",
                (engine_key, text),
            ).fetchone()
            if row is None:
                return None
            with connection:
                connection.execute(
                    "UPDATE translations SET used_at = ? WHERE engine_key = ? AND source = ?",
                    (time.time(), engine_key, text),
                )
        except sqlite3.Error:
            logger.exception("No se pudo leer la caché en disco")
            return None
        return str(row[0])

    def put(self, engine_key: str, text: str, translation: str) -> None:
        """Guarda o actualiza una traducción."""
        try:
            connection = self._db.connection()
            with connection:
                connection.execute(
                    "INSERT INTO translations (engine_key, source, translation, used_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT (engine_key, source) DO UPDATE SET "
                    "translation = excluded.translation, used_at = excluded.used_at",
                    (engine_key, text, translation, time.time()),
                )
        except sqlite3.Error:
            logger.exception("No se pudo guardar en la caché en disco")

    def size(self) -> int:
        """Número de traducciones guardadas."""
        try:
            (count,) = self._db.connection().execute("SELECT COUNT(*) FROM translations").fetchone()
        except sqlite3.Error:
            logger.exception("No se pudo contar la caché en disco")
            return 0
        return int(count)

    def prune(self) -> None:
        """Descarta las entradas menos usadas por encima del tope."""
        try:
            connection = self._db.connection()
            with connection:
                # La tabla no tiene rowid (WITHOUT ROWID): se filtra por la clave.
                connection.execute(
                    "DELETE FROM translations WHERE (engine_key, source) IN ("
                    "SELECT engine_key, source FROM translations "
                    "ORDER BY used_at DESC LIMIT -1 OFFSET ?)",
                    (self._max_entries,),
                )
        except sqlite3.Error:
            logger.exception("No se pudo podar la caché en disco")

    def clear(self) -> None:
        """Borra todas las traducciones guardadas."""
        try:
            connection = self._db.connection()
            with connection:
                connection.execute("DELETE FROM translations")
        except sqlite3.Error:
            logger.exception("No se pudo vaciar la caché en disco")


class TranslationCache:
    """LRU segura entre hilos; ``max_entries=0`` desactiva la parte en memoria."""

    def __init__(self, max_entries: int = 5000, disk: DiskCache | None = None) -> None:
        if max_entries < 0:
            msg = "max_entries debe ser >= 0"
            raise ValueError(msg)
        self._max_entries = max_entries
        self._disk = disk
        self._entries: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0
        self._disk_hits = 0

    @property
    def persistent(self) -> bool:
        """Si las traducciones se guardan en disco."""
        return self._disk is not None

    def get(self, engine_key: str, text: str) -> str | None:
        """La traducción guardada, o ``None``. Marca la entrada como reciente."""
        key = (engine_key, text)
        with self._lock:
            value = self._entries.get(key)
            if value is not None:
                self._entries.move_to_end(key)
                self._hits += 1
                return value
        stored = self._disk.get(engine_key, text) if self._disk is not None else None
        with self._lock:
            if stored is None:
                self._misses += 1
                return None
            self._hits += 1
            self._disk_hits += 1
            self._remember(key, stored)
        return stored

    def peek(self, engine_key: str, text: str) -> str | None:
        """Como :meth:`get`, pero sin contar en las estadísticas ni reordenar.

        Para consultas auxiliares (la versión intermedia que se guarda en el
        historial) que no deben alterar la tasa de aciertos que ve el usuario.
        """
        with self._lock:
            value = self._entries.get((engine_key, text))
        if value is not None or self._disk is None:
            return value
        return self._disk.get(engine_key, text)

    def put(self, engine_key: str, text: str, translation: str) -> None:
        """Guarda una traducción en memoria y, si hay, en disco."""
        with self._lock:
            self._remember((engine_key, text), translation)
        if self._disk is not None:
            self._disk.put(engine_key, text, translation)

    def _remember(self, key: tuple[str, str], translation: str) -> None:
        if self._max_entries == 0:
            return
        self._entries[key] = translation
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def resize(self, max_entries: int) -> None:
        """Cambia el límite en memoria conservando las entradas más recientes."""
        if max_entries < 0:
            msg = "max_entries debe ser >= 0"
            raise ValueError(msg)
        with self._lock:
            self._max_entries = max_entries
            while len(self._entries) > max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        """Vacía memoria y disco y reinicia las estadísticas."""
        with self._lock:
            self._entries.clear()
            self._hits = self._misses = self._disk_hits = 0
        if self._disk is not None:
            self._disk.clear()

    def stats(self) -> CacheStats:
        """Estadísticas actuales (sin contar el disco, que requiere una consulta)."""
        with self._lock:
            return CacheStats(self._hits, self._misses, len(self._entries), self._disk_hits)

    def disk_size(self) -> int:
        """Traducciones guardadas en disco (consulta SQLite; no llamar en bucle)."""
        return self._disk.size() if self._disk is not None else 0
