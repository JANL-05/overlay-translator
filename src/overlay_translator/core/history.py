"""Historial de diálogos traducidos, guardado en la base local.

Lo escribe el hilo de traducción (nunca el de la interfaz) cada vez que una
pantalla queda traducida del todo. Lo lee la ventana de historial.

Para no llenarlo de repeticiones, una frase no se vuelve a anotar si se anotó
hace poco: el OCR puede volver a publicar el mismo diálogo cuando parpadea un
cursor o se mueve algo alrededor del texto.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

    from overlay_translator.core.database import Database

logger = logging.getLogger(__name__)

DEFAULT_MAX_ENTRIES: Final = 50_000
RECENT_WINDOW: Final = 32
"""Frases recientes que no se vuelven a anotar."""
_LIKE_ESCAPE: Final = "\\"


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """Una frase con su traducción."""

    source: str
    translation: str
    engine: str
    created_at: float
    id: int | None = None
    pivot: str | None = None
    """Traducción intermedia (inglés) si se tradujo en dos pasos."""

    @property
    def timestamp(self) -> datetime:
        """Fecha y hora local en que se anotó."""
        # Se parte de UTC: en Windows, convertir una fecha local *naive* a zona
        # horaria pasa por mktime(), que falla (Errno 22) con instantes anteriores
        # a 1970 en hora local, como la época 0 en zonas UTC-x.
        return datetime.fromtimestamp(self.created_at, tz=UTC).astimezone()


class HistoryError(RuntimeError):
    """No se pudo leer, escribir o exportar el historial."""


def _like_pattern(query: str) -> str:
    escaped = (
        query.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
        .replace("%", _LIKE_ESCAPE + "%")
        .replace("_", _LIKE_ESCAPE + "_")
    )
    return f"%{escaped}%"


def format_entries(entries: Iterable[HistoryEntry]) -> str:
    """Texto legible: hora, original, intermedia (si hay) y traducción.

    Las entradas se separan con una línea en blanco.
    """
    blocks = [
        f"[{entry.timestamp:%Y-%m-%d %H:%M}] {entry.source}\n"
        + (f"≈ {entry.pivot}\n" if entry.pivot else "")
        + f"→ {entry.translation}"
        for entry in entries
    ]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


class HistoryStore:
    """Tabla ``history`` de la base local."""

    def __init__(self, database: Database, max_entries: int = DEFAULT_MAX_ENTRIES) -> None:
        self._db = database
        self._max_entries = max_entries
        self._recent: deque[str] = deque(maxlen=RECENT_WINDOW)
        self._lock = threading.Lock()
        self._prune()

    def add(
        self,
        pairs: Sequence[tuple[str, str]],
        engine: str,
        pivots: Mapping[str, str] | None = None,
    ) -> list[HistoryEntry]:
        """Anota ``(original, traducción)`` nuevos y devuelve los anotados.

        ``pivots`` da la traducción intermedia de cada original, si la hubo.

        Los errores de disco se registran y no se propagan: perder una línea del
        historial no debe interrumpir la traducción.
        """
        now = time.time()
        with self._lock:
            fresh: list[tuple[str, str]] = []
            for source, translation in pairs:
                if not source.strip() or source in self._recent:
                    continue
                self._recent.append(source)
                fresh.append((source, translation))
        if not fresh:
            return []
        entries: list[HistoryEntry] = []
        try:
            connection = self._db.connection()
            with connection:
                for source, translation in fresh:
                    pivot = (pivots or {}).get(source)
                    cursor = connection.execute(
                        "INSERT INTO history (created_at, engine, source, translation, pivot) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (now, engine, source, translation, pivot),
                    )
                    entries.append(
                        HistoryEntry(source, translation, engine, now, cursor.lastrowid, pivot)
                    )
        except sqlite3.Error:
            logger.exception("No se pudo guardar el historial")
            return []
        return entries

    def recent(self, limit: int = 500, query: str = "") -> list[HistoryEntry]:
        """Las ``limit`` entradas más recientes que contienen ``query``, de antigua a nueva."""
        sql = "SELECT id, created_at, engine, source, translation, pivot FROM history"
        parameters: list[object] = []
        if query.strip():
            sql += (
                f" WHERE casefold(source) LIKE ? ESCAPE '{_LIKE_ESCAPE}'"
                f" OR casefold(translation) LIKE ? ESCAPE '{_LIKE_ESCAPE}'"
                f" OR casefold(pivot) LIKE ? ESCAPE '{_LIKE_ESCAPE}'"
            )
            pattern = _like_pattern(query.strip().casefold())
            parameters += [pattern, pattern, pattern]
        sql += " ORDER BY id DESC LIMIT ?"
        parameters.append(limit)
        try:
            rows = self._db.connection().execute(sql, parameters).fetchall()
        except sqlite3.Error as error:
            msg = f"no se pudo leer el historial: {error}"
            raise HistoryError(msg) from error
        return [
            HistoryEntry(
                source=str(source),
                translation=str(translation),
                engine=str(engine),
                created_at=float(created_at),
                id=int(row_id),
                pivot=None if pivot is None else str(pivot),
            )
            for row_id, created_at, engine, source, translation, pivot in reversed(rows)
        ]

    def count(self) -> int:
        """Número de entradas guardadas."""
        try:
            (total,) = self._db.connection().execute("SELECT COUNT(*) FROM history").fetchone()
        except sqlite3.Error as error:
            msg = f"no se pudo leer el historial: {error}"
            raise HistoryError(msg) from error
        return int(total)

    def clear(self) -> None:
        """Borra todo el historial."""
        try:
            connection = self._db.connection()
            with connection:
                connection.execute("DELETE FROM history")
        except sqlite3.Error as error:
            msg = f"no se pudo borrar el historial: {error}"
            raise HistoryError(msg) from error
        with self._lock:
            self._recent.clear()

    def export(self, path: Path, query: str = "") -> int:
        """Escribe en ``path`` (UTF-8) todas las entradas que coinciden. Devuelve cuántas."""
        entries = self.recent(limit=self._max_entries, query=query)
        try:
            path.write_text(format_entries(entries), encoding="utf-8", newline="\n")
        except OSError as error:
            msg = f"no se pudo escribir {path}: {error}"
            raise HistoryError(msg) from error
        return len(entries)

    def _prune(self) -> None:
        try:
            connection = self._db.connection()
            with connection:
                connection.execute(
                    "DELETE FROM history WHERE id IN ("
                    "SELECT id FROM history ORDER BY id DESC LIMIT -1 OFFSET ?)",
                    (self._max_entries,),
                )
        except sqlite3.Error:
            logger.exception("No se pudo podar el historial")
