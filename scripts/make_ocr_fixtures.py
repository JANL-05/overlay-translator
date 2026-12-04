"""Genera las imágenes de prueba del OCR (``tests/fixtures/ocr``).

Se versionan las imágenes resultantes para que las pruebas no dependan de tener
una fuente japonesa instalada. Para regenerarlas hace falta Noto Sans CJK (y una
fuente latina, como DejaVu Sans, para la imagen en inglés):

    uv run python scripts/make_ocr_fixtures.py --font /ruta/NotoSansCJK-Regular.ttc \
        --latin-font /ruta/DejaVuSans.ttf
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ocr"

DIALOGUE = (
    "村長「よく来てくれた、旅の者よ。",
    "この村は最近、魔物に襲われて困っておるのじゃ。",
    "どうか力を貸してはくれんかのう……」",
)
ENGLISH = (
    "Welcome, traveler. Our village has been attacked by",
    "monsters lately. Won't you lend us your strength?",
)
VISUAL_NOVEL = (
    "よく来てくれた、旅の者よ。この村は最近、",
    "魔物に襲われて困っておるのじゃ。",
)


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def dialogue(font: Path) -> Image.Image:
    """Cuadro de diálogo de tres líneas, texto blanco sobre gris oscuro."""
    image = Image.new("RGB", (900, 170), (30, 30, 40))
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(DIALOGUE):
        draw.text((30, 20 + i * 48), line, font=_font(font, 28), fill=(255, 255, 255))
    return image


def menu(font: Path) -> Image.Image:
    """Tres opciones de menú separadas, con contorno sobre fondo azul."""
    image = Image.new("RGB", (760, 70), (20, 40, 110))
    draw = ImageDraw.Draw(image)
    for x, label in ((20, "アイテム"), (300, "装備"), (520, "セーブ")):
        draw.text(
            (x, 15),
            label,
            font=_font(font, 30),
            fill=(255, 255, 255),
            stroke_width=2,
            stroke_fill=(0, 0, 0),
        )
    return image


def vertical(font: Path) -> Image.Image:
    """Dos columnas verticales que se leen de derecha a izquierda."""
    image = Image.new("RGB", (170, 340), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    for column_x, text in ((100, "吾輩は猫である"), (40, "名前はまだ無い")):
        for i, char in enumerate(text):
            draw.text((column_x, 12 + i * 44), char, font=_font(font, 32), fill=(0, 0, 0))
    return image


def furigana(font: Path) -> Image.Image:
    """Línea con furigana encima de cada palabra en kanji."""
    image = Image.new("RGB", (420, 90), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.text((10, 30), "魔王を倒す勇者", font=_font(font, 32), fill=(0, 0, 0))
    small = _font(font, 14)
    for x, ruby in ((14, "まおう"), (90, "たお"), (150, "ゆうしゃ")):
        draw.text((x, 12), ruby, font=small, fill=(0, 0, 0))
    return image


def visual_novel(font: Path) -> Image.Image:
    """Caja de novela visual: nombre en amarillo justo encima del diálogo en blanco."""
    image = Image.new("RGB", (900, 190), (70, 110, 160))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 899, 189), fill=(20, 20, 35))
    draw.text((30, 14), "村長", font=_font(font, 28), fill=(255, 210, 60))
    draw.text((30, 58), VISUAL_NOVEL[0], font=_font(font, 28), fill=(255, 255, 255))
    draw.text((30, 104), VISUAL_NOVEL[1], font=_font(font, 28), fill=(255, 255, 255))
    return image


def english(font: Path) -> Image.Image:
    """Caja de diálogo en inglés: nombre en amarillo encima de dos líneas en blanco."""
    image = Image.new("RGB", (900, 170), (20, 20, 35))
    draw = ImageDraw.Draw(image)
    draw.text((30, 14), "Elder", font=_font(font, 28), fill=(255, 210, 60))
    for i, line in enumerate(ENGLISH):
        draw.text((30, 58 + i * 46), line, font=_font(font, 28), fill=(255, 255, 255))
    return image


def main() -> None:
    """Escribe las imágenes en ``tests/fixtures/ocr``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", type=Path, required=True, help="fuente con glifos japoneses")
    parser.add_argument("--latin-font", type=Path, required=True, help="fuente latina (inglés)")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, build in (
        ("dialogue", dialogue),
        ("menu", menu),
        ("vertical", vertical),
        ("furigana", furigana),
        ("visual_novel", visual_novel),
    ):
        path = OUT / f"{name}.png"
        build(args.font).save(path, optimize=True)
        print(f"{path} ({path.stat().st_size} bytes)")
    path = OUT / "english.png"
    english(args.latin_font).save(path, optimize=True)
    print(f"{path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
