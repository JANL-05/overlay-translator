"""Pruebas de la configuración persistente."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from overlay_translator.config.languages import (
    LANGUAGES,
    SOURCE_LANGUAGES,
    can_be_vertical,
    language,
    ocr_language_candidates,
    uses_furigana,
)
from overlay_translator.config.settings import (
    AppSettings,
    DisplayMode,
    HotkeySettings,
    LlmSettings,
    OcrDevice,
    OcrEngineName,
    OcrModelSize,
    OverlaySettings,
    SettingsStore,
    TranslationSettings,
    TranslatorName,
    default_models_dir,
    default_settings_path,
)
from overlay_translator.core.models import Region

if TYPE_CHECKING:
    from pathlib import Path


def test_defaults() -> None:
    settings = AppSettings()
    assert settings.hotkeys.as_actions() == {
        "select_region": "Ctrl+Alt+R",
        "toggle_overlay": "Ctrl+Alt+T",
        "show_history": "Ctrl+Alt+H",
        "quit": "Ctrl+Alt+Q",
    }
    assert settings.overlay.display_mode is DisplayMode.SUBTITLE
    assert settings.capture.region is None


def test_default_path_is_in_user_config_dir() -> None:
    path = default_settings_path()
    assert path.name == "settings.json"
    assert path.parent.name == "overlay-translator"


def test_hotkeys_are_normalized() -> None:
    assert HotkeySettings(quit="alt+ctrl+q").quit == "Ctrl+Alt+Q"


def test_invalid_hotkey_rejected() -> None:
    with pytest.raises(ValidationError):
        HotkeySettings(quit="Q")


@pytest.mark.parametrize("color", ["red", "#FFF", "#GGGGGG", "FFFFFF0"])
def test_invalid_color_rejected(color: str) -> None:
    with pytest.raises(ValidationError):
        OverlaySettings(text_color=color)


def test_color_is_uppercased() -> None:
    assert OverlaySettings(text_color="#ffcc00").text_color == "#FFCC00"


def test_settings_are_immutable() -> None:
    with pytest.raises(ValidationError):
        AppSettings().overlay.font_size_px = 40  # type: ignore[misc]


def test_round_trip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "cfg" / "settings.json")
    original = AppSettings().model_copy(
        update={
            "overlay": OverlaySettings(display_mode=DisplayMode.INLINE, font_size_px=30),
            "capture": AppSettings().capture.model_copy(
                update={"region": Region(10, 20, 300, 400)}
            ),
        }
    )
    store.save(original)
    loaded = store.load()
    assert loaded == original
    assert loaded.capture.region == Region(10, 20, 300, 400)
    assert not store.path.with_suffix(".json.tmp").exists()


def test_missing_file_gives_defaults(tmp_path: Path) -> None:
    assert SettingsStore(tmp_path / "nope.json").load() == AppSettings()


def test_corrupt_file_is_backed_up(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{ no es json", encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()
    assert not path.exists()
    assert path.with_suffix(".json.bak").read_text(encoding="utf-8") == "{ no es json"


def test_invalid_values_are_backed_up(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"overlay": {"font_size_px": 9999}}), encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()
    assert path.with_suffix(".json.bak").exists()


def test_unknown_keys_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"future_option": 1, "overlay": {"font_size_px": 30}}))
    assert SettingsStore(path).load().overlay.font_size_px == 30


def test_invalid_region_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = {"capture": {"region": {"left": 0, "top": 0, "width": 0, "height": 5}}}
    path.write_text(json.dumps(payload))
    assert SettingsStore(path).load().capture.region is None


def test_ocr_defaults() -> None:
    ocr = AppSettings().ocr
    assert ocr.engine is OcrEngineName.RAPIDOCR
    assert ocr.model is OcrModelSize.SMALL
    assert ocr.device is OcrDevice.CPU
    assert ocr.threads == 2
    assert ocr.filter_furigana is True
    assert AppSettings().overlay.match_text_colors is True


def test_ocr_settings_validated(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ocr": {"model": "huge"}}))
    assert SettingsStore(path).load().ocr == AppSettings().ocr


def test_models_dir_is_in_user_data_dir() -> None:
    assert default_models_dir().name == "models"
    assert default_models_dir().parent.name == "overlay-translator"


def test_translation_defaults() -> None:
    translation = AppSettings().translation
    assert translation.engine is TranslatorName.DEEPL
    assert (translation.source_language, translation.target_language) == ("ja", "es")
    assert translation.llm.model == ""
    assert translation.llm.base_url == "https://api.openai.com/v1"


def test_llm_url_is_normalized() -> None:
    assert LlmSettings(base_url=" http://localhost:11434/v1/ ").base_url == (
        "http://localhost:11434/v1"
    )
    with pytest.raises(ValidationError):
        LlmSettings(base_url="localhost:11434")


def test_unknown_language_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        TranslationSettings(target_language="xx")
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"translation": {"target_language": "xx"}}))
    assert SettingsStore(path).load().translation == AppSettings().translation


def test_translation_settings_round_trip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    llm = LlmSettings(base_url="http://localhost:1234/v1", model="gemma")
    translation = TranslationSettings(engine=TranslatorName.LLM, target_language="en", llm=llm)
    store.save(AppSettings(translation=translation))

    assert store.load().translation == translation


def test_every_language_has_engine_codes() -> None:
    for code, entry in LANGUAGES.items():
        assert entry.code == code
        assert entry.deepl_source
        assert entry.deepl_target
        assert "_" in entry.nllb
    assert language("ja").nllb == "jpn_Jpan"


def test_game_language_and_pair_validation() -> None:
    english = TranslationSettings().with_source("en")
    assert (english.source_language, english.target_language) == ("en", "es")

    to_english = TranslationSettings(target_language="en")
    assert to_english.with_source("en").target_language == "es"
    assert english.with_source("ja") == english.model_copy(update={"source_language": "ja"})

    with pytest.raises(ValidationError, match="distinto del idioma del juego"):
        TranslationSettings(source_language="en", target_language="en")
    with pytest.raises(ValidationError, match="idioma del juego no admitido"):
        TranslationSettings(source_language="fr")


def test_language_rules() -> None:
    assert uses_furigana("ja")
    assert not uses_furigana("en")
    assert can_be_vertical("ja")
    assert not can_be_vertical("en")
    assert ocr_language_candidates("ja") == ("ja",)
    assert ocr_language_candidates("en")[:2] == ("en", "es")
    assert set(SOURCE_LANGUAGES) <= set(LANGUAGES)
