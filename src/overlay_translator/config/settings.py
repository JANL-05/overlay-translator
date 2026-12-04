"""Configuración tipada y persistente de la aplicación.

Se guarda en JSON en la carpeta de configuración del usuario
(``%LOCALAPPDATA%\\overlay-translator\\settings.json`` en Windows). Se usa pydantic para
validar cada campo al cargar: un archivo editado a mano con un valor inválido no
debe tumbar la aplicación.
"""

from __future__ import annotations

import json
import logging
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from overlay_translator.config.hotkeys import HotkeyParseError, parse_hotkey
from overlay_translator.config.languages import LANGUAGES, SOURCE_LANGUAGES
from overlay_translator.config.paths import app_paths
from overlay_translator.core.capture.factory import CaptureBackendName
from overlay_translator.core.models import Region

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

_HEX_COLOR_LENGTH: Final = 7


class DisplayMode(StrEnum):
    """Dónde se dibuja la traducción."""

    SUBTITLE = "subtitle"
    """Panel tipo subtítulo junto a la región capturada; el original sigue visible."""
    INLINE = "inline"
    """Sobre cada bloque de texto original, tapándolo."""


class SubtitlePosition(StrEnum):
    """Lado de la región en el que se coloca el panel de subtítulos."""

    BELOW = "below"
    ABOVE = "above"


class OcrEngineName(StrEnum):
    """Motor de reconocimiento de texto."""

    RAPIDOCR = "rapidocr"
    """PP-OCRv6 sobre onnxruntime: sin conexión, preciso con japonés y texto vertical."""
    WINDOWS = "windows"
    """OCR integrado de Windows: ligero, requiere el paquete de idioma japonés."""


class OcrModelSize(StrEnum):
    """Tamaño del modelo PP-OCRv6 (``tiny`` no reconoce japonés y no se ofrece)."""

    SMALL = "small"
    """Incluido en el paquete de RapidOCR (~31 MB): rápido, uso por defecto."""
    MEDIUM = "medium"
    """Más preciso con kanji poco comunes; se descarga la primera vez que se elige."""


class OcrDevice(StrEnum):
    """Dónde se ejecuta la inferencia de RapidOCR."""

    CPU = "cpu"
    DIRECTML = "directml"


class BinarizeMode(StrEnum):
    """Binarización opcional antes del OCR."""

    NONE = "none"
    OTSU = "otsu"
    ADAPTIVE = "adaptive"


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


def _validate_hotkey(value: str) -> str:
    try:
        return parse_hotkey(value).text
    except HotkeyParseError as exc:
        raise ValueError(str(exc)) from exc


class HotkeySettings(_Section):
    """Atajos globales, en el formato de Qt (``"Ctrl+Alt+R"``)."""

    select_region: str = "Ctrl+Alt+R"
    toggle_overlay: str = "Ctrl+Alt+T"
    show_history: str = "Ctrl+Alt+H"
    quit: str = "Ctrl+Alt+Q"

    _normalize = field_validator("select_region", "toggle_overlay", "show_history", "quit")(
        _validate_hotkey
    )

    def as_actions(self) -> dict[str, str]:
        """Devuelve ``{acción: atajo}``."""
        return {
            "select_region": self.select_region,
            "toggle_overlay": self.toggle_overlay,
            "show_history": self.show_history,
            "quit": self.quit,
        }


class OverlaySettings(_Section):
    """Aspecto y comportamiento del overlay."""

    display_mode: DisplayMode = DisplayMode.SUBTITLE
    subtitle_position: SubtitlePosition = SubtitlePosition.BELOW
    font_family: str = "Segoe UI"
    font_size_px: Annotated[int, Field(ge=8, le=96)] = 22
    min_font_size_px: Annotated[int, Field(ge=6, le=48)] = 11
    text_color: str = "#FFFFFF"
    background_color: str = "#000000"
    background_opacity: Annotated[float, Field(ge=0.0, le=1.0)] = 0.75
    padding_px: Annotated[int, Field(ge=0, le=64)] = 10
    corner_radius_px: Annotated[int, Field(ge=0, le=64)] = 8
    match_text_colors: bool = True
    """En el modo sobre el texto, copiar los colores de letra y fondo del original."""
    show_diagnostics: bool = True

    @field_validator("text_color", "background_color")
    @classmethod
    def _check_color(cls, value: str) -> str:
        if len(value) != _HEX_COLOR_LENGTH or not value.startswith("#"):
            msg = f"color inválido {value!r}; usa el formato #RRGGBB"
            raise ValueError(msg)
        int(value[1:], 16)  # lanza ValueError si no es hexadecimal
        return value.upper()


class CaptureSettings(_Section):
    """Parámetros de la captura."""

    backend: CaptureBackendName = "auto"
    target_fps: Annotated[float, Field(gt=0, le=240)] = 30.0
    settle_time_s: Annotated[float, Field(ge=0, le=5)] = 0.15
    max_wait_s: Annotated[float, Field(ge=0, le=10)] = 1.0
    """Lee la región aunque no se estabilice (juegos animados). 0 = esperar siempre."""
    region: Region | None = None


class OcrSettings(_Section):
    """Reconocimiento de texto y preprocesamiento."""

    engine: OcrEngineName = OcrEngineName.RAPIDOCR
    model: OcrModelSize = OcrModelSize.SMALL
    device: OcrDevice = OcrDevice.CPU
    threads: Annotated[int, Field(ge=1, le=16)] = 2
    """Hilos de CPU para la inferencia: pocos para no competir con el juego."""
    min_score: Annotated[float, Field(ge=0.0, le=1.0)] = 0.5
    filter_furigana: bool = True
    upscale: Annotated[float, Field(ge=1.0, le=4.0)] = 1.0
    grayscale: bool = False
    binarize: BinarizeMode = BinarizeMode.NONE


class TranslatorName(StrEnum):
    """Motor de traducción; ``off`` muestra solo el texto reconocido."""

    OFF = "off"
    DEEPL = "deepl"
    GOOGLE = "google"
    LLM = "llm"
    NLLB = "nllb"


class LlmSettings(_Section):
    """Servidor compatible con la API de OpenAI (OpenAI, Ollama, LM Studio…)."""

    base_url: str = "https://api.openai.com/v1"
    model: str = ""
    """Vacío hasta que el usuario lo elige: los nombres de modelo cambian a menudo."""
    temperature: Annotated[float, Field(ge=0.0, le=2.0)] = 0.2

    @field_validator("base_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            msg = f"URL inválida {value!r}; debe empezar por http:// o https://"
            raise ValueError(msg)
        return value

    @field_validator("model")
    @classmethod
    def _strip_model(cls, value: str) -> str:
        return value.strip()


class PivotSettings(_Section):
    """Traducción en dos pasos a través de un idioma intermedio (por defecto, inglés).

    El primer paso (``engine``) traduce del idioma de origen al intermedio y el
    motor principal de :class:`TranslationSettings`, del intermedio al de destino.
    Sirve para usar el motor más fuerte en japonés → inglés aunque sea flojo en
    español, o para pares que un motor no cubre bien directamente.
    """

    enabled: bool = False
    engine: TranslatorName = TranslatorName.LLM
    """Motor del primer paso (origen → idioma intermedio)."""
    language: str = "en"

    @field_validator("language")
    @classmethod
    def _check_language(cls, value: str) -> str:
        if value not in LANGUAGES:
            msg = f"idioma no admitido {value!r}; usa uno de {sorted(LANGUAGES)}"
            raise ValueError(msg)
        return value


class TranslationSettings(_Section):
    """Motor de traducción, idiomas y caché."""

    engine: TranslatorName = TranslatorName.DEEPL
    source_language: str = "ja"
    """Idioma del juego: decide también el OCR y las reglas propias de cada idioma."""
    target_language: str = "es"
    timeout_s: Annotated[float, Field(gt=0, le=120)] = 15.0
    context_lines: Annotated[int, Field(ge=0, le=20)] = 4
    """Bloques anteriores que se envían como contexto (DeepL y LLM)."""
    cache_size: Annotated[int, Field(ge=0, le=100_000)] = 5000
    nllb_threads: Annotated[int, Field(ge=1, le=16)] = 2
    llm: LlmSettings = LlmSettings()
    pivot: PivotSettings = PivotSettings()

    @property
    def uses_pivot(self) -> bool:
        """El pivote está activado y tiene sentido (el intermedio no es origen ni destino)."""
        return (
            self.pivot.enabled
            and self.engine is not TranslatorName.OFF
            and self.pivot.language not in {self.source_language, self.target_language}
        )

    @field_validator("source_language")
    @classmethod
    def _check_source(cls, value: str) -> str:
        if value not in SOURCE_LANGUAGES:
            msg = f"idioma del juego no admitido {value!r}; usa uno de {list(SOURCE_LANGUAGES)}"
            raise ValueError(msg)
        return value

    @field_validator("target_language")
    @classmethod
    def _check_language(cls, value: str) -> str:
        if value not in LANGUAGES:
            msg = f"idioma no admitido {value!r}; usa uno de {sorted(LANGUAGES)}"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _check_pair(self) -> TranslationSettings:
        if self.source_language == self.target_language:
            msg = "el idioma de destino debe ser distinto del idioma del juego"
            raise ValueError(msg)
        return self

    def with_source(self, code: str) -> TranslationSettings:
        """Copia con otro idioma del juego.

        Si el destino coincidía con el nuevo idioma, pasa a español (o a inglés si el
        juego está en español), para que el par siga siendo válido.
        """
        target = self.target_language
        if target == code:
            target = "es" if code != "es" else "en"
        return type(self).model_validate(
            self.model_dump() | {"source_language": code, "target_language": target}
        )


class UpdateSettings(_Section):
    """Aviso de nuevas versiones (solo avisa; nunca descarga)."""

    check: bool = True
    last_check: Annotated[float, Field(ge=0)] = 0.0
    """Marca de tiempo Unix de la última consulta correcta a GitHub."""


class GlossarySettings(_Section):
    """Glosario que se aplica al traducir (los términos viven en la base local)."""

    active: Annotated[str, Field(max_length=80)] = ""
    """Nombre del glosario activo; vacío si no se usa ninguno."""


class AppSettings(_Section):
    """Configuración completa."""

    hotkeys: HotkeySettings = HotkeySettings()
    overlay: OverlaySettings = OverlaySettings()
    capture: CaptureSettings = CaptureSettings()
    ocr: OcrSettings = OcrSettings()
    translation: TranslationSettings = TranslationSettings()
    updates: UpdateSettings = UpdateSettings()
    glossary: GlossarySettings = GlossarySettings()


def default_models_dir() -> Path:
    """Carpeta donde se descargan los modelos que no vienen incluidos.

    Los modelos nunca se versionan ni se empaquetan con la aplicación: así no se
    redistribuyen pesos con licencias restrictivas y el instalador sigue ligero.
    """
    return app_paths().models_dir


def default_settings_path() -> Path:
    """Ruta estándar del archivo de configuración para el usuario actual."""
    return app_paths().settings_file


class SettingsStore:
    """Lee y escribe :class:`AppSettings` en disco."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_settings_path()

    def load(self) -> AppSettings:
        """Carga la configuración.

        Si el archivo no existe se usan los valores por defecto. Si está dañado o
        no es válido, se conserva una copia ``.bak`` para no perder lo que el
        usuario escribió y se arranca con los valores por defecto.
        """
        if not self.path.exists():
            return AppSettings()
        try:
            raw = self.path.read_text(encoding="utf-8")
            return AppSettings.model_validate_json(raw)
        except (OSError, ValidationError, ValueError) as exc:
            backup = self.path.with_suffix(".json.bak")
            logger.warning(
                "Configuración inválida en %s (%s); se usan valores por defecto y se "
                "guarda una copia en %s",
                self.path,
                exc,
                backup,
            )
            try:
                self.path.replace(backup)
            except OSError:
                logger.exception("No se pudo crear la copia de seguridad %s", backup)
            return AppSettings()

    def save(self, settings: AppSettings) -> None:
        """Guarda de forma atómica: escribe en un temporal y lo renombra.

        Así un cierre inesperado a mitad de escritura nunca deja un archivo cortado.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        payload = json.dumps(settings.model_dump(mode="json"), indent=2, ensure_ascii=False)
        tmp.write_text(payload + "\n", encoding="utf-8")
        tmp.replace(self.path)
