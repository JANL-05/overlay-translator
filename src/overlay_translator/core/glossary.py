"""Glosarios por juego: términos con traducción fija.

Un traductor automático no sabe que 「桜」 es el nombre de la protagonista y no
«cerezo», ni que 「先輩」 se deja como *senpai*. El glosario le da esas
decisiones al motor; cómo las usa depende del motor (ver
:meth:`overlay_translator.translators.base.Translator.translate`).

Diseño:

- **Instantáneas inmutables:** el hilo de traducción lee una :class:`Glossary`
  que nunca cambia; la interfaz crea otra al editar. No hacen falta bloqueos en
  la ruta caliente.
- **Una sola expresión regular** con todos los términos, del más largo al más
  corto (「桜井」 gana a 「桜」). Se compila una vez por versión del glosario, no
  por frase.
- **Huella por frase:** :func:`terms_fingerprint` resume los términos que
  aparecen en una frase; forma parte de la clave de la caché, así que editar un
  término solo invalida las frases que lo contienen.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from overlay_translator.core.database import Database

logger = logging.getLogger(__name__)

MAX_NAME_LENGTH: Final = 80
MAX_TERM_LENGTH: Final = 200
MAX_NOTE_LENGTH: Final = 300
MAX_CSV_BYTES: Final = 5 * 1024 * 1024
CSV_HEADER: Final = ("original", "traduccion", "nota")
_HEADER_WORDS: Final = frozenset(
    {"source", "original", "origen", "term", "termino", "término", "japanese", "japonés"}
)
_FORMULA_PREFIXES: Final = ("=", "+", "-", "@")
_CSV_DELIMITERS: Final = ",;\t"
_FINGERPRINT_LENGTH: Final = 16

type _Statement = tuple[str, tuple[object, ...]]


class GlossaryError(RuntimeError):
    """Nombre o término no válido, o fallo al leer/escribir la base o un archivo."""


@dataclass(frozen=True, slots=True)
class GlossaryTerm:
    """Un término del texto original y la traducción que debe usarse siempre."""

    source: str
    target: str
    note: str = ""


@dataclass(frozen=True, slots=True)
class ImportReport:
    """Resultado de importar un CSV."""

    imported: int
    skipped: int


def _is_ascii_word(char: str) -> bool:
    return char.isascii() and char.isalnum()


def _term_pattern(source: str) -> str:
    """Patrón de un término.

    En japonés o chino no hay espacios entre palabras, así que se busca la
    subcadena. Si el término empieza o acaba en letra latina, se exige que no
    siga otra letra latina: «Al» no debe coincidir dentro de «Always».
    """
    pattern = re.escape(source)
    if _is_ascii_word(source[0]):
        pattern = r"(?<![0-9A-Za-z])" + pattern
    if _is_ascii_word(source[-1]):
        pattern += r"(?![0-9A-Za-z])"
    return pattern


@dataclass(frozen=True, slots=True)
class Glossary:
    """Instantánea inmutable de un glosario, lista para buscar términos."""

    name: str = ""
    terms: tuple[GlossaryTerm, ...] = ()
    _by_key: dict[str, GlossaryTerm] = field(init=False, repr=False, compare=False)
    _pattern: re.Pattern[str] | None = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        by_key: dict[str, GlossaryTerm] = {}
        for term in self.terms:
            if term.source.strip() and term.target.strip():
                by_key[term.source.casefold()] = term
        ordered = sorted(by_key.values(), key=lambda term: len(term.source), reverse=True)
        pattern = (
            re.compile("|".join(_term_pattern(term.source) for term in ordered), re.IGNORECASE)
            if ordered
            else None
        )
        object.__setattr__(self, "_by_key", by_key)
        object.__setattr__(self, "_pattern", pattern)

    def __bool__(self) -> bool:
        return self._pattern is not None

    def __len__(self) -> int:
        return len(self._by_key)

    def _term_for(self, match: re.Match[str]) -> GlossaryTerm:
        return self._by_key[match.group(0).casefold()]

    def find(self, text: str) -> tuple[GlossaryTerm, ...]:
        """Términos que aparecen en ``text``, sin repetir y en orden de aparición."""
        if self._pattern is None:
            return ()
        found = dict.fromkeys(self._term_for(match) for match in self._pattern.finditer(text))
        return tuple(found)

    def replace(
        self,
        text: str,
        render: Callable[[GlossaryTerm], str],
        escape: Callable[[str], str] = str,
    ) -> str:
        """Sustituye cada término por ``render(term)`` y pasa el resto por ``escape``."""
        if self._pattern is None:
            return escape(text)
        parts: list[str] = []
        position = 0
        for match in self._pattern.finditer(text):
            parts.append(escape(text[position : match.start()]))
            parts.append(render(self._term_for(match)))
            position = match.end()
        parts.append(escape(text[position:]))
        return "".join(parts)


EMPTY_GLOSSARY: Final = Glossary()


def terms_fingerprint(terms: Sequence[GlossaryTerm]) -> str:
    """Huella estable de unos términos (para la clave de la caché)."""
    digest = hashlib.sha256()
    for term in sorted(terms, key=lambda item: item.source):
        digest.update(f"{term.source}\x1f{term.target}\x1e".encode())
    return digest.hexdigest()[:_FINGERPRINT_LENGTH]


def cache_key_with_terms(cache_key: str, terms: Sequence[GlossaryTerm]) -> str:
    """Clave de caché de una frase: la del motor más la huella de sus términos."""
    return f"{cache_key}|glossary:{terms_fingerprint(terms)}" if terms else cache_key


def merge_terms(groups: Iterable[Sequence[GlossaryTerm]]) -> tuple[GlossaryTerm, ...]:
    """Une varios grupos de términos sin repetir, conservando el orden."""
    return tuple(dict.fromkeys(term for group in groups for term in group))


# --------------------------------------------------------------------- Validación
def clean_name(name: str) -> str:
    """Nombre de glosario normalizado o :class:`GlossaryError` si no es válido."""
    cleaned = " ".join(name.split())
    if not cleaned:
        msg = "el glosario necesita un nombre"
        raise GlossaryError(msg)
    if len(cleaned) > MAX_NAME_LENGTH:
        msg = f"el nombre no puede pasar de {MAX_NAME_LENGTH} caracteres"
        raise GlossaryError(msg)
    return cleaned


def clean_term(term: GlossaryTerm) -> GlossaryTerm:
    """Término sin espacios sobrantes o :class:`GlossaryError` si no es válido."""
    source = term.source.strip()
    target = term.target.strip()
    note = " ".join(term.note.split())
    if not source or not target:
        msg = "el término necesita el texto original y su traducción"
        raise GlossaryError(msg)
    if len(source) > MAX_TERM_LENGTH or len(target) > MAX_TERM_LENGTH:
        msg = f"el original y la traducción no pueden pasar de {MAX_TERM_LENGTH} caracteres"
        raise GlossaryError(msg)
    if len(note) > MAX_NOTE_LENGTH:
        msg = f"la nota no puede pasar de {MAX_NOTE_LENGTH} caracteres"
        raise GlossaryError(msg)
    return GlossaryTerm(source, target, note)


# ---------------------------------------------------------------------------- CSV
def _protect_cell(value: str) -> str:
    """Evita que Excel interprete la celda como fórmula (inyección CSV)."""
    return f"'{value}" if value.startswith(_FORMULA_PREFIXES) else value


def _unprotect_cell(value: str) -> str:
    if value.startswith("'") and value[1:].startswith(_FORMULA_PREFIXES):
        return value[1:]
    return value


def format_csv(terms: Iterable[GlossaryTerm]) -> str:
    """Texto CSV (coma como separador) con cabecera."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for term in terms:
        writer.writerow([_protect_cell(term.source), _protect_cell(term.target), term.note])
    return buffer.getvalue()


def _detect_delimiter(text: str) -> str:
    """Separador más frecuente en la primera línea con contenido (coma si no hay ninguno).

    ``csv.Sniffer`` falla con muestras cortas o con texto japonés; contar en la
    primera línea es predecible y basta para lo que exportan Excel y LibreOffice.
    """
    first = next((line for line in text.splitlines() if line.strip()), "")
    counts = {delimiter: first.count(delimiter) for delimiter in _CSV_DELIMITERS}
    best = max(counts, key=lambda delimiter: counts[delimiter])
    return best if counts[best] else ","


def _is_header(row: Sequence[str]) -> bool:
    return bool(row) and row[0].strip().casefold() in _HEADER_WORDS


def parse_csv(text: str) -> tuple[list[GlossaryTerm], int]:
    """Términos de un CSV y cuántas filas se descartaron.

    Acepta coma, punto y coma o tabulador; la cabecera es opcional. Columnas:
    original, traducción y (opcional) nota. Las filas vacías no cuentan como
    descartadas; las incompletas o demasiado largas sí.
    """
    text = text.removeprefix("﻿")
    rows = list(csv.reader(io.StringIO(text), delimiter=_detect_delimiter(text)))
    if rows and _is_header(rows[0]):
        rows = rows[1:]
    terms: list[GlossaryTerm] = []
    skipped = 0
    for row in rows:
        cells = [_unprotect_cell(cell) for cell in row]
        if not any(cell.strip() for cell in cells):
            continue
        try:
            source, target, *rest = cells
            terms.append(clean_term(GlossaryTerm(source, target, rest[0] if rest else "")))
        except (ValueError, GlossaryError):
            skipped += 1
    return terms, skipped


# ------------------------------------------------------------------------ Almacén
class GlossaryStore:
    """Glosarios guardados en la base local y el glosario activo.

    Lo modifica el hilo de la interfaz; el de traducción solo llama a
    :meth:`snapshot`, que devuelve una instantánea inmutable sin tocar la base.
    """

    def __init__(self, database: Database) -> None:
        self._db = database
        self._lock = threading.Lock()
        self._active: Glossary = EMPTY_GLOSSARY

    # ----------------------------------------------------------- Glosario activo
    def snapshot(self) -> Glossary:
        """Glosario activo (vacío si no hay ninguno). Seguro desde cualquier hilo."""
        with self._lock:
            return self._active

    @property
    def active_name(self) -> str:
        """Nombre del glosario activo, o ``""``."""
        return self.snapshot().name

    def activate(self, name: str) -> bool:
        """Activa ``name`` (``""`` desactiva). Devuelve ``False`` si no existe."""
        if not name:
            self._set_active(EMPTY_GLOSSARY)
            return True
        if name not in self.names():
            self._set_active(EMPTY_GLOSSARY)
            return False
        self._set_active(Glossary(name, tuple(self.terms(name))))
        return True

    def _set_active(self, glossary: Glossary) -> None:
        with self._lock:
            self._active = glossary

    def _refresh(self, name: str) -> None:
        if name and name == self.active_name:
            self._set_active(Glossary(name, tuple(self.terms(name))))

    # ------------------------------------------------------------------ Lectura
    def names(self) -> list[str]:
        """Nombres de los glosarios, en orden alfabético."""
        rows = self._query("SELECT name FROM glossaries ORDER BY casefold(name), name", ())
        return [str(name) for (name,) in rows]

    def terms(self, name: str) -> list[GlossaryTerm]:
        """Términos del glosario ``name`` ordenados por original."""
        rows = self._query(
            "SELECT t.source, t.target, t.note FROM glossary_terms AS t "
            "JOIN glossaries AS g ON g.id = t.glossary_id "
            "WHERE g.name = ? ORDER BY t.source",
            (name,),
        )
        return [GlossaryTerm(str(s), str(t), str(n)) for s, t, n in rows]

    # ------------------------------------------------------------- Escritura
    def create(self, name: str) -> str:
        """Crea un glosario vacío y devuelve su nombre normalizado."""
        name = clean_name(name)
        if self._exists_casefold(name):
            msg = f"ya existe un glosario llamado «{name}»"
            raise GlossaryError(msg)
        self._execute(
            [("INSERT INTO glossaries (name, created_at) VALUES (?, ?)", (name, time.time()))]
        )
        return name

    def ensure(self, name: str) -> str:
        """Devuelve el glosario ``name`` (sin distinguir mayúsculas), creándolo si falta."""
        cleaned = clean_name(name)
        for existing in self.names():
            if existing.casefold() == cleaned.casefold():
                return existing
        return self.create(cleaned)

    def rename(self, old: str, new: str) -> str:
        """Cambia el nombre de un glosario; si era el activo, sigue activo."""
        new = clean_name(new)
        if new != old and self._exists_casefold(new, exclude=old):
            msg = f"ya existe un glosario llamado «{new}»"
            raise GlossaryError(msg)
        self._execute([("UPDATE glossaries SET name = ? WHERE name = ?", (new, old))])
        if self.active_name == old:
            self.activate(new)
        return new

    def delete(self, name: str) -> None:
        """Borra un glosario y sus términos; si era el activo, ya no hay activo."""
        self._execute(
            [
                (
                    "DELETE FROM glossary_terms WHERE glossary_id = "
                    "(SELECT id FROM glossaries WHERE name = ?)",
                    (name,),
                ),
                (
                    "DELETE FROM glossary_ignored WHERE glossary_id = "
                    "(SELECT id FROM glossaries WHERE name = ?)",
                    (name,),
                ),
                ("DELETE FROM glossaries WHERE name = ?", (name,)),
            ]
        )
        if self.active_name == name:
            self._set_active(EMPTY_GLOSSARY)

    def set_term(self, name: str, term: GlossaryTerm, *, replaces: str | None = None) -> None:
        """Añade o actualiza un término. ``replaces`` es el original anterior si se editó."""
        term = clean_term(term)
        statements: list[_Statement] = []
        old_sources = {term.source}
        if replaces is not None:
            old_sources.add(replaces)
        # Un mismo término con otras mayúsculas se considera el mismo.
        old_sources.update(
            existing.source
            for existing in self.terms(name)
            if existing.source.casefold() == term.source.casefold()
        )
        statements.extend(
            (
                "DELETE FROM glossary_terms WHERE source = ? AND glossary_id = "
                "(SELECT id FROM glossaries WHERE name = ?)",
                (source, name),
            )
            for source in old_sources
        )
        statements.append(self._insert(name, term))
        self._execute(statements, require=name)
        self._refresh(name)

    def remove_terms(self, name: str, sources: Iterable[str]) -> None:
        """Quita términos por su texto original."""
        statements: list[_Statement] = [
            (
                "DELETE FROM glossary_terms WHERE source = ? AND glossary_id = "
                "(SELECT id FROM glossaries WHERE name = ?)",
                (source, name),
            )
            for source in sources
        ]
        if statements:
            self._execute(statements)
            self._refresh(name)

    def ignored(self, name: str) -> set[str]:
        """Sugerencias que el usuario descartó para el glosario ``name``."""
        rows = self._query(
            "SELECT i.source FROM glossary_ignored AS i "
            "JOIN glossaries AS g ON g.id = i.glossary_id WHERE g.name = ?",
            (name,),
        )
        return {str(source) for (source,) in rows}

    def ignore(self, name: str, sources: Iterable[str]) -> None:
        """No volver a sugerir ``sources`` para el glosario ``name``."""
        statements: list[_Statement] = [
            (
                "INSERT OR IGNORE INTO glossary_ignored (glossary_id, source) "
                "SELECT id, ? FROM glossaries WHERE name = ?",
                (source, name),
            )
            for source in sources
        ]
        if statements:
            self._execute(statements, require=name)

    def clear_ignored(self, name: str) -> None:
        """Vuelve a sugerir todo lo que se había ignorado en ``name``."""
        self._execute(
            [
                (
                    "DELETE FROM glossary_ignored WHERE glossary_id = "
                    "(SELECT id FROM glossaries WHERE name = ?)",
                    (name,),
                )
            ]
        )

    def import_terms(
        self, name: str, terms: Sequence[GlossaryTerm], *, overwrite: bool = True
    ) -> int:
        """Añade o actualiza varios términos en una sola transacción.

        Con ``overwrite=False`` los términos que ya existen se conservan tal cual
        (las correcciones del usuario ganan a una importación). Devuelve cuántos
        términos se escribieron.
        """
        existing = {term.source.casefold(): term.source for term in self.terms(name)}
        latest = {term.source.casefold(): clean_term(term) for term in terms}
        if not overwrite:
            latest = {key: term for key, term in latest.items() if key not in existing}
        statements: list[_Statement] = []
        for key, term in latest.items():
            old = existing.get(key)
            if old is not None:
                statements.append(
                    (
                        "DELETE FROM glossary_terms WHERE source = ? AND glossary_id = "
                        "(SELECT id FROM glossaries WHERE name = ?)",
                        (old, name),
                    )
                )
            statements.append(self._insert(name, term))
        if statements:
            self._execute(statements, require=name)
            self._refresh(name)
        return len(latest)

    def import_csv(self, name: str, path: Path) -> ImportReport:
        """Importa un CSV al glosario ``name`` (los términos repetidos se actualizan)."""
        try:
            if path.stat().st_size > MAX_CSV_BYTES:
                msg = f"el archivo pasa de {MAX_CSV_BYTES // (1024 * 1024)} MB"
                raise GlossaryError(msg)
            text = path.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError as error:
            msg = "el archivo no está en UTF-8 (guárdalo como «CSV UTF-8» en Excel)"
            raise GlossaryError(msg) from error
        except OSError as error:
            msg = f"no se pudo leer {path.name}: {error.strerror or error}"
            raise GlossaryError(msg) from error
        terms, skipped = parse_csv(text)
        imported = self.import_terms(name, terms)
        skipped += len(terms) - imported
        logger.info("Importados %d términos a «%s» (%d descartados)", imported, name, skipped)
        return ImportReport(imported, skipped)

    def export_csv(self, name: str, path: Path) -> int:
        """Escribe el glosario en CSV UTF-8 con BOM (Excel lo abre bien)."""
        terms = self.terms(name)
        try:
            path.write_text(format_csv(terms), encoding="utf-8-sig", newline="")
        except OSError as error:
            msg = f"no se pudo escribir {path.name}: {error.strerror or error}"
            raise GlossaryError(msg) from error
        return len(terms)

    # --------------------------------------------------------------- SQLite
    @staticmethod
    def _insert(name: str, term: GlossaryTerm) -> _Statement:
        return (
            "INSERT INTO glossary_terms (glossary_id, source, target, note) "
            "SELECT id, ?, ?, ? FROM glossaries WHERE name = ?",
            (term.source, term.target, term.note, name),
        )

    def _exists_casefold(self, name: str, *, exclude: str | None = None) -> bool:
        return any(
            existing.casefold() == name.casefold() and existing != exclude
            for existing in self.names()
        )

    def _query(self, sql: str, parameters: tuple[object, ...]) -> list[tuple[object, ...]]:
        try:
            return list(self._db.connection().execute(sql, parameters).fetchall())
        except sqlite3.Error as error:
            msg = f"no se pudo leer el glosario: {error}"
            raise GlossaryError(msg) from error

    def _execute(
        self,
        statements: Sequence[_Statement],
        *,
        require: str | None = None,
    ) -> None:
        try:
            connection = self._db.connection()
            with connection:
                if require is not None:
                    found = connection.execute(
                        "SELECT 1 FROM glossaries WHERE name = ?", (require,)
                    ).fetchone()
                    if found is None:
                        msg = f"no existe el glosario «{require}»"
                        raise GlossaryError(msg)
                for sql, parameters in statements:
                    connection.execute(sql, parameters)
        except sqlite3.Error as error:
            msg = f"no se pudo guardar el glosario: {error}"
            raise GlossaryError(msg) from error
