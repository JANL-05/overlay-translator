# Guía de contribución

Gracias por tu interés en mejorar Overlay Translator.

## Preparar el entorno

```powershell
git clone https://github.com/JANL-05/overlay-translator.git
cd overlay-translator
uv sync
uv run pre-commit install --install-hooks
```

## Estrategia de ramas

| Rama | Uso | Se fusiona en |
|---|---|---|
| `main` | Solo versiones publicadas, cada una con tag `vX.Y.Z` | — |
| `develop` | Integración; destino por defecto de los PRs | `release/*` |
| `feature/<nombre>` | Nueva funcionalidad | `develop` |
| `fix/<nombre>` | Corrección de errores en `develop` | `develop` |
| `release/<x.y.z>` | Estabilización y actualización del CHANGELOG | `main` y `develop` |
| `hotfix/<x.y.z>` | Corrección urgente de una versión publicada | `main` y `develop` |

Los PRs a `develop` se fusionan con **squash merge**: el título del PR se convierte en el commit final, así que debe seguir Conventional Commits.

## Conventional Commits

```
<tipo>(<ámbito opcional>): <descripción en imperativo>
```

| Tipo | Cuándo usarlo |
|---|---|
| `feat` | Nueva funcionalidad |
| `fix` | Corrección de un error |
| `perf` | Mejora de rendimiento sin cambiar el comportamiento |
| `refactor` | Cambio interno sin efecto visible |
| `docs` | Solo documentación |
| `test` | Añadir o corregir pruebas |
| `build` | Dependencias o empaquetado |
| `ci` | Workflows de GitHub Actions |
| `chore` | Mantenimiento que no encaja en lo anterior |

Ejemplos:

```
feat(capture): add Windows Graphics Capture backend
perf(ocr): skip unchanged frames using xxhash
fix(overlay): restore click-through after DPI change
```

Un cambio incompatible se marca con `!` (`feat(config)!: ...`) y una nota `BREAKING CHANGE:` en el cuerpo. El hook `commit-msg` rechaza los mensajes que no cumplan el formato.

## Estándares de código

- Python 3.12 con tipado estático completo (`mypy --strict` debe pasar).
- `ruff` para lint y formato; el CI rechaza código sin formatear.
- Identificadores, comentarios de código y mensajes de commit en inglés; documentación en español.
- Cada módulo nuevo llega con sus pruebas. Las que requieran APIs exclusivas de Windows se marcan con `@pytest.mark.windows`.
- Nada de trabajo pesado en el hilo de la UI: captura, OCR y traducción siempre en hilos o tareas asíncronas.

## Antes de abrir un PR

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

Rellena la plantilla del PR y, si el cambio afecta al rendimiento, adjunta mediciones de latencia.
