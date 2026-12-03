"""Pruebas del motor NLLB con un modelo simulado (sin descargar 600 MB)."""

from __future__ import annotations

import asyncio
import hashlib
import shutil
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from overlay_translator.translators.base import TranslationError, TranslatorUnavailableError
from overlay_translator.translators.download import MARKER, ModelSpec, RemoteFile
from overlay_translator.translators.nllb import NLLB_600M, NllbTranslator

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from overlay_translator.translators.nllb import Seq2SeqModel, Tokenizer

CONTENT = b"modelo"
SPEC = ModelSpec(
    name="fake-nllb",
    repo="org/fake",
    revision="rev1",
    files=(RemoteFile("model.bin", len(CONTENT), sha256=hashlib.sha256(CONTENT).hexdigest()),),
)


class CharTokenizer:
    def encode(self, text: str, out_type: type[str]) -> list[str]:
        assert out_type is str
        return list(text)

    def decode(self, pieces: list[str]) -> str:
        return "".join(pieces)


@dataclass
class Result:
    hypotheses: list[list[str]]


class ReverseModel:
    """Devuelve el idioma destino y los caracteres invertidos."""

    def __init__(self, *, fail: bool = False) -> None:
        self.batches: list[tuple[list[list[str]], list[list[str]], int, int]] = []
        self.fail = fail

    def translate_batch(
        self,
        source: list[list[str]],
        *,
        target_prefix: list[list[str]],
        beam_size: int,
        max_decoding_length: int,
    ) -> Sequence[Result]:
        if self.fail:
            msg = "sin memoria"
            raise RuntimeError(msg)
        self.batches.append((source, target_prefix, beam_size, max_decoding_length))
        return [
            Result([[prefix[0], *reversed(tokens[1:-1])]])
            for tokens, prefix in zip(source, target_prefix, strict=True)
        ]


def install(models_dir: Path) -> None:
    folder = models_dir / SPEC.name
    folder.mkdir(parents=True)
    (folder / "model.bin").write_bytes(CONTENT)
    (folder / MARKER).write_text(SPEC.revision, encoding="utf-8")


def test_pinned_spec_matches_published_model() -> None:
    assert NLLB_600M.revision == "302d78f00e6fdb50a1064059df7c392b735e9d05"
    assert {f.path for f in NLLB_600M.files} == {
        "config.json",
        "shared_vocabulary.txt",
        "sentencepiece.bpe.model",
        "model.bin",
    }
    assert NLLB_600M.total_bytes > 600_000_000


def test_translates_with_language_tokens(tmp_path: Path) -> None:
    install(tmp_path)
    model = ReverseModel()
    loads: list[tuple[Path, int]] = []

    def loader(path: Path, threads: int) -> tuple[Seq2SeqModel, Tokenizer]:
        loads.append((path, threads))
        return model, CharTokenizer()

    translator = NllbTranslator(
        tmp_path, source="ja", target="es", threads=3, loader=loader, spec=SPEC
    )

    async def go() -> list[str]:
        async with translator:
            await translator.prepare()
            return await translator.translate(["abc", "de"], context=["ignorado"])

    assert asyncio.run(go()) == ["cba", "ed"]
    assert loads == [(tmp_path / SPEC.name, 3)]
    source, prefix, beam, length = model.batches[0]
    assert source[0] == ["jpn_Jpan", "a", "b", "c", "</s>"]
    assert prefix == [["spa_Latn"], ["spa_Latn"]]
    assert beam == 2
    assert length == 256
    assert translator.cache_key.startswith("nllb:rev1:ja>es")


def test_loads_lazily_on_first_translation(tmp_path: Path) -> None:
    install(tmp_path)
    calls: list[int] = []

    def loader(_path: Path, threads: int) -> tuple[Seq2SeqModel, Tokenizer]:
        calls.append(threads)
        return ReverseModel(), CharTokenizer()

    translator = NllbTranslator(tmp_path, source="ja", target="en", loader=loader, spec=SPEC)

    async def go() -> None:
        async with translator:
            await translator.translate(["a"])
            await translator.translate(["b"])

    asyncio.run(go())
    assert calls == [2]


def test_download_failure_is_unavailable(tmp_path: Path) -> None:
    def fail_disk(_path: Path) -> object:
        return type("U", (), {"free": 0})()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shutil, "disk_usage", fail_disk)
        translator = NllbTranslator(tmp_path, source="ja", target="es", spec=SPEC)
        with pytest.raises(TranslatorUnavailableError, match="NLLB: no hay espacio"):
            asyncio.run(translator.prepare())


def test_load_failure_is_unavailable(tmp_path: Path) -> None:
    install(tmp_path)

    def loader(_path: Path, _threads: int) -> tuple[Seq2SeqModel, Tokenizer]:
        msg = "falta ctranslate2"
        raise ImportError(msg)

    translator = NllbTranslator(tmp_path, source="ja", target="es", loader=loader, spec=SPEC)

    with pytest.raises(TranslatorUnavailableError, match="no se pudo cargar"):
        asyncio.run(translator.prepare())


def test_runtime_failure_is_transient(tmp_path: Path) -> None:
    install(tmp_path)
    translator = NllbTranslator(
        tmp_path,
        source="ja",
        target="es",
        loader=lambda _p, _t: (ReverseModel(fail=True), CharTokenizer()),
        spec=SPEC,
    )

    with pytest.raises(TranslationError, match="fallo al traducir") as info:
        asyncio.run(translator.translate(["a"]))
    assert not isinstance(info.value, TranslatorUnavailableError)
