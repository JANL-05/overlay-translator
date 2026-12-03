"""Construye el ejecutable, el ZIP portable y el instalador de Windows.

    uv run --group build python scripts/build.py

Pasos:

1. Dibuja el icono ``.ico`` (16-256 px) con el mismo código que la bandeja: así no
   se versiona ningún binario.
2. Ejecuta PyInstaller con ``packaging/overlay-translator.spec`` (modo carpeta).
3. Ejecuta la prueba de humo **dentro del .exe** (``--smoke-test``): falla si
   PyInstaller dejó fuera un modelo, un *plugin* de Qt o un *backend* de keyring.
4. Comprime la carpeta en un ZIP portable con ``portable.txt``.
5. Compila el instalador con Inno Setup (``ISCC.exe``) y, con ``--test-installer``,
   lo instala en silencio, repite la prueba de humo y lo desinstala.
6. Escribe ``SHA256SUMS.txt`` para que el usuario pueda verificar las descargas.

Todo queda en ``dist/``; los temporales, en ``build/``.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

ROOT: Final = Path(__file__).resolve().parents[1]
SPEC: Final = ROOT / "packaging" / "overlay-translator.spec"
INSTALLER_SCRIPT: Final = ROOT / "packaging" / "installer.iss"
BUILD_DIR: Final = ROOT / "build"
DIST_DIR: Final = ROOT / "dist"
ICON_FILE: Final = BUILD_DIR / "icon" / "overlay-translator.ico"
APP_NAME: Final = "OverlayTranslator"
EXE_NAME: Final = f"{APP_NAME}.exe"
CHECKSUMS: Final = "SHA256SUMS.txt"
PORTABLE_NOTE: Final = (
    "Este archivo activa el modo portable de Overlay Translator.\n\n"
    "La configuración, el historial, la caché y los modelos se guardan en la\n"
    "carpeta «data» junto a OverlayTranslator.exe, no en el perfil de Windows.\n"
    "Las claves de API siguen en el Administrador de credenciales de Windows.\n\n"
    "Borra este archivo para usar las carpetas normales del usuario.\n"
)
INNO_CANDIDATES: Final = (
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
    / "Inno Setup 6"
    / "ISCC.exe",
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
)
SMOKE_TIMEOUT_S: Final = 180
VERSION_PATTERN: Final = re.compile(r'^__version__ = "(\d+\.\d+\.\d+)"$', re.MULTILINE)
INSTALL_TIMEOUT_S: Final = 300


class BuildError(RuntimeError):
    """Un paso del build falló; el mensaje explica cuál y por qué."""


@dataclass(frozen=True, slots=True)
class Artifacts:
    """Nombres de los archivos que se publican para una versión."""

    version: str

    @property
    def portable_zip(self) -> str:
        """ZIP portable."""
        return f"{APP_NAME}-{self.version}-win64-portable.zip"

    @property
    def installer_base(self) -> str:
        """Nombre del instalador sin extensión (lo añade Inno Setup)."""
        return f"{APP_NAME}-{self.version}-win64-setup"

    @property
    def installer(self) -> str:
        """Instalador."""
        return f"{self.installer_base}.exe"


def read_version() -> str:
    """Versión de ``src/overlay_translator/__init__.py`` sin importar el paquete."""
    init = ROOT / "src" / "overlay_translator" / "__init__.py"
    match = VERSION_PATTERN.search(init.read_text(encoding="utf-8"))
    if match is None:
        msg = f"no se encontró __version__ en {init}"
        raise BuildError(msg)
    return match.group(1)


def check_tag(version: str, tag: str) -> None:
    """Comprueba que la etiqueta de la release (``v1.2.3``) coincide con el código."""
    if tag.removeprefix("v") != version:
        msg = f"la etiqueta {tag} no coincide con la versión del código ({version})"
        raise BuildError(msg)


def make_ico(images: Iterable[tuple[int, bytes]]) -> bytes:
    """Empaqueta imágenes PNG cuadradas en un archivo ``.ico``.

    Desde Windows Vista cada entrada puede ser un PNG completo, así que basta con la
    cabecera ``ICONDIR`` y una ``ICONDIRENTRY`` por tamaño. 256 px se escribe como 0.
    """
    entries = sorted(images)
    if not entries:
        msg = "un icono necesita al menos una imagen"
        raise BuildError(msg)
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = len(header) + 16 * len(entries)
    directory = b""
    payload = b""
    for size, png in entries:
        if not 1 <= size <= 256:  # noqa: PLR2004 - límite del formato ICO
            msg = f"tamaño de icono no válido: {size}"
            raise BuildError(msg)
        side = size % 256
        directory += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        payload += png
        offset += len(png)
    return header + directory + payload


def render_icon_pngs() -> list[tuple[int, bytes]]:
    """Dibuja el icono de la aplicación en cada tamaño, como PNG."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QBuffer, QIODevice  # noqa: PLC0415
    from PySide6.QtGui import QGuiApplication  # noqa: PLC0415

    sys.path.insert(0, str(ROOT / "src"))
    from overlay_translator.ui.tray import ICON_SIZES, render_app_icon  # noqa: PLC0415
    from overlay_translator.utils.qt_offscreen import use_system_fonts  # noqa: PLC0415

    use_system_fonts()

    app = QGuiApplication.instance() or QGuiApplication([])
    del app
    images: list[tuple[int, bytes]] = []
    for size in ICON_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not render_app_icon(size).save(buffer, "PNG"):
            msg = f"no se pudo dibujar el icono de {size} px"
            raise BuildError(msg)
        images.append((size, bytes(buffer.data().data())))
    return images


def write_icon(target: Path) -> Path:
    """Genera el ``.ico`` de la aplicación."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(make_ico(render_icon_pngs()))
    return target


def run(command: Sequence[str | Path], *, timeout: float | None = None) -> None:
    """Ejecuta un comando mostrando su salida; error claro si falla."""
    printable = " ".join(str(part) for part in command)
    print(f"$ {printable}", flush=True)
    try:
        subprocess.run([str(part) for part in command], check=True, timeout=timeout)
    except subprocess.CalledProcessError as error:
        msg = f"falló ({error.returncode}): {printable}"
        raise BuildError(msg) from error
    except subprocess.TimeoutExpired as error:
        msg = f"no terminó en {timeout} s: {printable}"
        raise BuildError(msg) from error


def run_pyinstaller() -> Path:
    """Ejecuta PyInstaller y devuelve la carpeta de la aplicación."""
    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            SPEC,
            "--noconfirm",
            "--clean",
            "--distpath",
            DIST_DIR,
            "--workpath",
            BUILD_DIR / "pyinstaller",
        ]
    )
    app_dir = DIST_DIR / APP_NAME
    if not (app_dir / EXE_NAME).is_file():
        msg = f"PyInstaller no generó {app_dir / EXE_NAME}"
        raise BuildError(msg)
    return app_dir


def smoke_test(exe: Path, report: Path) -> None:
    """Ejecuta ``--smoke-test`` en el ``.exe`` y muestra cada comprobación."""
    report.unlink(missing_ok=True)
    print(f"$ {exe} --smoke-test {report}", flush=True)
    try:
        result = subprocess.run(
            [str(exe), "--smoke-test", str(report)], timeout=SMOKE_TIMEOUT_S, check=False
        )
    except subprocess.TimeoutExpired as error:
        msg = f"la prueba de humo no terminó en {SMOKE_TIMEOUT_S} s"
        raise BuildError(msg) from error
    if not report.is_file():
        msg = f"{exe.name} terminó con código {result.returncode} sin escribir el informe"
        raise BuildError(msg)
    data = json.loads(report.read_text(encoding="utf-8"))
    for check in data["checks"]:
        mark = "OK " if check["ok"] else "ERR"
        print(f"  [{mark}] {check['name']}: {check['detail']} ({check['elapsed_ms']} ms)")
    if result.returncode != 0 or not data["ok"]:
        msg = f"la prueba de humo de {exe} falló (informe: {report})"
        raise BuildError(msg)


def make_portable_zip(app_dir: Path, target: Path) -> Path:
    """Comprime ``app_dir`` con el marcador ``portable.txt`` dentro."""
    target.unlink(missing_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(app_dir.rglob("*")):
            if path.is_file():
                archive.write(path, Path(app_dir.name) / path.relative_to(app_dir))
        archive.writestr(f"{app_dir.name}/portable.txt", PORTABLE_NOTE)
    return target


def find_iscc() -> Path | None:
    """Ruta de ``ISCC.exe``: variable ``ISCC``, ``PATH`` o la instalación por defecto."""
    candidates: list[Path] = []
    if env := os.environ.get("ISCC"):
        candidates.append(Path(env))
    if on_path := shutil.which("iscc"):
        candidates.append(Path(on_path))
    candidates.extend(INNO_CANDIDATES)
    return next((path for path in candidates if path.is_file()), None)


def build_installer(iscc: Path, app_dir: Path, artifacts: Artifacts) -> Path:
    """Compila el instalador con Inno Setup."""
    run(
        [
            iscc,
            "/Qp",
            f"/DAppVersion={artifacts.version}",
            f"/DSourceDir={app_dir}",
            f"/DOutputDir={DIST_DIR}",
            f"/DIconFile={ICON_FILE}",
            f"/DOutputBaseFilename={artifacts.installer_base}",
            INSTALLER_SCRIPT,
        ]
    )
    setup = DIST_DIR / artifacts.installer
    if not setup.is_file():
        msg = f"Inno Setup no generó {setup}"
        raise BuildError(msg)
    return setup


def test_installer(setup: Path) -> None:
    """Instala en silencio en una carpeta temporal, prueba el ``.exe`` y desinstala."""
    with tempfile.TemporaryDirectory(prefix="ot-install-") as tmp:
        target = Path(tmp) / "app"
        run(
            [
                setup,
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/CURRENTUSER",
                f"/DIR={target}",
                f"/LOG={Path(tmp) / 'install.log'}",
            ],
            timeout=INSTALL_TIMEOUT_S,
        )
        smoke_test(target / EXE_NAME, BUILD_DIR / "smoke-installed.json")
        uninstallers = sorted(target.glob("unins*.exe"))
        if not uninstallers:
            msg = "la instalación no dejó desinstalador"
            raise BuildError(msg)
        run(
            [uninstallers[-1], "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
            timeout=INSTALL_TIMEOUT_S,
        )


def sha256(path: Path) -> str:
    """Huella SHA-256 de un archivo."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_checksums(files: Iterable[Path], target: Path) -> Path:
    """Escribe ``SHA256SUMS.txt`` (formato de ``sha256sum``, nombres sin ruta)."""
    lines = [f"{sha256(path)}  {path.name}" for path in sorted(files)]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return target


def build_parser() -> argparse.ArgumentParser:
    """Argumentos de línea de comandos."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--tag", help="etiqueta de la release (p. ej. v1.0.0) que debe coincidir")
    parser.add_argument("--skip-installer", action="store_true", help="no compilar el instalador")
    parser.add_argument(
        "--test-installer",
        action="store_true",
        help="instalar en silencio, probar y desinstalar (como en el CI)",
    )
    return parser


def build(args: argparse.Namespace) -> list[Path]:
    """Ejecuta todos los pasos y devuelve los archivos publicables."""
    on_windows = sys.platform == "win32"  # variable: mypy no descarta ninguna rama
    if not on_windows:
        msg = "el ejecutable solo se puede construir en Windows"
        raise BuildError(msg)
    version = read_version()
    if args.tag:
        check_tag(version, args.tag)
    artifacts = Artifacts(version)
    print(f"== Overlay Translator {version}", flush=True)
    shutil.rmtree(DIST_DIR, ignore_errors=True)
    shutil.rmtree(BUILD_DIR, ignore_errors=True)

    print("== Icono", flush=True)
    write_icon(ICON_FILE)
    print("== PyInstaller", flush=True)
    app_dir = run_pyinstaller()
    print("== Prueba de humo", flush=True)
    smoke_test(app_dir / EXE_NAME, BUILD_DIR / "smoke.json")
    print("== ZIP portable", flush=True)
    outputs = [make_portable_zip(app_dir, DIST_DIR / artifacts.portable_zip)]

    if not args.skip_installer:
        iscc = find_iscc()
        if iscc is None:
            msg = (
                "no se encontró Inno Setup 6 (ISCC.exe). Instálalo con "
                "`winget install JRSoftware.InnoSetup` o usa --skip-installer."
            )
            raise BuildError(msg)
        print("== Instalador", flush=True)
        setup = build_installer(iscc, app_dir, artifacts)
        if args.test_installer:
            print("== Prueba del instalador", flush=True)
            test_installer(setup)
        outputs.append(setup)

    outputs.append(write_checksums(outputs, DIST_DIR / CHECKSUMS))
    return outputs


def use_utf8_output() -> None:
    """Escribe la salida en UTF-8 aunque la consola o la tubería no lo sean.

    En el CI la salida va a una tubería y Python usa la página de códigos de
    Windows (cp1252), que no puede escribir el japonés de la prueba de humo.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada."""
    use_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        outputs = build(args)
    except BuildError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("== Listo", flush=True)
    for path in outputs:
        print(f"  {path.relative_to(ROOT)}  ({path.stat().st_size / 1_048_576:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
