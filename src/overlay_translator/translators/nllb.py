"""Motor local NLLB-200 (600M destilado) con CTranslate2.

Por qué CTranslate2 + SentencePiece y no ``transformers``/PyTorch:

- El modelo cuantizado a int8 ocupa ~620 MB en disco y ~700 MB de RAM, frente a
  los ~2,5 GB de PyTorch en float32, y traduce 3-4 veces más rápido en CPU.
- Las dos bibliotecas pesan unos 40 MB en el ejecutable; PyTorch, cientos.
- No usa la GPU: el juego la necesita más que nosotros.

Cuellos de botella:

- La primera carga tarda unos segundos y la primera vez descarga 630 MB. Ocurre
  en :meth:`NllbTranslator.prepare`, dentro del hilo de traducción, nunca en el
  de la interfaz.
- ``intra_threads`` limita los núcleos que usa: por defecto 2 para no robar CPU
  al juego. Una frase típica tarda 150-400 ms con 2 hilos.

El modelo (licencia CC-BY-NC 4.0, uso no comercial) no se redistribuye: se
descarga de Hugging Face en una revisión fijada y se verifica su huella.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Final, Protocol, cast

from overlay_translator.config.languages import language
from overlay_translator.translators.base import (
    TranslationError,
    Translator,
    TranslatorUnavailableError,
)
from overlay_translator.translators.download import (
    ModelDownloadError,
    ModelSpec,
    RemoteFile,
    ensure_model,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    import httpx

    from overlay_translator.translators.download import DownloadProgress

logger = logging.getLogger(__name__)

NLLB_600M: Final = ModelSpec(
    name="nllb-200-distilled-600M-ct2-int8",
    repo="JustFrederik/nllb-200-distilled-600M-ct2-int8",
    revision="302d78f00e6fdb50a1064059df7c392b735e9d05",
    files=(
        RemoteFile("config.json", 159, git_sha1="338d32248dd94e6268192c8354c41c0eca5eeb62"),
        RemoteFile(
            "shared_vocabulary.txt",
            2_568_098,
            git_sha1="1f831354dfc504f6b866ad05aa8efd94919badf9",
        ),
        RemoteFile(
            "sentencepiece.bpe.model",
            4_852_054,
            sha256="14bb8dfb35c0ffdea7bc01e56cea38b9e3d5efcdcb9c251d6b40538e1aab555a",
        ),
        RemoteFile(
            "model.bin",
            622_595_991,
            sha256="ed1beaf75134de7505315a5223162f56acff397eff6b50638a500d3936fe707b",
        ),
    ),
)
TOKENIZER_FILE: Final = "sentencepiece.bpe.model"
END_TOKEN: Final = "</s>"
MAX_DECODING_LENGTH: Final = 256


class Tokenizer(Protocol):
    """Parte de ``sentencepiece.SentencePieceProcessor`` que se usa."""

    def encode(self, text: str, out_type: type[str]) -> list[str]: ...
    def decode(self, pieces: list[str]) -> str: ...


class Hypotheses(Protocol):
    """Resultado de CTranslate2 para un texto."""

    @property
    def hypotheses(self) -> list[list[str]]: ...


class Seq2SeqModel(Protocol):
    """Parte de ``ctranslate2.Translator`` que se usa."""

    def translate_batch(
        self,
        source: list[list[str]],
        *,
        target_prefix: list[list[str]],
        beam_size: int,
        max_decoding_length: int,
    ) -> Sequence[Hypotheses]: ...


type ModelLoader = Callable[[Path, int], tuple[Seq2SeqModel, Tokenizer]]
"""Carga ``(modelo, tokenizador)`` desde una carpeta con N hilos."""


def load_ctranslate2(path: Path, threads: int) -> tuple[Seq2SeqModel, Tokenizer]:
    """Cargador real. Las importaciones son perezosas: solo pagan quien usa NLLB."""
    import ctranslate2  # noqa: PLC0415
    import sentencepiece  # noqa: PLC0415

    model: Seq2SeqModel = ctranslate2.Translator(
        str(path),
        device="cpu",
        compute_type="int8",
        intra_threads=threads,
        inter_threads=1,
    )
    processor = sentencepiece.SentencePieceProcessor(model_file=str(path / TOKENIZER_FILE))
    return model, cast("Tokenizer", processor)


class NllbTranslator(Translator):
    """Traducción local sin conexión (tras la primera descarga)."""

    def __init__(
        self,
        models_dir: Path,
        *,
        source: str,
        target: str,
        threads: int = 2,
        beam_size: int = 2,
        progress: DownloadProgress | None = None,
        client: httpx.Client | None = None,
        loader: ModelLoader = load_ctranslate2,
        spec: ModelSpec = NLLB_600M,
    ) -> None:
        super().__init__("NLLB local", f"nllb:{spec.revision[:12]}:{source}>{target}")
        self._models_dir = models_dir
        self._source = language(source).nllb
        self._target = language(target).nllb
        self._threads = threads
        self._beam_size = beam_size
        self._progress = progress
        self._client = client
        self._loader = loader
        self._spec = spec
        self._model: tuple[Seq2SeqModel, Tokenizer] | None = None
        self._lock = asyncio.Lock()

    async def prepare(self) -> None:
        async with self._lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._load)

    def _load(self) -> tuple[Seq2SeqModel, Tokenizer]:
        try:
            path = ensure_model(
                self._spec, self._models_dir, progress=self._progress, client=self._client
            )
        except ModelDownloadError as error:
            msg = f"NLLB: {error}"
            raise TranslatorUnavailableError(msg) from error
        try:
            loaded = self._loader(path, self._threads)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            msg = f"NLLB: no se pudo cargar el modelo ({error})"
            raise TranslatorUnavailableError(msg) from error
        logger.info("NLLB cargado desde %s con %d hilos", path, self._threads)
        return loaded

    async def _translate(self, texts: list[str], context: list[str]) -> list[str]:
        del context  # NLLB traduce frase a frase; no admite contexto.
        await self.prepare()
        if self._model is None:
            msg = "NLLB: el modelo no está cargado"
            raise TranslationError(msg)
        model, tokenizer = self._model
        return await asyncio.to_thread(self._run, model, tokenizer, texts)

    def _run(self, model: Seq2SeqModel, tokenizer: Tokenizer, texts: list[str]) -> list[str]:
        source = [
            [self._source, *tokenizer.encode(text, out_type=str), END_TOKEN] for text in texts
        ]
        try:
            results = model.translate_batch(
                source,
                target_prefix=[[self._target]] * len(texts),
                beam_size=self._beam_size,
                max_decoding_length=MAX_DECODING_LENGTH,
            )
        except (RuntimeError, ValueError) as error:
            msg = f"NLLB: fallo al traducir ({error})"
            raise TranslationError(msg) from error
        translations: list[str] = []
        for result in results:
            tokens = result.hypotheses[0] if result.hypotheses else []
            if tokens and tokens[0] == self._target:
                tokens = tokens[1:]
            translations.append(tokenizer.decode(tokens).strip())
        return translations

    async def _aclose(self) -> None:
        self._model = None
