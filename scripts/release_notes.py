"""Extrae del CHANGELOG las notas de una versión para ``gh release``.

Se lee y escribe siempre en UTF-8. Hacerlo desde Windows PowerShell 5.1 con
``Get-Content`` interpreta el archivo con la codificación ANSI del sistema y
convierte «é» en «Ã©» en las notas publicadas.

    uv run python scripts/release_notes.py 0.4.0 --output release-notes.md
    gh release create v0.4.0 --target main --title v0.4.0 --notes-file release-notes.md
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parents[1] / "CHANGELOG.md"


def extract_notes(changelog: str, version: str) -> str:
    """Contenido de la sección ``## [version]`` sin su encabezado."""
    pattern = rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|^\[|\Z)"
    match = re.search(pattern, changelog, re.DOTALL | re.MULTILINE)
    if match is None or not match.group(1).strip():
        msg = f"no hay notas para la versión {version} en el CHANGELOG"
        raise ValueError(msg)
    return match.group(1).strip() + "\n"


def main(argv: list[str] | None = None) -> int:
    """Escribe las notas en ``--output`` (UTF-8 sin BOM)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="versión sin la v, p. ej. 0.4.0")
    parser.add_argument("--output", type=Path, required=True, help="archivo de salida")
    args = parser.parse_args(argv)
    try:
        notes = extract_notes(CHANGELOG.read_text(encoding="utf-8"), args.version)
    except ValueError as error:
        parser.error(str(error))
    args.output.write_text(notes, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
