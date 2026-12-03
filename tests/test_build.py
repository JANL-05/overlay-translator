"""Pruebas del script de empaquetado (las partes que no requieren Windows)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import struct
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import overlay_translator
from overlay_translator.config.paths import PORTABLE_MARKER
from overlay_translator.utils.instance import MUTEX_NAME

if TYPE_CHECKING:
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build.py"


@pytest.fixture(scope="module")
def build() -> ModuleType:
    spec = importlib.util.spec_from_file_location("overlay_build", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_version_and_tag(build: ModuleType) -> None:
    version = build.read_version()
    assert version == overlay_translator.__version__
    build.check_tag(version, f"v{version}")
    with pytest.raises(build.BuildError, match="no coincide"):
        build.check_tag(version, "v99.0.0")


def test_artifact_names(build: ModuleType) -> None:
    artifacts = build.Artifacts("1.2.3")
    assert artifacts.portable_zip == "OverlayTranslator-1.2.3-win64-portable.zip"
    assert artifacts.installer == "OverlayTranslator-1.2.3-win64-setup.exe"


def test_make_ico_layout(build: ModuleType) -> None:
    images = [(256, b"PNG-grande"), (16, b"png16")]
    data = build.make_ico(images)
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, 2)
    first = struct.unpack_from("<BBBBHHII", data, 6)
    second = struct.unpack_from("<BBBBHHII", data, 22)
    assert first[:2] == (16, 16)
    assert second[:2] == (0, 0)  # 256 px se escribe como 0
    assert data[first[7] : first[7] + first[6]] == b"png16"
    assert data[second[7] : second[7] + second[6]] == b"PNG-grande"


@pytest.mark.parametrize("images", [[], [(0, b"x")], [(512, b"x")]])
def test_make_ico_rejects_invalid(build: ModuleType, images: list[tuple[int, bytes]]) -> None:
    with pytest.raises(build.BuildError):
        build.make_ico(images)


def test_icon_renders_every_size(build: ModuleType, qapp: object) -> None:
    del qapp
    sizes = [size for size, png in build.render_icon_pngs() if png.startswith(b"\x89PNG")]
    assert sizes[0] == 16
    assert sizes[-1] == 256


def test_portable_zip_contains_marker(build: ModuleType, tmp_path: Path) -> None:
    app_dir = tmp_path / "OverlayTranslator"
    (app_dir / "_internal").mkdir(parents=True)
    (app_dir / "OverlayTranslator.exe").write_bytes(b"MZ")
    (app_dir / "_internal" / "lib.dll").write_bytes(b"dll")
    target = build.make_portable_zip(app_dir, tmp_path / "out.zip")
    with zipfile.ZipFile(target) as archive:
        names = set(archive.namelist())
        note = archive.read(f"OverlayTranslator/{PORTABLE_MARKER}").decode("utf-8")
    assert names == {
        "OverlayTranslator/OverlayTranslator.exe",
        "OverlayTranslator/_internal/lib.dll",
        f"OverlayTranslator/{PORTABLE_MARKER}",
    }
    assert "modo portable" in note


def test_checksums(build: ModuleType, tmp_path: Path) -> None:
    files = [tmp_path / "b.zip", tmp_path / "a.exe"]
    for path in files:
        path.write_bytes(path.name.encode())
    target = build.write_checksums(files, tmp_path / "SHA256SUMS.txt")
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines == [
        f"{hashlib.sha256(b'a.exe').hexdigest()}  a.exe",
        f"{hashlib.sha256(b'b.zip').hexdigest()}  b.zip",
    ]


def test_find_iscc_prefers_env(
    build: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    iscc = tmp_path / "ISCC.exe"
    iscc.write_bytes(b"")
    monkeypatch.setenv("ISCC", str(iscc))
    assert build.find_iscc() == iscc


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows sí se construye")
def test_build_refuses_other_platforms(
    build: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert build.main(["--skip-installer"]) == 1
    assert "solo se puede construir en Windows" in capsys.readouterr().err


def test_installer_and_app_share_names() -> None:
    """El mutex, el ejecutable y la versión deben coincidir entre Python e Inno Setup."""
    iss = (ROOT / "packaging" / "installer.iss").read_bytes()
    assert iss.startswith(b"\xef\xbb\xbf"), "Inno Setup necesita UTF-8 con BOM"
    text = iss.decode("utf-8-sig")
    assert f'#define AppMutexName "{MUTEX_NAME}"' in text
    assert '#define AppExe "OverlayTranslator.exe"' in text
    spec = (ROOT / "packaging" / "overlay-translator.spec").read_text(encoding="utf-8")
    assert 'APP_NAME = "OverlayTranslator"' in spec


def test_use_utf8_output_allows_japanese(
    build: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", stream)
    build.use_utf8_output()
    sys.stdout.write("[OK ] OCR: rapidocr-small: «日本語のテスト»\n")
    sys.stdout.flush()
    assert "日本語のテスト".encode() in raw.getvalue()
