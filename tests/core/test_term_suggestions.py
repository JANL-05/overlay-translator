"""Pruebas de las sugerencias de términos."""

from __future__ import annotations

import time

import pytest

from overlay_translator.core.history import HistoryEntry
from overlay_translator.core.term_suggestions import (
    EXAMPLE_LENGTH,
    MAX_ENTRIES,
    SuggestionKind,
    find_candidates,
    suggest_terms,
)


def entry(source: str, translation: str = "") -> HistoryEntry:
    return HistoryEntry(source, translation or f"[es] {source}", "Fake", 0.0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("桜井さん、おはよう！", {"桜井": SuggestionKind.HONORIFIC}),
        ("大好きな桜井先輩", {"桜井": SuggestionKind.HONORIFIC}),
        ("ミスター・スミスくん", {"ミスター・スミス": SuggestionKind.HONORIFIC}),
        ("【アリス】", {"アリス": SuggestionKind.SPEAKER}),
        ("桜", {"桜": SuggestionKind.SPEAKER}),
        ("アリス「こんにちは」", {"アリス": SuggestionKind.SPEAKER}),
        ("皆さん、お兄さんと王様に会った", {}),
        ("テレビを見た", {"テレビ": SuggestionKind.KATAKANA}),
        ("ーー！", {}),
        ("はい", {}),
    ],
)
def test_find_candidates(text: str, expected: dict[str, SuggestionKind]) -> None:
    assert find_candidates(text) == expected


def test_strongest_signal_wins_in_one_sentence() -> None:
    assert find_candidates("アリスさん") == {"アリス": SuggestionKind.HONORIFIC}


def test_suggestions_are_ranked_and_filtered() -> None:
    entries = [
        entry("桜"),
        entry("おはよう、アリスさん"),
        entry("桜"),
        entry("テレビとテレビ"),
        entry("テレビを消して"),
        entry("アリスさん、待って"),
        entry("一度だけのリンゴ"),
        entry("桜井さんとアリス", "Sakurai y Alice"),
    ]

    suggestions = suggest_terms(entries)

    # 桜: 2 frases como hablante (3 + 3); アリス: 2 con tratamiento y 1 en katakana.
    assert [s.source for s in suggestions] == ["桜", "アリス", "テレビ"]
    alice = suggestions[1]
    assert alice.count == 3
    assert alice.score == 2 + 2 + 1
    assert alice.kinds == {SuggestionKind.HONORIFIC, SuggestionKind.KATAKANA}
    assert alice.kinds_label == "tratamiento, katakana"
    assert (alice.example, alice.example_translation) == ("桜井さんとアリス", "Sakurai y Alice")


def test_excluded_terms_and_limits() -> None:
    entries = [entry("アリスさん"), entry("アリスさん"), entry("ボブさん"), entry("ボブさん")]

    assert [s.source for s in suggest_terms(entries, exclude=["アリス"])] == ["ボブ"]
    assert suggest_terms(entries, min_count=3) == []
    assert len(suggest_terms(entries, limit=1)) == 1


def test_long_examples_are_shortened() -> None:
    long_text = "アリスさん" + "あ" * 300
    suggestion = suggest_terms([entry(long_text), entry(long_text)])[0]

    assert len(suggestion.example) == EXAMPLE_LENGTH
    assert suggestion.example.endswith("…")


def test_full_history_is_fast() -> None:
    entries = [
        entry(f"アリスさん、今日は{index}回目のテレビだね。桜井先輩も来るって。")
        for index in range(MAX_ENTRIES)
    ]

    started = time.perf_counter()
    suggestions = suggest_terms(entries)
    elapsed = time.perf_counter() - started

    assert {s.source for s in suggestions} >= {"アリス", "テレビ", "桜井"}
    # Margen amplio para máquinas de CI lentas; en un equipo normal tarda unos 50 ms.
    assert elapsed < 1.5


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Elder: Our village was attacked by Lord Varkas.",
            {"Elder": SuggestionKind.SPEAKER, "Varkas": SuggestionKind.HONORIFIC},
        ),
        ("[Mira]: Over here!", {"Mira": SuggestionKind.SPEAKER}),
        (
            "You must reach the Iron Keep, Alice.",
            {
                "Iron Keep": SuggestionKind.CAPITALIZED,
                "Alice": SuggestionKind.CAPITALIZED,
            },
        ),
        ("The Iron Keep is north.", {"Iron Keep": SuggestionKind.CAPITALIZED}),
        ("Captain Reyes's ship sails today.", {"Reyes": SuggestionKind.HONORIFIC}),
        (
            "Use a Potion to restore HP.",
            {
                "Potion": SuggestionKind.CAPITALIZED,
                "HP": SuggestionKind.CAPITALIZED,
            },
        ),
        ("See you on Friday, I promise. OK?", {}),
        ("Items", {}),
        ('"Run!" said Mira\'s brother.', {"Mira": SuggestionKind.CAPITALIZED}),
    ],
)
def test_find_candidates_in_english(text: str, expected: dict[str, SuggestionKind]) -> None:
    assert find_candidates(text, "en") == expected


def test_english_suggestions_use_english_rules() -> None:
    entries = [entry("Elder: Welcome."), entry("Elder: Be careful."), entry("アリスさん")]

    suggestions = suggest_terms(entries, language="en")

    assert [(s.source, s.kinds_label, s.count) for s in suggestions] == [("Elder", "hablante", 2)]
    assert suggest_terms(entries) == []
