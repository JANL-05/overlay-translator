"""Pruebas de la descarga verificada de modelos."""

from __future__ import annotations

import hashlib
import shutil
from typing import TYPE_CHECKING

import httpx
import pytest

from overlay_translator.translators.download import (
    MARKER,
    ModelDownloadError,
    ModelSpec,
    RemoteFile,
    ensure_model,
    is_installed,
)

if TYPE_CHECKING:
    from pathlib import Path

SMALL = b'{"model": "tiny"}'
LARGE = bytes(range(256)) * 40
REVISION = "0123456789abcdef"


def git_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def make_spec(*, large: bytes = LARGE) -> ModelSpec:
    return ModelSpec(
        name="tiny",
        repo="org/tiny",
        revision=REVISION,
        files=(
            RemoteFile("config.json", len(SMALL), git_sha1=git_sha1(SMALL)),
            RemoteFile("model.bin", len(large), sha256=hashlib.sha256(large).hexdigest()),
        ),
    )


class Server:
    def __init__(self, files: dict[str, bytes], *, status: int = 200) -> None:
        self.files = files
        self.status = status
        self.paths: list[str] = []

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        name = request.url.path.rsplit("/", 1)[-1]
        if self.status != 200:
            return httpx.Response(self.status)
        return httpx.Response(200, content=self.files[name])


def test_spec_url_uses_pinned_revision() -> None:
    spec = make_spec()
    assert (
        spec.url(spec.files[1]) == f"https://huggingface.co/org/tiny/resolve/{REVISION}/model.bin"
    )
    assert spec.total_bytes == len(SMALL) + len(LARGE)


def test_remote_file_needs_exactly_one_hash() -> None:
    with pytest.raises(ValueError, match="exactamente una"):
        RemoteFile("a", 1)
    with pytest.raises(ValueError, match="exactamente una"):
        RemoteFile("a", 1, sha256="x", git_sha1="y")


def test_downloads_and_verifies(tmp_path: Path) -> None:
    server = Server({"config.json": SMALL, "model.bin": LARGE})
    progress: list[tuple[int, int]] = []
    spec = make_spec()

    with server.client() as client:
        path = ensure_model(
            spec, tmp_path, progress=lambda d, t: progress.append((d, t)), client=client
        )

    assert (path / "config.json").read_bytes() == SMALL
    assert (path / "model.bin").read_bytes() == LARGE
    assert (path / MARKER).read_text(encoding="utf-8") == REVISION
    assert is_installed(spec, tmp_path)
    assert progress[-1] == (spec.total_bytes, spec.total_bytes)
    assert not list(path.glob("*.part"))


def test_installed_model_is_not_downloaded_again(tmp_path: Path) -> None:
    server = Server({"config.json": SMALL, "model.bin": LARGE})
    with server.client() as client:
        ensure_model(make_spec(), tmp_path, client=client)
        ensure_model(make_spec(), tmp_path, client=client)

    assert len(server.paths) == 2


def test_resumes_only_missing_files(tmp_path: Path) -> None:
    target = tmp_path / "tiny"
    target.mkdir()
    (target / "config.json").write_bytes(SMALL)
    server = Server({"config.json": SMALL, "model.bin": LARGE})

    with server.client() as client:
        ensure_model(make_spec(), tmp_path, client=client)

    assert [p.rsplit("/", 1)[-1] for p in server.paths] == ["model.bin"]


def test_rejects_tampered_file(tmp_path: Path) -> None:
    tampered = bytearray(LARGE)
    tampered[10] ^= 0xFF
    server = Server({"config.json": SMALL, "model.bin": bytes(tampered)})

    with server.client() as client, pytest.raises(ModelDownloadError, match="huella"):
        ensure_model(make_spec(), tmp_path, client=client)

    assert not (tmp_path / "tiny" / "model.bin").exists()
    assert not (tmp_path / "tiny" / "model.bin.part").exists()
    assert not is_installed(make_spec(), tmp_path)


def test_rejects_truncated_file(tmp_path: Path) -> None:
    server = Server({"config.json": SMALL, "model.bin": LARGE[:-5]})

    with server.client() as client, pytest.raises(ModelDownloadError, match="huella"):
        ensure_model(make_spec(), tmp_path, client=client)


def test_http_error(tmp_path: Path) -> None:
    server = Server({}, status=404)

    with server.client() as client, pytest.raises(ModelDownloadError, match="404"):
        ensure_model(make_spec(), tmp_path, client=client)


def test_network_error(tmp_path: Path) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red", request=request)

    with (
        httpx.Client(transport=httpx.MockTransport(fail)) as client,
        pytest.raises(ModelDownloadError, match="fallo de red"),
    ):
        ensure_model(make_spec(), tmp_path, client=client)


def test_not_enough_disk_space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: type("U", (), {"free": 10})())

    with pytest.raises(ModelDownloadError, match="no hay espacio"):
        ensure_model(make_spec(), tmp_path, client=Server({}).client())


def test_marker_from_other_revision_is_ignored(tmp_path: Path) -> None:
    server = Server({"config.json": SMALL, "model.bin": LARGE})
    with server.client() as client:
        ensure_model(make_spec(), tmp_path, client=client)
    (tmp_path / "tiny" / MARKER).write_text("otra", encoding="utf-8")

    assert not is_installed(make_spec(), tmp_path)
