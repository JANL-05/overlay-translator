"""Pruebas de los glosarios: búsqueda de términos, CSV y almacén."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import pytest

from overlay_translator.core.database import Database
from overlay_translator.core.glossary import (
    EMPTY_GLOSSARY,
    MAX_CSV_BYTES,
    MAX_TERM_LENGTH,
    Glossary,
    GlossaryError,
    GlossaryStore,
    GlossaryTerm,
    cache_key_with_terms,
    clean_name,
    clean_term,
    format_csv,
    merge_terms,
    parse_csv,
    terms_fingerprint,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

SAKURA = GlossaryTerm("桜", "Sakura", "protagonista")
SAKURAI = GlossaryTerm("桜井", "Sakurai")
AL = GlossaryTerm("Al", "Alberto")


# ------------------------------------------------------------------- Búsqueda
def test_find_prefers_longest_term_and_keeps_order() -> None:
    glossary = Glossary("Juego", (SAKURA, SAKURAI))

    assert glossary.find("桜井さんと桜") == (SAKURAI, SAKURA)
    assert glossary.find("桜と桜") == (SAKURA,)
    assert glossary.find("こんにちは") == ()


def test_latin_terms_need_word_boundaries_and_ignore_case() -> None:
    glossary = Glossary("Juego", (AL,))

    assert glossary.find("Always") == ()
    assert glossary.find("al dijo: AL!") == (AL,)
    assert glossary.find("Al1") == ()


def test_replace_renders_terms_and_escapes_the_rest() -> None:
    glossary = Glossary("Juego", (SAKURAI, SAKURA))

    text = glossary.replace("<桜井>と桜", lambda term: f"[{term.target}]", str.upper)

    assert text == "<[Sakurai]>と[Sakura]"


def test_empty_glossary_finds_nothing() -> None:
    assert not EMPTY_GLOSSARY
    assert EMPTY_GLOSSARY.find("桜") == ()
    assert EMPTY_GLOSSARY.replace("a<b", str, lambda part: part + "!") == "a<b!"


def test_incomplete_and_duplicate_terms_are_ignored() -> None:
    glossary = Glossary(
        "Juego", (GlossaryTerm("桜", ""), GlossaryTerm("al", "x"), GlossaryTerm("AL", "y"))
    )

    assert len(glossary) == 1
    assert glossary.find("al") == (GlossaryTerm("AL", "y"),)


def test_fingerprint_depends_on_terms_not_order() -> None:
    assert terms_fingerprint([SAKURA, AL]) == terms_fingerprint([AL, SAKURA])
    assert terms_fingerprint([SAKURA]) != terms_fingerprint([GlossaryTerm("桜", "Cerezo")])
    assert cache_key_with_terms("deepl:ja>es", ()) == "deepl:ja>es"
    assert cache_key_with_terms("deepl:ja>es", [SAKURA]).startswith("deepl:ja>es|glossary:")


def test_merge_terms_deduplicates() -> None:
    assert merge_terms([(SAKURA, AL), (AL, SAKURAI)]) == (SAKURA, AL, SAKURAI)


# ------------------------------------------------------------------ Validación
def test_clean_name_and_term() -> None:
    assert clean_name("  Mi   juego ") == "Mi juego"
    assert clean_term(GlossaryTerm(" 桜 ", " Sakura ", " chica  protagonista ")) == GlossaryTerm(
        "桜", "Sakura", "chica protagonista"
    )
    with pytest.raises(GlossaryError, match="nombre"):
        clean_name("   ")
    with pytest.raises(GlossaryError, match="traducción"):
        clean_term(GlossaryTerm("桜", " "))
    with pytest.raises(GlossaryError, match="caracteres"):
        clean_term(GlossaryTerm("桜" * (MAX_TERM_LENGTH + 1), "x"))


# ------------------------------------------------------------------------ CSV
@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_parse_csv_detects_delimiter_and_header(delimiter: str) -> None:
    text = delimiter.join(["original", "traduccion", "nota"]) + "\n"
    text += delimiter.join(["桜", "Sakura", "protagonista"]) + "\n"
    text += delimiter.join(["村長", "Alcalde"]) + "\n"

    terms, skipped = parse_csv("﻿" + text)

    assert terms == [SAKURA, GlossaryTerm("村長", "Alcalde")]
    assert skipped == 0


def test_parse_csv_without_header_skips_bad_rows() -> None:
    terms, skipped = parse_csv('桜,Sakura\n\n只一列\n,vacío\n"a, b",c\n')

    assert terms == [GlossaryTerm("桜", "Sakura"), GlossaryTerm("a, b", "c")]
    assert skipped == 2


def test_csv_round_trip_protects_formulas() -> None:
    terms = [GlossaryTerm("=HYPERLINK()", "-1", "@nota"), GlossaryTerm("桜", "Sakura")]

    text = format_csv(terms)

    assert "'=HYPERLINK()" in text
    assert "'-1" in text
    assert parse_csv(text) == (terms, 0)


# --------------------------------------------------------------------- Almacén
@pytest.fixture
def store() -> Iterator[GlossaryStore]:
    database = Database(None)
    yield GlossaryStore(database)
    database.close()


def test_create_list_and_reject_duplicates(store: GlossaryStore) -> None:
    store.create("Zelda")
    store.create("  ace   attorney ")

    assert store.names() == ["ace attorney", "Zelda"]
    with pytest.raises(GlossaryError, match="ya existe"):
        store.create("ZELDA")
    assert store.ensure("zelda") == "Zelda"
    assert store.ensure("Nuevo") == "Nuevo"


def test_set_term_updates_and_replaces(store: GlossaryStore) -> None:
    store.create("Juego")
    store.set_term("Juego", GlossaryTerm("桜", "Cerezo"))
    store.set_term("Juego", SAKURA)
    store.set_term("Juego", GlossaryTerm("sakura", "Sakura"))
    store.set_term("Juego", GlossaryTerm("SAKURA", "Sakura-chan"))

    assert store.terms("Juego") == [GlossaryTerm("SAKURA", "Sakura-chan"), SAKURA]

    store.set_term("Juego", GlossaryTerm("桜井", "Sakurai"), replaces="桜")

    assert [term.source for term in store.terms("Juego")] == ["SAKURA", "桜井"]


def test_set_term_requires_existing_glossary(store: GlossaryStore) -> None:
    with pytest.raises(GlossaryError, match="no existe"):
        store.set_term("Falta", SAKURA)


def test_active_snapshot_follows_edits(store: GlossaryStore) -> None:
    store.create("Juego")
    assert store.activate("Juego")
    assert store.snapshot().find("桜") == ()

    store.set_term("Juego", SAKURA)
    assert store.snapshot().find("桜") == (SAKURA,)

    store.remove_terms("Juego", ["桜"])
    assert store.snapshot().find("桜") == ()


def test_activate_missing_or_none(store: GlossaryStore) -> None:
    assert not store.activate("Falta")
    assert store.active_name == ""
    assert store.activate("")
    assert store.snapshot() is EMPTY_GLOSSARY


def test_rename_and_delete_keep_active_consistent(store: GlossaryStore) -> None:
    store.create("Viejo")
    store.set_term("Viejo", SAKURA)
    store.activate("Viejo")

    assert store.rename("Viejo", "Nuevo") == "Nuevo"
    assert store.active_name == "Nuevo"
    assert store.terms("Nuevo") == [SAKURA]

    store.create("Otro")
    with pytest.raises(GlossaryError, match="ya existe"):
        store.rename("Nuevo", "otro")
    assert store.rename("Nuevo", "nuevo") == "nuevo"

    store.delete("nuevo")
    assert store.names() == ["Otro"]
    assert store.active_name == ""
    assert store.terms("nuevo") == []


def test_import_terms_merges(store: GlossaryStore) -> None:
    store.create("Juego")
    store.set_term("Juego", GlossaryTerm("Sakura", "Cerezo"))

    count = store.import_terms(
        "Juego", [GlossaryTerm("SAKURA", "Sakura"), AL, GlossaryTerm("al", "Al")]
    )

    assert count == 2
    assert store.terms("Juego") == [GlossaryTerm("SAKURA", "Sakura"), GlossaryTerm("al", "Al")]


def test_csv_import_and_export(store: GlossaryStore, tmp_path: Path) -> None:
    store.create("Juego")
    source = tmp_path / "entrada.csv"
    source.write_text("original;traduccion;nota\n桜;Sakura;protagonista\n;falta\n", "utf-8-sig")

    report = store.import_csv("Juego", source)

    assert (report.imported, report.skipped) == (1, 1)
    target = tmp_path / "salida.csv"
    assert store.export_csv("Juego", target) == 1
    assert target.read_bytes().startswith(b"\xef\xbb\xbf")
    assert parse_csv(target.read_text("utf-8-sig")) == ([SAKURA], 0)


def test_csv_import_errors(store: GlossaryStore, tmp_path: Path) -> None:
    store.create("Juego")
    latin1 = tmp_path / "latin1.csv"
    latin1.write_bytes("año,year\n".encode("latin-1"))
    big = tmp_path / "grande.csv"
    big.write_bytes(b"a,b\n" * (MAX_CSV_BYTES // 4 + 1))

    with pytest.raises(GlossaryError, match="UTF-8"):
        store.import_csv("Juego", latin1)
    with pytest.raises(GlossaryError, match="MB"):
        store.import_csv("Juego", big)
    with pytest.raises(GlossaryError, match="leer"):
        store.import_csv("Juego", tmp_path / "falta.csv")
    with pytest.raises(GlossaryError, match="escribir"):
        store.export_csv("Juego", tmp_path / "falta" / "x.csv")


def test_snapshot_is_safe_from_other_threads(store: GlossaryStore) -> None:
    store.create("Juego")
    store.set_term("Juego", SAKURA)
    store.activate("Juego")
    seen: list[Glossary] = []

    thread = threading.Thread(target=lambda: seen.append(store.snapshot()))
    thread.start()
    thread.join()

    assert seen[0].find("桜") == (SAKURA,)


def test_ignored_suggestions_per_glossary(store: GlossaryStore) -> None:
    store.create("A")
    store.create("B")

    store.ignore("A", ["テレビ", "ドア", "テレビ"])

    assert store.ignored("A") == {"テレビ", "ドア"}
    assert store.ignored("B") == set()
    store.rename("A", "C")
    assert store.ignored("C") == {"テレビ", "ドア"}
    store.clear_ignored("C")
    assert store.ignored("C") == set()

    store.ignore("C", ["ドア"])
    store.delete("C")
    store.create("C")
    assert store.ignored("C") == set()
    with pytest.raises(GlossaryError, match="no existe"):
        store.ignore("Falta", ["x"])


def test_import_terms_can_keep_existing(store: GlossaryStore) -> None:
    store.create("Juego")
    store.set_term("Juego", GlossaryTerm("桜", "Sakura-chan"))

    written = store.import_terms("Juego", [GlossaryTerm("桜", "Sakura"), AL], overwrite=False)

    assert written == 1
    assert store.terms("Juego") == [AL, GlossaryTerm("桜", "Sakura-chan")]
