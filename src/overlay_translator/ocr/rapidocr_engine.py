"""Motor OCR basado en RapidOCR (modelos PP-OCRv6 sobre onnxruntime).

Por qué así:

- **PP-OCRv6 small** viene incluido en el paquete de RapidOCR (~31 MB) y reconoce
  japonés, incluido el texto vertical: funciona sin conexión desde el primer uso.
  Es un único modelo multilingüe: el inglés usa el mismo archivo y solo cambia
  ``Rec.lang_type``, así que cambiar el idioma del juego no descarga nada.
- **``Det.limit_type = "max"``**: el valor por defecto de RapidOCR (``"min"`` 736)
  amplía la imagen hasta que su lado *menor* mide 736 px; una franja de diálogo de
  1920x300 pasaría a ~4700x736 y cada lectura tardaría segundos. Limitando el lado
  *mayor* a 960 px se mide 10-20 veces más rápido sin perder precisión, porque el
  texto de juego ya es grande respecto a la región.
- **Sin clasificador de orientación** (``use_cls``): el texto de un juego nunca
  está girado 180°; ahorra un modelo por lectura.
- **Hilos limitados** (2 por defecto) para no competir con el juego por la CPU.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Final, Protocol, cast

from overlay_translator.config.settings import OcrDevice, OcrModelSize
from overlay_translator.core.models import Region
from overlay_translator.ocr.base import (
    OcrEngine,
    OcrEngineUnavailableError,
    OcrError,
    TextLine,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from overlay_translator.ocr.base import OcrImage

logger = logging.getLogger(__name__)

DETECTION_MAX_SIDE: Final = 960
_REC_LANGUAGES: Final = {"ja": "japan", "en": "en"}
"""Código ISO del juego → ``LangRec`` de RapidOCR."""


class _RapidOutput(Protocol):
    boxes: Any
    txts: Sequence[str] | None
    scores: Sequence[float] | None


class _RapidCallable(Protocol):
    def __call__(self, img_content: OcrImage) -> _RapidOutput: ...


def quad_to_region(quad: Sequence[Sequence[float]]) -> Region:
    """Caja alineada a los ejes que contiene un cuadrilátero (4 puntos x, y)."""
    xs = [point[0] for point in quad]
    ys = [point[1] for point in quad]
    left, top = int(min(xs)), int(min(ys))
    right, bottom = max(round(max(xs)), left + 1), max(round(max(ys)), top + 1)
    return Region.from_ltrb(max(left, 0), max(top, 0), max(right, 1), max(bottom, 1))


def build_params(
    *,
    model: OcrModelSize,
    device: OcrDevice,
    threads: int,
    min_score: float,
    models_dir: Path,
    language: str = "ja",
) -> dict[str, object]:
    """Parámetros de RapidOCR (claves con puntos, enums de ``rapidocr``)."""
    from rapidocr import LangRec, ModelType, OCRVersion  # noqa: PLC0415 - carga diferida

    model_type = ModelType.MEDIUM if model is OcrModelSize.MEDIUM else ModelType.SMALL
    params: dict[str, object] = {
        "Global.log_level": "warning",
        "Global.use_cls": False,
        "Global.text_score": min_score,
        "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "EngineConfig.onnxruntime.use_dml": device is OcrDevice.DIRECTML,
        "Det.ocr_version": OCRVersion.PPOCRV6,
        "Det.model_type": model_type,
        "Det.limit_type": "max",
        "Det.limit_side_len": DETECTION_MAX_SIDE,
        "Rec.ocr_version": OCRVersion.PPOCRV6,
        "Rec.model_type": model_type,
        "Rec.lang_type": LangRec(_REC_LANGUAGES.get(language, "japan")),
    }
    if model is OcrModelSize.MEDIUM:
        # El modelo medium no viene en el paquete: se descarga (con verificación
        # SHA-256) a la carpeta de datos del usuario, nunca al entorno de Python.
        params["Global.model_root_dir"] = str(models_dir)
    return params


def _create_rapidocr(params: dict[str, object]) -> _RapidCallable:
    from rapidocr import RapidOCR  # noqa: PLC0415 - importar onnxruntime tarda ~0,5 s

    return cast("_RapidCallable", RapidOCR(params=params))


class RapidOcrEngine(OcrEngine):
    """OCR con PP-OCRv6 (japonés o inglés) en CPU (o GPU vía DirectML)."""

    def __init__(
        self,
        *,
        model: OcrModelSize = OcrModelSize.SMALL,
        device: OcrDevice = OcrDevice.CPU,
        threads: int = 2,
        min_score: float = 0.5,
        models_dir: Path,
        language: str = "ja",
    ) -> None:
        super().__init__(name=f"rapidocr-{model.value}")
        if device is OcrDevice.DIRECTML:
            logger.info(
                "DirectML solicitado: requiere el paquete onnxruntime-directml; si no está, "
                "RapidOCR avisa y usa la CPU"
            )
        params = build_params(
            model=model,
            device=device,
            threads=threads,
            min_score=min_score,
            models_dir=models_dir,
            language=language,
        )
        try:
            self._engine = _create_rapidocr(params)
        except Exception as exc:
            msg = f"No se pudo iniciar RapidOCR ({model.value}): {exc}"
            if model is OcrModelSize.MEDIUM:
                msg += ". ¿Hay conexión para descargar el modelo la primera vez?"
            raise OcrEngineUnavailableError(msg) from exc
        logger.info(
            "RapidOCR listo: PP-OCRv6 %s (%s), %s, %d hilos",
            model.value,
            language,
            device.value,
            threads,
        )

    def _recognize(self, image: OcrImage) -> list[TextLine]:
        try:
            output = self._engine(image)
        except Exception as exc:
            msg = f"RapidOCR falló: {exc}"
            raise OcrError(msg) from exc
        if output.boxes is None or output.txts is None:
            return []
        scores = output.scores or [1.0] * len(output.txts)
        return [
            TextLine(text=str(text), box=quad_to_region(box), score=float(score))
            for box, text, score in zip(output.boxes, output.txts, scores, strict=True)
        ]
