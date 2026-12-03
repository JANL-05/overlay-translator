"""Pruebas del extractor de notas de versión."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release_notes.py"

CHANGELOG = """# Changelog

## [Unreleased]

## [0.2.0] - 2026-12-02

### Added

- Traducción en español: «árbol», 日本語.

## [0.1.0] - 2026-12-01

### Added

- Primera versión.

[0.2.0]: https://example.com/compare
"""


@pytest.fixture(scope="module")
def module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    loaded = importlib.util.module_from_spec(spec)
    sys.modules["release_notes"] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def test_extracts_middle_section(module: ModuleType) -> None:
    assert module.extract_notes(CHANGELOG, "0.2.0") == (
        "### Added\n\n- Traducción en español: «árbol», 日本語.\n"
    )


def test_extracts_last_section_before_links(module: ModuleType) -> None:
    assert module.extract_notes(CHANGELOG, "0.1.0") == "### Added\n\n- Primera versión.\n"


def test_unknown_or_empty_version_fails(module: ModuleType) -> None:
    with pytest.raises(ValueError, match=r"9\.9\.9"):
        module.extract_notes(CHANGELOG, "9.9.9")
    with pytest.raises(ValueError, match="Unreleased"):
        module.extract_notes(CHANGELOG, "Unreleased")


def test_real_changelog_writes_utf8(module: ModuleType, tmp_path: Path) -> None:
    output = tmp_path / "notes.md"
    assert module.main(["0.4.0", "--output", str(output)]) == 0
    text = output.read_bytes().decode("utf-8")
    assert "japonés" in text
    assert not text.startswith("﻿")
    assert "\r\n" not in text
