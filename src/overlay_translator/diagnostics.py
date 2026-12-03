"""Prueba de humo del ejecutable empaquetado (``--smoke-test``).

PyInstaller descubre las dependencias analizando los ``import``; lo que se carga de
forma dinámica (modelos ONNX dentro de ``rapidocr``, *backends* de ``keyring``,
el certificado raíz de ``certifi``, los módulos ``winrt``, los *plugins* de Qt)
puede quedarse fuera sin que el empaquetado falle. Esta prueba ejercita cada una
de esas piezas dentro del ``.exe`` real y escribe un informe JSON; el CI la ejecuta
antes de publicar nada.

No abre ventanas, no captura la pantalla (los equipos del CI no tienen una
pantalla real) y no hace peticiones de red.
"""

from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from overlay_translator import __version__

if TYPE_CHECKING:
    from collections.abc import Callable

SAMPLE_TEXT: Final = "日本語のテスト"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Resultado de una comprobación."""

    name: str
    ok: bool
    detail: str
    elapsed_ms: float


@dataclass(frozen=True, slots=True)
class SmokeReport:
    """Informe completo."""

    version: str
    python: str
    platform: str
    frozen: bool
    checks: list[CheckResult]

    @property
    def ok(self) -> bool:
        """Si todas las comprobaciones pasaron."""
        return all(check.ok for check in self.checks)

    def to_json(self) -> str:
        """Informe en JSON legible."""
        data = asdict(self) | {"ok": self.ok}
        return json.dumps(data, indent=2, ensure_ascii=False)


def _check_settings() -> str:
    from overlay_translator.config.paths import app_paths  # noqa: PLC0415
    from overlay_translator.config.settings import AppSettings  # noqa: PLC0415

    settings = AppSettings()
    restored = AppSettings.model_validate_json(settings.model_dump_json())
    if restored != settings:
        msg = "la configuración no sobrevive a JSON"
        raise RuntimeError(msg)
    paths = app_paths()
    return f"datos en {paths.data_dir}" + (" (portable)" if paths.portable else "")


def _check_database() -> str:
    from overlay_translator.core.database import Database  # noqa: PLC0415
    from overlay_translator.core.history import HistoryStore  # noqa: PLC0415

    database = Database(None)
    try:
        history = HistoryStore(database)
        history.add([("テスト", "prueba")], "smoke")
        found = history.recent(query="PRUEBA")
        if len(found) != 1:
            msg = "la búsqueda del historial no funciona"
            raise RuntimeError(msg)
    finally:
        database.close()
    import sqlite3  # noqa: PLC0415

    return f"SQLite {sqlite3.sqlite_version}"


def _render_sample() -> object:
    """Dibuja :data:`SAMPLE_TEXT` en negro sobre blanco y lo devuelve en BGR."""
    import numpy as np  # noqa: PLC0415
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: PLC0415

    image = QImage(360, 80, QImage.Format.Format_RGB888)
    image.fill(QColor(255, 255, 255))
    painter = QPainter(image)
    try:
        font = QFont()
        font.setFamilies(["Yu Gothic UI", "Meiryo", "MS Gothic", "Noto Sans CJK JP"])
        font.setPixelSize(40)
        painter.setFont(font)
        painter.setPen(QColor(0, 0, 0))
        painter.drawText(image.rect(), int(Qt.AlignmentFlag.AlignCenter), SAMPLE_TEXT)
    finally:
        painter.end()
    width, height, stride = image.width(), image.height(), image.bytesPerLine()
    rgb = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(height, stride)
    return np.ascontiguousarray(rgb[:, : width * 3].reshape(height, width, 3)[:, :, ::-1])


def _check_qt() -> str:
    from PySide6 import __version__ as pyside_version  # noqa: PLC0415
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415

    from overlay_translator.ui.tray import build_app_icon  # noqa: PLC0415
    from overlay_translator.utils.qt_offscreen import use_system_fonts  # noqa: PLC0415

    use_system_fonts()
    app = QApplication.instance() or QApplication([sys.argv[0], "-platform", "offscreen"])
    icon = build_app_icon()
    if icon.isNull():
        msg = "no se pudo dibujar el icono"
        raise RuntimeError(msg)
    # La ventana principal y el canal de activación (QtNetwork) también tienen que
    # estar en el paquete: se crean aquí para que una omisión falle en el CI.
    from overlay_translator.config.settings import AppSettings  # noqa: PLC0415
    from overlay_translator.ui.activation import ActivationServer  # noqa: PLC0415
    from overlay_translator.ui.main_window import MainWindow  # noqa: PLC0415

    window = MainWindow(AppSettings())
    window.deleteLater()
    ActivationServer(name="overlay-translator-smoke-test").deleteLater()
    return (
        f"PySide6 {pyside_version}, plataforma {QApplication.platformName()} "
        f"({type(app).__name__}), ventana principal y QtNetwork listos"
    )


def ocr_matches(text: str, expected: str = SAMPLE_TEXT, minimum: float = 0.6) -> bool:
    """Si el OCR reconoció al menos ``minimum`` de los caracteres esperados.

    Se admite algún error (un OCR real puede confundir un kana), pero un texto
    vacío o ajeno significa que la imagen o el motor no funcionan.
    """
    found = sum(1 for char in expected if char in text)
    return found >= minimum * len(expected)


def _check_ocr() -> str:
    import numpy as np  # noqa: PLC0415

    from overlay_translator.config.settings import OcrSettings  # noqa: PLC0415
    from overlay_translator.ocr.factory import create_ocr_engine  # noqa: PLC0415

    image = _render_sample()
    if not isinstance(image, np.ndarray):
        msg = "imagen de prueba inválida"
        raise TypeError(msg)
    with (
        tempfile.TemporaryDirectory() as models_dir,
        create_ocr_engine(OcrSettings(), Path(models_dir)) as engine,
    ):
        lines = engine.recognize(image)
    text = "".join(line.text for line in lines)
    if not ocr_matches(text):
        msg = (
            f"{engine.name} leyó «{text}» en lugar de «{SAMPLE_TEXT}» "
            "(¿faltan fuentes japonesas o los modelos del OCR?)"
        )
        raise RuntimeError(msg)
    return f"{engine.name}: «{text}»"


def _check_translation_runtime() -> str:
    import ctranslate2  # noqa: PLC0415
    import sentencepiece  # noqa: PLC0415

    return f"CTranslate2 {ctranslate2.__version__}, sentencepiece {sentencepiece.__version__}"


def _check_tls() -> str:
    import ssl  # noqa: PLC0415

    import certifi  # noqa: PLC0415

    bundle = Path(certifi.where())
    context = ssl.create_default_context(cafile=str(bundle))
    count = len(context.get_ca_certs())
    if count == 0:
        msg = f"{bundle} no contiene certificados"
        raise RuntimeError(msg)
    return f"{count} certificados raíz"


def _check_keyring() -> str:
    import keyring  # noqa: PLC0415
    from keyring.backends import fail  # noqa: PLC0415

    backend = keyring.get_keyring()
    available = not isinstance(backend, fail.Keyring)
    detail = type(backend).__module__ if available else "sin almacén (normal fuera de Windows)"
    # Solo en Windows es un fallo: allí el Administrador de credenciales siempre está.
    if sys.platform == "win32" and not available:
        msg = "no se encontró el Administrador de credenciales (falta keyring.backends)"
        raise RuntimeError(msg)
    return detail


WINDOWS_MODULES: Final = (
    "dxcam",
    "winrt.windows.media.ocr",
    "winrt.windows.graphics.imaging",
    "winrt.windows.globalization",
    "winrt.windows.storage.streams",
)


def _check_windows_modules() -> str:
    import importlib  # noqa: PLC0415

    # Patrón "variable + if": mypy evalúa sys.platform de forma estática.
    detail = "no aplica fuera de Windows"
    if sys.platform == "win32":
        for name in WINDOWS_MODULES:
            importlib.import_module(name)
        detail = ", ".join(WINDOWS_MODULES)
    return detail


CHECKS: Final[tuple[tuple[str, Callable[[], str]], ...]] = (
    ("configuración", _check_settings),
    ("base de datos", _check_database),
    ("Qt", _check_qt),
    ("OCR", _check_ocr),
    ("traducción local", _check_translation_runtime),
    ("certificados TLS", _check_tls),
    ("almacén de claves", _check_keyring),
    ("módulos de Windows", _check_windows_modules),
)


type Check = tuple[str, Callable[[], str]]


def run_checks(checks: tuple[Check, ...] | None = None) -> SmokeReport:
    """Ejecuta las comprobaciones (por defecto :data:`CHECKS`); un fallo no detiene las demás."""
    from overlay_translator.config.paths import is_frozen  # noqa: PLC0415

    results: list[CheckResult] = []
    for name, check in CHECKS if checks is None else checks:
        start = time.perf_counter()
        try:
            detail = check()
        except Exception as error:  # se informa de cualquier fallo, sin abortar
            ok, detail = False, f"{type(error).__name__}: {error}"
        else:
            ok = True
        elapsed = (time.perf_counter() - start) * 1000
        results.append(CheckResult(name, ok, detail, round(elapsed, 1)))
    return SmokeReport(
        version=__version__,
        python=platform.python_version(),
        platform=platform.platform(),
        frozen=is_frozen(),
        checks=results,
    )


def run_smoke_test(report_path: Path) -> int:
    """Ejecuta la prueba, escribe el informe y devuelve el código de salida (0 = bien)."""
    report = run_checks()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report.to_json() + "\n", encoding="utf-8")
    return 0 if report.ok else 1
