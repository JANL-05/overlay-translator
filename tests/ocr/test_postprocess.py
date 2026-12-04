"""Pruebas de normalización, furigana, agrupación y orden de lectura."""

from __future__ import annotations

import pytest

from overlay_translator.core.models import Region
from overlay_translator.ocr.base import TextLine, TextOrientation
from overlay_translator.ocr.postprocess import (
    build_blocks,
    filter_furigana,
    is_kana_only,
    normalize_text,
    orientation_of,
)


def line(  # noqa: PLR0917 - forma compacta para describir cajas en las pruebas
    text: str, left: int, top: int, width: int, height: int, score: float = 0.99
) -> TextLine:
    return TextLine(text=text, box=Region(left, top, width, height), score=score)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("こ ん に ち は", "こんにちは"),
        ("ｱｲﾃﾑ", "アイテム"),
        ("ＨＰ　１００", "HP 100"),  # noqa: RUF001 - ancho completo a propósito
        ("  Start   Game ", "Start Game"),
        ("魔王 を 倒せ！", "魔王を倒せ!"),
    ],
)
def test_normalize_text(raw: str, expected: str) -> None:
    assert normalize_text(raw) == expected


def test_is_kana_only() -> None:
    assert is_kana_only("まおう")
    assert is_kana_only("ゆうしゃ")
    assert is_kana_only("ステータス")
    assert not is_kana_only("魔王")
    assert not is_kana_only("HP")


def test_orientation_of() -> None:
    assert orientation_of(Region(0, 0, 40, 300), "吾輩は猫") is TextOrientation.VERTICAL
    assert orientation_of(Region(0, 0, 300, 40), "吾輩は猫") is TextOrientation.HORIZONTAL
    assert orientation_of(Region(0, 0, 30, 60), "猫") is TextOrientation.HORIZONTAL


def test_furigana_above_horizontal_line_is_removed() -> None:
    base = line("魔王を倒す勇者", 8, 39, 227, 35)
    ruby = line("まおうたおゆうしゃ", 10, 11, 188, 16)
    assert filter_furigana([ruby, base]) == [base]


def test_small_kana_line_far_away_is_kept() -> None:
    base = line("魔王を倒す勇者", 8, 200, 227, 35)
    note = line("おしらせ", 10, 11, 80, 16)
    assert filter_furigana([note, base]) == [note, base]


def test_kanji_line_is_never_furigana() -> None:
    base = line("魔王を倒す勇者", 8, 39, 227, 35)
    small = line("注意", 10, 11, 40, 16)
    assert filter_furigana([small, base]) == [small, base]


def test_furigana_right_of_vertical_column_is_removed() -> None:
    base = TextLine("吾輩は猫", Region(100, 10, 36, 160), 0.99, TextOrientation.VERTICAL)
    ruby = TextLine("わがはい", Region(137, 10, 14, 60), 0.99, TextOrientation.VERTICAL)
    assert filter_furigana([ruby, base]) == [base]


def test_dialogue_lines_form_one_block() -> None:
    blocks = build_blocks(
        [
            line("この村は最近、魔物に", 30, 68, 600, 32),
            line("村長「よく来てくれた。", 30, 20, 400, 32),
            line("どうか力を貸してくれ」", 30, 116, 500, 32),
        ]
    )
    assert len(blocks) == 1
    assert blocks[0].text == "村長「よく来てくれた。この村は最近、魔物にどうか力を貸してくれ」"
    assert blocks[0].box == Region(30, 20, 600, 128)


def test_menu_items_are_separate_blocks_in_reading_order() -> None:
    blocks = build_blocks(
        [
            line("セーブ", 520, 15, 90, 36),
            line("アイテム", 20, 15, 120, 36),
            line("装備", 300, 15, 60, 36),
        ]
    )
    assert [block.text for block in blocks] == ["アイテム", "装備", "セーブ"]


def test_fragments_of_same_row_are_joined() -> None:
    blocks = build_blocks(
        [
            line("魔王を倒してくれないか？", 118, 24, 346, 46),
            line("勇者よ、", 10, 25, 97, 44),
        ]
    )
    assert [block.text for block in blocks] == ["勇者よ、魔王を倒してくれないか?"]


def test_latin_text_keeps_spaces_between_lines() -> None:
    blocks = build_blocks([line("Press any", 10, 10, 120, 20), line("key", 10, 34, 40, 20)])
    assert blocks[0].text == "Press any key"


def test_title_and_body_are_not_merged() -> None:
    title = line("第一章", 10, 10, 200, 60)
    blocks = build_blocks([title, line("物語の始まり", 10, 75, 200, 24)])
    assert len(blocks) == 2


def test_vertical_columns_read_right_to_left() -> None:
    left_col = line("名前はまだ無い", 36, 13, 40, 309)
    right_col = line("吾輩は猫である", 96, 10, 40, 313)
    blocks = build_blocks([left_col, right_col])
    assert len(blocks) == 1
    assert blocks[0].orientation is TextOrientation.VERTICAL
    assert blocks[0].text == "吾輩は猫である名前はまだ無い"


def test_low_score_and_empty_lines_are_dropped() -> None:
    blocks = build_blocks(
        [line("ノイズ", 0, 0, 50, 20, score=0.2), line("  ", 0, 50, 50, 20)], min_score=0.5
    )
    assert blocks == ()


def test_furigana_filter_can_be_disabled() -> None:
    lines = [line("まおう", 10, 11, 60, 16), line("魔王", 8, 39, 80, 35)]
    assert len(build_blocks(lines, remove_furigana=False)) == 2
    assert [b.text for b in build_blocks(lines)] == ["魔王"]


def test_blocks_on_same_row_are_ordered_left_to_right_despite_jitter() -> None:
    blocks = build_blocks(
        [
            line("セーブ", 520, 14, 90, 36),
            line("アイテム", 20, 16, 120, 36),
            line("装備", 300, 15, 60, 36),
        ]
    )
    assert [block.text for block in blocks] == ["アイテム", "装備", "セーブ"]


def test_rows_are_ordered_top_to_bottom() -> None:
    blocks = build_blocks([line("下", 10, 200, 40, 36), line("上", 300, 10, 40, 36)])
    assert [block.text for block in blocks] == ["上", "下"]


def test_speaker_name_above_dialogue_is_a_separate_block() -> None:
    blocks = build_blocks(
        [
            line("村長", 30, 14, 58, 30),
            line("よく来てくれた、旅の者よ。この村は最近、", 30, 58, 560, 30),
            line("魔物に襲われて困っておるのじゃ。", 30, 104, 450, 30),
        ]
    )
    assert [block.text for block in blocks] == [
        "村長",
        "よく来てくれた、旅の者よ。この村は最近、魔物に襲われて困っておるのじゃ。",
    ]


@pytest.mark.parametrize("name", ["【村長】", "村長：", "Aldeano:"])
def test_bracketed_or_colon_label_is_separate(name: str) -> None:
    blocks = build_blocks(
        [line(name, 30, 14, 300, 30), line("この村は最近、魔物に襲われて", 30, 54, 380, 30)]
    )
    assert len(blocks) == 2


def test_line_opening_quotes_starts_new_block() -> None:
    blocks = build_blocks(
        [
            line("旅人は静かに村へ入った。", 30, 14, 330, 30),
            line("「ここが噂の村か……」", 30, 54, 300, 30),
        ]
    )
    assert len(blocks) == 2


def test_short_last_line_of_paragraph_stays_joined() -> None:
    blocks = build_blocks(
        [
            line("この村は最近、魔物に襲われて", 30, 14, 400, 30),
            line("困っておる。", 30, 54, 170, 30),
        ]
    )
    assert [block.text for block in blocks] == ["この村は最近、魔物に襲われて困っておる。"]


def test_vertical_speaker_name_column_is_separate() -> None:
    blocks = build_blocks(
        [line("村長", 300, 10, 30, 70), line("よく来てくれた旅の者よ", 256, 10, 30, 330)]
    )
    assert [block.text for block in blocks] == ["村長", "よく来てくれた旅の者よ"]


def test_vertical_detection_can_be_disabled() -> None:
    tall = line("I", 10, 10, 20, 80)
    word = line("OK", 40, 10, 20, 80)

    assert build_blocks([word])[0].orientation is TextOrientation.VERTICAL
    blocks = build_blocks([tall, word], vertical=False)
    assert all(block.orientation is TextOrientation.HORIZONTAL for block in blocks)
