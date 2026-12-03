# Spec de PyInstaller para Overlay Translator (modo carpeta, sin consola).
#
# No lo ejecutes directamente: usa `uv run --group build python scripts/build.py`,
# que genera antes el icono y después prueba el ejecutable resultante.
#
# Por qué cada sección (ver docs/adr/0007-empaquetado.md):
# - Modo carpeta (onedir): arranca en 1-2 s. Un solo .exe se descomprime en %TEMP%
#   en cada arranque y los antivirus lo marcan más a menudo.
# - Sin UPX: comprimir los binarios apenas ahorra espacio en el instalador (que ya
#   comprime con LZMA2) y es la causa más común de falsos positivos.
# - Imports ocultos: rapidocr, keyring, winrt y dxcam cargan módulos por nombre o
#   mediante entry points, y PyInstaller solo ve los `import` literales.
# - Exclusiones: binarios grandes que la aplicación nunca usa.

import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - SPECPATH lo define PyInstaller
sys.path.insert(0, str(ROOT / "src"))

from overlay_translator import __version__  # noqa: E402

APP_NAME = "OverlayTranslator"
ICON = ROOT / "build" / "icon" / "overlay-translator.ico"
if not ICON.is_file():
    raise SystemExit(f"Falta {ICON}: ejecuta scripts/build.py en lugar de PyInstaller.")

# Binarios que se descartan tras el análisis (comparación por subcadena de la ruta):
# - opengl32sw.dll: OpenGL por software de Qt (20 MB); solo pintamos con QPainter.
# - opencv_videoio_ffmpeg: lectura de vídeo de OpenCV (25 MB); solo usamos imágenes.
# - imageformats/qpdf y Qt6Pdf: abrir PDF como imagen; nunca lo hacemos.
EXCLUDED_BINARIES = ("opengl32sw.dll", "opencv_videoio_ffmpeg", "qpdf.dll", "Qt6Pdf.dll")
# Traducciones de los diálogos estándar de Qt: la interfaz ya está en español.
EXCLUDED_DATA_PREFIX = str(Path("PySide6") / "translations")

hiddenimports = [
    *collect_submodules("rapidocr"),
    *collect_submodules("keyring.backends"),
    *collect_submodules("win32ctypes"),
    *collect_submodules("dxcam"),
    *collect_submodules("winrt"),
]
datas = [
    # Modelos PP-OCRv6 small (Apache-2.0) y configuración YAML de RapidOCR.
    *collect_data_files("rapidocr"),
    # keyring descubre sus backends por entry points: sin estos metadatos no
    # encontraría el Administrador de credenciales.
    *copy_metadata("keyring"),
]
binaries = collect_dynamic_libs("ctranslate2")

a = Analysis(  # noqa: F821
    [str(ROOT / "src" / "overlay_translator" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "_tkinter", "pytest", "mypy"],
    noarchive=False,
    optimize=1,
)
a.binaries = [
    entry for entry in a.binaries if not any(name in entry[0] for name in EXCLUDED_BINARIES)
]
a.datas = [entry for entry in a.datas if not entry[0].startswith(EXCLUDED_DATA_PREFIX)]

pyz = PYZ(a.pure)  # noqa: F821


def windows_version_info(version: str) -> object:
    """Recurso VERSIONINFO del .exe (Propiedades → Detalles en el Explorador)."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    numbers = (*(int(part) for part in version.split(".")), 0)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040A04B0",  # español (internacional), Unicode
                        [
                            StringStruct("CompanyName", "JANL-05"),
                            StringStruct(
                                "FileDescription", "Overlay Translator - traductor en tiempo real"
                            ),
                            StringStruct("FileVersion", version),
                            StringStruct("InternalName", APP_NAME),
                            StringStruct("LegalCopyright", "MIT License"),
                            StringStruct("OriginalFilename", f"{APP_NAME}.exe"),
                            StringStruct("ProductName", "Overlay Translator"),
                            StringStruct("ProductVersion", version),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [0x040A, 1200])]),
        ],
    )


# El recurso de versión solo existe en ejecutables de Windows; en otros sistemas el
# spec sigue funcionando (sirve para comprobar el análisis de dependencias).
version_info = windows_version_info(__version__) if sys.platform == "win32" else None

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    icon=str(ICON),
    version=version_info,
    console=False,
    upx=False,
    debug=False,
    strip=False,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    upx=False,
    strip=False,
    name=APP_NAME,
)
