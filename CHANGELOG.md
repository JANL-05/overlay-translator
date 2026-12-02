# Changelog

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto usa [Versionado Semántico](https://semver.org/lang/es/).

## [Unreleased]

## [0.2.0] - 2026-12-02

### Added

- Captura de pantalla con backends intercambiables: DXGI y Windows Graphics Capture (vía dxcam) y mss como respaldo multiplataforma.
- Detector de cambios entre fotogramas (hash xxh3 + diferencia tolerante) para no procesar pantallas idénticas.
- `CaptureWorker`: hilo de captura a ritmo fijo con espera de estabilización para texto que aparece letra a letra.
- `LatestSlot`: buzón "el último gana" entre etapas del pipeline.
- Estadísticas de latencia con percentiles (`LatencyStats`).
- Script `scripts/benchmark_capture.py` para comparar backends.
- ADR-0002 sobre los backends de captura.

## [0.1.0] - 2026-12-02

### Added

- Estructura del repositorio con layout `src/` y subpaquetes `core`, `ocr`, `translators`, `ui`, `utils` y `config`.
- Configuración de proyecto con uv, Ruff, mypy estricto y pytest.
- Hooks de pre-commit, incluida la validación de Conventional Commits.
- Workflow de CI en GitHub Actions sobre Windows.
- Plantillas de issues y pull requests, Dependabot y CODEOWNERS.
- Documentación inicial: README con diagrama de arquitectura, guía de contribución y ADR-0001 sobre el stack.
- Punto de entrada `overlay-translator` con `--version` y `--log-level`.

[Unreleased]: https://github.com/JANL-05/overlay-translator/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/JANL-05/overlay-translator/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/JANL-05/overlay-translator/releases/tag/v0.1.0
