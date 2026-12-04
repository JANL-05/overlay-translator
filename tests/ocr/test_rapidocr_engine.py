"""Pruebas de RapidOCR con el modelo PP-OCRv6 small incluido en el paquete.

No necesitan red: el modelo small viene dentro de la rueda de rapidocr.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from overlay_translator.config.settings import OcrDevice, OcrModelSize, OcrSettings
from overlay_translator.core.capture import LatestSlot
from overlay_translator.core.models import Frame, Region
from overlay_translator.ocr.base import OcrError, TextOrientation
from overlay_translator.ocr.postprocess import build_blocks
from overlay_translator.ocr.preprocess import PreprocessConfig, preprocess
from overlay_translator.ocr.rapidocr_engine import RapidOcrEngine, build_params, quad_to_region
from overlay_translator.ocr.worker import OcrWorker
from tests.ocr.images import load_bgra

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture(scope="module")
def engine(tmp_path_factory: pytest.TempPathFactory) -> Iterator[RapidOcrEngine]:
    with RapidOcrEngine(models_dir=tmp_path_factory.mktemp("models")) as ocr:
        yield ocr


def read_blocks(engine: RapidOcrEngine, name: str) -> list[str]:
    prepared = preprocess(load_bgra(name), PreprocessConfig())
    return [block.text for block in build_blocks(engine.recognize(prepared.image), min_score=0.5)]


def test_quad_to_region() -> None:
    quad = [[10.2, 25.0], [107.0, 26.0], [106.0, 69.6], [9.4, 67.0]]
    assert quad_to_region(quad) == Region(9, 25, 98, 45)


def test_build_params_small_uses_bundled_model(tmp_path: Path) -> None:
    params = build_params(
        model=OcrModelSize.SMALL,
        device=OcrDevice.CPU,
        threads=2,
        min_score=0.5,
        models_dir=tmp_path,
    )
    assert params["Det.limit_type"] == "max"
    assert params["EngineConfig.onnxruntime.intra_op_num_threads"] == 2
    assert params["EngineConfig.onnxruntime.use_dml"] is False
    assert "Global.model_root_dir" not in params


def test_build_params_medium_downloads_to_user_dir(tmp_path: Path) -> None:
    params = build_params(
        model=OcrModelSize.MEDIUM,
        device=OcrDevice.DIRECTML,
        threads=4,
        min_score=0.3,
        models_dir=tmp_path,
    )
    assert params["Global.model_root_dir"] == str(tmp_path)
    assert params["EngineConfig.onnxruntime.use_dml"] is True


def test_reads_dialogue_as_one_block(engine: RapidOcrEngine) -> None:
    assert read_blocks(engine, "dialogue") == [
        "村長「よく来てくれた、旅の者よ。この村は最近、魔物に襲われて困っておるのじゃ。"
        "どうか力を貸してはくれんかのう......」"  # NFKC: … → ...
    ]


def test_reads_menu_items_separately(engine: RapidOcrEngine) -> None:
    assert read_blocks(engine, "menu") == ["アイテム", "装備", "セーブ"]


def test_reads_vertical_text_right_to_left(engine: RapidOcrEngine) -> None:
    prepared = preprocess(load_bgra("vertical"), PreprocessConfig())
    blocks = build_blocks(engine.recognize(prepared.image))
    assert [block.text for block in blocks] == ["吾輩は猫である名前はまだ無い"]
    assert blocks[0].orientation is TextOrientation.VERTICAL


def test_removes_furigana(engine: RapidOcrEngine) -> None:
    assert read_blocks(engine, "furigana") == ["魔王を倒す勇者"]


def test_closed_engine_raises(tmp_path: Path) -> None:
    ocr = RapidOcrEngine(models_dir=tmp_path)
    ocr.close()
    with pytest.raises(OcrError, match="cerrado"):
        ocr.recognize(preprocess(load_bgra("menu"), PreprocessConfig()).image)


def test_visual_novel_name_is_separate_and_keeps_colors(engine: RapidOcrEngine) -> None:
    image = load_bgra("visual_novel")
    height, width = image.shape[:2]
    region = Region(200, 700, width, height)
    frame = Frame(image=image, region=region, captured_at_ns=0, sequence=1, backend="test")
    worker = OcrWorker(lambda: engine, LatestSlot(), LatestSlot(), OcrSettings())
    result = worker.process(engine, frame)

    assert [block.text for block in result.blocks] == [
        "村長",
        "よく来てくれた、旅の者よ。この村は最近、魔物に襲われて困っておるのじゃ。",
    ]
    name, dialogue = result.blocks
    assert name.box.top >= region.top
    assert name.colors is not None
    assert dialogue.colors is not None
    red, green, blue = name.colors.foreground
    assert red > 200 and green > 160 and blue < 140  # amarillo
    assert min(dialogue.colors.foreground) > 200  # blanco
    assert max(dialogue.colors.background) < 60  # fondo oscuro de la caja


def test_build_params_maps_game_language(tmp_path: Path) -> None:
    from rapidocr import LangRec  # noqa: PLC0415

    def rec(language: str) -> object:
        return build_params(
            model=OcrModelSize.SMALL,
            device=OcrDevice.CPU,
            threads=2,
            min_score=0.5,
            models_dir=tmp_path,
            language=language,
        )["Rec.lang_type"]

    assert rec("ja") is LangRec.JAPAN
    assert rec("en") is LangRec.EN


def test_reads_english_with_bundled_model(tmp_path: Path) -> None:
    image = load_bgra("english")
    height, width = image.shape[:2]
    frame = Frame(
        image=image,
        region=Region(0, 0, width, height),
        captured_at_ns=0,
        sequence=1,
        backend="test",
    )
    with RapidOcrEngine(models_dir=tmp_path, language="en") as ocr:
        worker = OcrWorker(lambda: ocr, LatestSlot(), LatestSlot(), OcrSettings(), language="en")
        result = worker.process(ocr, frame)

    assert [block.text for block in result.blocks] == [
        "Elder",
        "Welcome, traveler. Our village has been attacked by monsters lately. "
        "Won't you lend us your strength?",
    ]
    assert all(block.orientation is TextOrientation.HORIZONTAL for block in result.blocks)
    assert not list(tmp_path.iterdir())  # nada descargado: el modelo es el incluido
