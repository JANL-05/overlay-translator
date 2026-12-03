"""Base de datos SQLite local: caché de traducciones, historial y glosarios.

Por qué SQLite (de la biblioteca estándar) y no JSON u otro formato:

- **Escrituras atómicas:** un cierre a mitad de partida no deja el archivo roto.
- **Sin cargar todo en memoria:** la caché puede guardar cientos de miles de
  frases y se consulta por índice en microsegundos.
- **Modo WAL:** quien lee (la ventana de historial) no bloquea a quien escribe
  (el hilo de traducción), y viceversa.

Cada hilo usa su propia conexión; ``check_same_thread=False`` solo sirve para
poder cerrarlas todas desde el hilo principal al salir. Con
``synchronous=NORMAL`` en WAL una escritura cuesta decenas de microsegundos y no
espera al disco en cada frase; en el peor caso un corte de luz pierde las
últimas transacciones, nunca corrompe la base.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from typing import TYPE_CHECKING, Final

from overlay_translator.config.paths import app_paths

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

SCHEMA_VERSION: Final = 3
"""2: glosarios y sugerencias ignoradas. 3: traducción intermedia en el historial.

Las tablas se crean con ``IF NOT EXISTS`` en cada arranque y las columnas nuevas
se añaden con ``ALTER TABLE`` si faltan, así que una base antigua se actualiza
sola sin perder la caché ni el historial.
"""
BUSY_TIMEOUT_S: Final = 5.0

_ADDED_COLUMNS: Final[tuple[tuple[str, str, str], ...]] = (("history", "pivot", "TEXT"),)
"""Columnas que se añadieron a tablas existentes: (tabla, columna, tipo)."""

_SCHEMA: Final = """
CREATE TABLE IF NOT EXISTS translations (
    engine_key  TEXT NOT NULL,
    source      TEXT NOT NULL,
    translation TEXT NOT NULL,
    used_at     REAL NOT NULL,
    PRIMARY KEY (engine_key, source)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS translations_used_at ON translations (used_at);

CREATE TABLE IF NOT EXISTS history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  REAL NOT NULL,
    engine      TEXT NOT NULL,
    source      TEXT NOT NULL,
    translation TEXT NOT NULL,
    pivot       TEXT
);
CREATE INDEX IF NOT EXISTS history_created_at ON history (created_at);

CREATE TABLE IF NOT EXISTS glossaries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS glossary_terms (
    glossary_id INTEGER NOT NULL,
    source      TEXT NOT NULL,
    target      TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (glossary_id, source)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS glossary_ignored (
    glossary_id INTEGER NOT NULL,
    source      TEXT NOT NULL,
    PRIMARY KEY (glossary_id, source)
) WITHOUT ROWID;
"""


def _add_missing_columns(connection: sqlite3.Connection) -> None:
    """Añade las columnas nuevas a las tablas creadas por versiones anteriores."""
    for table, column, kind in _ADDED_COLUMNS:
        existing = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            logger.info("Actualizando la base: %s.%s", table, column)
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


def _casefold(value: str | None) -> str | None:
    return value.casefold() if isinstance(value, str) else value


class DatabaseError(RuntimeError):
    """No se pudo abrir o migrar la base de datos."""


def default_database_path() -> Path:
    """Archivo de la base en la carpeta de datos del usuario."""
    return app_paths().database_file


class Database:
    """Fábrica de conexiones por hilo a un mismo archivo.

    ``path=None`` crea una base en memoria compartida entre hilos (para pruebas).
    """

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._local = threading.local()
        self._lock = threading.Lock()
        self._connections: list[sqlite3.Connection] = []
        self._closed = False
        self._uri = (
            f"file:overlay-translator-{id(self)}?mode=memory&cache=shared" if path is None else None
        )
        # En memoria, la base vive mientras haya alguna conexión abierta.
        self._keeper = self._open() if path is None else None
        self._migrate()

    def _open(self) -> sqlite3.Connection:
        try:
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                connection = sqlite3.connect(
                    self.path, timeout=BUSY_TIMEOUT_S, check_same_thread=False
                )
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("PRAGMA synchronous=NORMAL")
            else:
                connection = sqlite3.connect(
                    self._uri or "", timeout=BUSY_TIMEOUT_S, uri=True, check_same_thread=False
                )
        except (OSError, sqlite3.Error) as error:
            msg = f"no se pudo abrir la base de datos {self.path or 'en memoria'}: {error}"
            raise DatabaseError(msg) from error
        # LIKE de SQLite solo ignora mayúsculas en ASCII; casefold() también en «É».
        connection.create_function("casefold", 1, _casefold, deterministic=True)
        with self._lock:
            self._connections.append(connection)
        return connection

    def _migrate(self) -> None:
        connection = self.connection()
        try:
            (version,) = connection.execute("PRAGMA user_version").fetchone()
            if version > SCHEMA_VERSION:
                msg = (
                    f"la base de datos es de una versión más nueva ({version}); "
                    "actualiza la aplicación"
                )
                raise DatabaseError(msg)
            with connection:
                connection.executescript(_SCHEMA)
                _add_missing_columns(connection)
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        except sqlite3.Error as error:
            msg = f"no se pudo preparar la base de datos: {error}"
            raise DatabaseError(msg) from error

    def connection(self) -> sqlite3.Connection:
        """Conexión del hilo actual (se crea la primera vez)."""
        if self._closed:
            msg = "la base de datos está cerrada"
            raise DatabaseError(msg)
        connection: sqlite3.Connection | None = getattr(self._local, "connection", None)
        if connection is None:
            connection = self._open()
            self._local.connection = connection
        return connection

    def close(self) -> None:
        """Cierra todas las conexiones. Es idempotente."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            connections, self._connections = self._connections, []
        for connection in connections:
            connection.close()
