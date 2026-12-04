"""Limpieza y agrupación de las líneas reconocidas (lógica pura, sin motor).

El OCR devuelve líneas sueltas. Para traducir bien hay que:

1. **Normalizar** el texto (ancho completo/medio, espacios espurios entre kanji).
2. **Quitar el furigana**: los kana pequeños sobre (o a la derecha de) los kanji
   salen como una línea aparte y repetirían la lectura en la traducción.
3. **Agrupar** líneas en bloques: un diálogo de tres líneas es una sola frase, pero
   las opciones de un menú son textos independientes.
4. **Ordenar** en orden de lectura: horizontal de arriba abajo y de izquierda a
   derecha; vertical por columnas de **derecha a izquierda**.
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from typing import TYPE_CHECKING, Final

from overlay_translator.core.models import Region
from overlay_translator.ocr.base import TextBlock, TextLine, TextOrientation

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

VERTICAL_ASPECT: Final = 1.5
"""Una caja es vertical si su alto supera ``1.5`` veces su ancho (y tiene varios caracteres)."""
FURIGANA_MAX_RATIO: Final = 0.7
"""El furigana mide como mucho el 70 % del grosor de la línea que anota."""
LINE_GAP_RATIO: Final = 0.8
"""Separación máxima entre líneas de un mismo bloque, relativa al grosor de línea."""
SAME_ROW_GAP_RATIO: Final = 1.0
"""Hueco máximo entre fragmentos de una misma fila, relativo a su altura."""
SIZE_SIMILARITY: Final = 1.5
"""Líneas con grosores más distintos que esto no se agrupan (título vs. cuerpo)."""
LABEL_MAX_CHARS: Final = 8
"""Longitud máxima de una etiqueta suelta, como el nombre de quien habla."""
LABEL_MAX_LENGTH_RATIO: Final = 0.5
"""Una etiqueta ocupa menos de la mitad que la línea que la sigue."""

_OPENING_QUOTES: Final = frozenset("「『（(【〈《“\"'")
"""Un texto que empieza así abre una frase nueva (diálogo, cita o aparte)."""
_SENTENCE_MARKS: Final = frozenset("、。，．！？!?…「」『』")
"""Puntuación propia de una frase; un nombre no la lleva."""
_LABEL_ENDINGS: Final = ("：", ":")
_LABEL_BRACKETS: Final = (("【", "】"), ("[", "]"), ("〔", "〕"))

_CJK_CLASS = (
    r"　-〿"  # puntuación CJK
    r"぀-ヿ"  # hiragana y katakana
    r"ㇰ-ㇿ"  # extensiones de katakana
    r"㐀-䶿一-鿿豈-﫿"  # kanji
    r"＀-￯"  # formas de ancho completo
)
_SPACE_BETWEEN_CJK = re.compile(rf"(?<=[{_CJK_CLASS}])\s+(?=[{_CJK_CLASS}])")
_CJK_CHAR = re.compile(rf"[{_CJK_CLASS}]")
_KANA_ONLY = re.compile(r"^[぀-ヿㇰ-ㇿー・]+$")


def normalize_text(text: str) -> str:
    """Normaliza el texto reconocido.

    - NFKC: katakana de ancho medio → ancho completo, letras y dígitos de ancho
      completo → ASCII. Así la caché de traducción reconoce textos equivalentes.
    - Quita los espacios entre caracteres japoneses (Windows OCR los inserta).
    - Colapsa espacios repetidos y recorta los extremos.
    """
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _SPACE_BETWEEN_CJK.sub("", normalized)
    return " ".join(normalized.split())


def is_kana_only(text: str) -> bool:
    """Si el texto contiene solo hiragana/katakana (candidato a furigana)."""
    return bool(_KANA_ONLY.match(text))


def orientation_of(box: Region, text: str) -> TextOrientation:
    """Deduce la dirección de escritura por la forma de la caja."""
    if len(text) >= 2 and box.height >= box.width * VERTICAL_ASPECT:  # noqa: PLR2004
        return TextOrientation.VERTICAL
    return TextOrientation.HORIZONTAL


def _thickness(line: TextLine) -> int:
    """Grosor de la línea: alto si es horizontal, ancho si es vertical."""
    return line.box.width if line.orientation is TextOrientation.VERTICAL else line.box.height


def _overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> int:
    return min(a_end, b_end) - max(a_start, b_start)


def _is_furigana_of(ruby: TextLine, base: TextLine) -> bool:
    if ruby is base or ruby.orientation is not base.orientation:
        return False
    if _thickness(ruby) > _thickness(base) * FURIGANA_MAX_RATIO:
        return False
    r, b = ruby.box, base.box
    if ruby.orientation is TextOrientation.HORIZONTAL:
        # Encima de la base, solapando en horizontal y casi pegado.
        horizontal = _overlap(r.left, r.right, b.left, b.right) > 0
        gap = b.top - r.bottom
        return horizontal and -r.height * 0.5 <= gap <= b.height * 0.5
    # En vertical el furigana va a la derecha de la columna.
    vertical = _overlap(r.top, r.bottom, b.top, b.bottom) > 0
    gap = r.left - b.right
    return vertical and -r.width * 0.5 <= gap <= b.width * 0.5


def filter_furigana(lines: Sequence[TextLine]) -> list[TextLine]:
    """Elimina las líneas de solo kana que anotan otra línea más gruesa."""
    return [
        line
        for line in lines
        if not (is_kana_only(line.text) and any(_is_furigana_of(line, base) for base in lines))
    ]


def _similar_size(a: TextLine, b: TextLine) -> bool:
    small, big = sorted((_thickness(a), _thickness(b)))
    return big <= small * SIZE_SIMILARITY


def _length(line: TextLine) -> int:
    """Longitud en el sentido de lectura: ancho en horizontal, alto en vertical."""
    return line.box.height if line.orientation is TextOrientation.VERTICAL else line.box.width


def _is_label(line: TextLine) -> bool:
    """Texto con forma de etiqueta por sí solo: ``【村長】``, ``村長：``."""
    text = line.text.strip()
    if text.endswith(_LABEL_ENDINGS):
        return True
    return any(text.startswith(o) and text.endswith(c) for o, c in _LABEL_BRACKETS)


def _starts_new_text(first: TextLine, second: TextLine) -> bool:
    """¿``second`` (que se lee después de ``first``) empieza un texto distinto?

    Pensado para novelas visuales, donde el nombre de quien habla va justo encima
    del diálogo con el mismo tamaño de letra:

    - Si ``second`` abre comillas (「, 『, （…), es una frase nueva.
    - Si ``first`` es una etiqueta (``【村長】``, ``村長：``), va aparte.
    - Si ``first`` es corta, sin puntuación de frase y mide menos de la mitad que
      ``second``, es un nombre o un título: en un párrafo que salta de línea, las
      líneas anteriores van llenas.
    """
    text = first.text.strip()
    if second.text.lstrip()[:1] in _OPENING_QUOTES or _is_label(first):
        return True
    return (
        len(text) <= LABEL_MAX_CHARS
        and not _SENTENCE_MARKS.intersection(text)
        and _length(first) < _length(second) * LABEL_MAX_LENGTH_RATIO
    )


def _reading_order(a: TextLine, b: TextLine) -> tuple[TextLine, TextLine]:
    """Las dos líneas apiladas en el orden en que se leen."""
    if a.orientation is TextOrientation.VERTICAL:
        return (a, b) if a.box.left > b.box.left else (b, a)
    return (a, b) if a.box.top < b.box.top else (b, a)


def _belongs_together(a: TextLine, b: TextLine) -> bool:
    if a.orientation is not b.orientation or not _similar_size(a, b):
        return False
    thick = min(_thickness(a), _thickness(b))
    ab, bb = a.box, b.box
    if a.orientation is TextOrientation.HORIZONTAL:
        same_row = _overlap(ab.top, ab.bottom, bb.top, bb.bottom) >= thick * 0.5
        row_gap = max(ab.left, bb.left) - min(ab.right, bb.right)
        if same_row:
            return row_gap <= thick * SAME_ROW_GAP_RATIO
        stacked_gap = max(ab.top, bb.top) - min(ab.bottom, bb.bottom)
        aligned = (
            _overlap(ab.left, ab.right, bb.left, bb.right) > 0
            or abs(ab.left - bb.left) <= thick * 2
        )
        return (
            aligned
            and 0 <= stacked_gap <= thick * LINE_GAP_RATIO
            and not _starts_new_text(*_reading_order(a, b))
        )
    same_column = _overlap(ab.left, ab.right, bb.left, bb.right) >= thick * 0.5
    column_gap = max(ab.top, bb.top) - min(ab.bottom, bb.bottom)
    if same_column:
        return column_gap <= thick * SAME_ROW_GAP_RATIO
    side_gap = max(ab.left, bb.left) - min(ab.right, bb.right)
    aligned = _overlap(ab.top, ab.bottom, bb.top, bb.bottom) > 0
    return (
        aligned
        and 0 <= side_gap <= thick * LINE_GAP_RATIO
        and not _starts_new_text(*_reading_order(a, b))
    )


def _components(lines: Sequence[TextLine]) -> list[list[TextLine]]:
    """Agrupa con union-find: dos líneas cercanas acaban en el mismo bloque."""
    parent = list(range(len(lines)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(lines):
        for j in range(i + 1, len(lines)):
            if _belongs_together(a, lines[j]):
                parent[find(i)] = find(j)

    groups: dict[int, list[TextLine]] = {}
    for i, line in enumerate(lines):
        groups.setdefault(find(i), []).append(line)
    return list(groups.values())


def _join(parts: Iterable[str]) -> str:
    """Une fragmentos: sin separador entre japonés, con espacio entre palabras latinas."""
    result = ""
    for part in parts:
        if result and not (_CJK_CHAR.match(result[-1]) or _CJK_CHAR.match(part[0])):
            result += " "
        result += part
    return result


def _rows(lines: list[TextLine]) -> list[list[TextLine]]:
    """Agrupa en filas (o columnas) por su centro y ordena dentro de cada una."""
    vertical = lines[0].orientation is TextOrientation.VERTICAL
    thick = statistics.median(_thickness(line) for line in lines)

    def center(line: TextLine) -> float:
        box = line.box
        return box.left + box.width / 2 if vertical else box.top + box.height / 2

    # Columnas verticales: de derecha a izquierda. Filas horizontales: de arriba abajo.
    ordered = sorted(lines, key=lambda line: -center(line) if vertical else center(line))
    rows: list[list[TextLine]] = []
    for line in ordered:
        if rows and abs(center(rows[-1][0]) - center(line)) <= thick * 0.5:
            rows[-1].append(line)
        else:
            rows.append([line])
    for row in rows:
        row.sort(key=lambda line: line.box.top if vertical else line.box.left)
    return rows


def _union(boxes: Iterable[Region]) -> Region:
    items = list(boxes)
    return Region.from_ltrb(
        min(box.left for box in items),
        min(box.top for box in items),
        max(box.right for box in items),
        max(box.bottom for box in items),
    )


def _order_blocks(blocks: list[TextBlock]) -> tuple[TextBlock, ...]:
    """Ordena bloques por bandas: los que comparten altura forman una fila.

    Ordenar solo por ``top`` fallaría con menús: un píxel de diferencia entre
    opciones de la misma fila alteraría el orden de izquierda a derecha.
    """
    bands: list[list[TextBlock]] = []
    for block in sorted(blocks, key=lambda b: b.box.top):
        center = block.box.top + block.box.height / 2
        if bands:
            band_top = min(b.box.top for b in bands[-1])
            band_bottom = max(b.box.bottom for b in bands[-1])
            if band_top <= center <= band_bottom:
                bands[-1].append(block)
                continue
        bands.append([block])

    def within_band(block: TextBlock) -> int:
        # En vertical se lee de derecha a izquierda.
        if block.orientation is TextOrientation.VERTICAL:
            return -block.box.right
        return block.box.left

    return tuple(block for band in bands for block in sorted(band, key=within_band))


def build_blocks(
    lines: Sequence[TextLine],
    *,
    min_score: float = 0.0,
    remove_furigana: bool = True,
    vertical: bool = True,
) -> tuple[TextBlock, ...]:
    """Convierte líneas crudas del motor en bloques listos para traducir.

    ``vertical=False`` trata todas las líneas como horizontales: en inglés una
    caja alta y estrecha (una palabra corta con letra grande) no es una columna.
    """
    cleaned: list[TextLine] = []
    for line in lines:
        text = normalize_text(line.text)
        if not text or line.score < min_score:
            continue
        cleaned.append(
            TextLine(
                text=text,
                box=line.box,
                score=line.score,
                orientation=(
                    orientation_of(line.box, text) if vertical else TextOrientation.HORIZONTAL
                ),
            )
        )
    if remove_furigana:
        cleaned = filter_furigana(cleaned)

    blocks: list[TextBlock] = []
    for group in _components(cleaned):
        rows = _rows(group)
        ordered = tuple(line for row in rows for line in row)
        text = _join(_join(line.text for line in row) for row in rows)
        blocks.append(
            TextBlock(
                text=text,
                box=_union(line.box for line in group),
                lines=ordered,
                orientation=group[0].orientation,
            )
        )
    return _order_blocks(blocks)
