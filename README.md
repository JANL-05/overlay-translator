# Overlay Translator

[![CI](https://github.com/JANL-05/overlay-translator/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/JANL-05/overlay-translator/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-lightgrey)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Traductor en tiempo real para videojuegos y aplicaciones sin traducción oficial. Captura una región de la pantalla, reconoce el texto con OCR, lo traduce y lo superpone en un **overlay transparente y click-through** que no interfiere con el juego.

> **Estado:** pre-alfa (`v0.4.0`, con la traducción del Módulo 4 en `develop`). Listos la captura de pantalla, el overlay con selector de región y atajos, el OCR de japonés y la traducción con DeepL, Google, un LLM o NLLB local. Consulta la [hoja de ruta](#hoja-de-ruta).

## Características previstas

- Captura de pantalla por GPU (Windows Graphics Capture / DXGI) con detección de cambios por hash: si la pantalla no cambia, no se procesa nada.
- OCR intercambiable, optimizado para **japonés**: RapidOCR (modelos PP-OCR en ONNX), Windows OCR y Tesseract.
- Traducción intercambiable: modelo local offline (NLLB-200 vía CTranslate2), APIs en la nube (DeepL, Google) o cualquier LLM compatible con OpenAI (OpenAI, Ollama, LM Studio), con caché en memoria.
- Overlay transparente, click-through y excluido de la propia captura; compatible con *Borderless Windowed*.
- Selector de región, hotkeys globales, historial de diálogos y estilo de texto configurable.

## Arquitectura

```mermaid
flowchart LR
    subgraph T1["Hilo de captura"]
        CAP["CaptureBackend<br/>WGC · DXGI · mss"] --> DIFF{"¿Frame cambió?<br/>hash xxhash"}
    end
    DIFF -- no --> DROP(["descartar"])
    DIFF -- sí --> Q1[["cola (último frame)"]]

    subgraph T2["Hilo OCR"]
        Q1 --> PRE["Preprocesamiento<br/>gris · binarizado · escalado"]
        PRE --> OCR["OcrEngine<br/>RapidOCR · Windows OCR · Tesseract"]
    end

    OCR --> Q2[["cola de textos"]]

    subgraph T3["Event loop asyncio"]
        Q2 --> CACHE{"¿En caché?"}
        CACHE -- no --> TR["Translator<br/>NLLB · OPUS-MT · DeepL · OpenAI"]
        TR --> CACHE_W["guardar en caché"]
    end

    CACHE -- sí --> SIG
    CACHE_W --> SIG["señal Qt en cola"]

    subgraph T4["Hilo principal Qt"]
        SIG --> OVL["Overlay click-through"]
        SIG --> HIST["Historial"]
    end
```

Cada etapa corre en su propio hilo y las colas guardan **solo el elemento más reciente**: si el OCR va más lento que la captura, se descartan frames intermedios en vez de acumular latencia. Más detalle en [`docs/architecture.md`](docs/architecture.md).

## Requisitos

- Windows 10 (2004 o posterior) u 11, 64 bits.
- Juegos en modo **ventana sin bordes** (*Borderless Windowed*); la pantalla completa exclusiva no admite overlays externos.

## Uso

```powershell
uv run overlay-translator
```

La aplicación vive en la **bandeja del sistema** (icono 訳). Desde ella o con los atajos globales:

| Acción | Atajo por defecto |
|---|---|
| Seleccionar la región a traducir | `Ctrl+Alt+R` |
| Mostrar u ocultar el overlay | `Ctrl+Alt+T` |
| Salir | `Ctrl+Alt+Q` |

Los atajos se cambian en **Configurar atajos…** y el modo de visualización (subtítulo debajo, subtítulo encima o sobre el texto original) en **Modo de visualización**. La configuración se guarda en `%APPDATA%\overlay-translator\settings.json`.

### Motor OCR

En la bandeja, **Motor OCR** permite elegir:

| Opción | Cuándo usarla |
|---|---|
| RapidOCR rápido (PP-OCRv6 small) | Por defecto. Incluido en el paquete, lee texto horizontal y vertical. |
| RapidOCR preciso (PP-OCRv6 medium) | Fuentes pequeñas o muy estilizadas. Se descarga la primera vez (unos 80 MB) en `%LOCALAPPDATA%\overlay-translator\models`. |
| Windows OCR | Equipos muy modestos. No lee texto vertical. |

Windows OCR necesita el paquete de reconocimiento japonés. Para instalarlo, abre PowerShell **como administrador**:

```powershell
Add-WindowsCapability -Online -Name "Language.OCR~~~ja-JP~0.0.1.0"
```

La opción **Filtrar furigana** quita la lectura en kana que aparece sobre los kanji para que no se mezcle con el texto principal.

En el modo **Sobre el texto original**, **Copiar colores del texto original** (en *Modo de visualización*) pinta cada bloque con el color de letra y de fondo del juego, de modo que el nombre de un personaje conserva su color y el texto se integra en la caja de diálogo.

### Traducción

En la bandeja, **Traducción** elige el motor. Mientras llega la traducción, el overlay muestra el japonés reconocido.

| Motor | Qué necesita | Notas |
|---|---|---|
| DeepL (recomendado) | Clave de la [API de DeepL](https://www.deepl.com/pro-api) | El plan Free da 500 000 caracteres al mes. Usa los diálogos anteriores como contexto. |
| Google Translate | Clave de [Cloud Translation](https://cloud.google.com/translate) | De pago por carácter tras el crédito gratuito. |
| LLM | Un servidor compatible con OpenAI y un modelo | OpenAI necesita clave; Ollama y LM Studio funcionan en local sin clave. |
| NLLB local | Nada (descarga unos 630 MB la primera vez) | Sin conexión, en CPU con 2 hilos. Licencia del modelo CC-BY-NC 4.0: solo uso no comercial. |
| Desactivada | — | Muestra solo el texto japonés. |

Las claves, el idioma de destino y el servidor LLM se configuran en **Traducción → Configurar traducción…**. Las claves se guardan cifradas en el **Administrador de credenciales de Windows** y nunca en `settings.json`. También se pueden pasar por variable de entorno, que tiene prioridad:

```powershell
$env:OVERLAY_TRANSLATOR_DEEPL_KEY = "tu-clave:fx"
uv run overlay-translator
```

Para traducir con un LLM local con [Ollama](https://ollama.com/):

```powershell
ollama pull qwen3:8b
```

Después, en **Configurar traducción…**, elige el preajuste *Ollama (local)* y escribe el modelo (`qwen3:8b`). La primera petición tarda mientras Ollama carga el modelo en memoria. Ten en cuenta que un LLM local compite con el juego por la GPU.

Las traducciones se guardan en una caché en memoria: un texto repetido se muestra al instante y no gasta cuota.

## Desarrollo

Requisitos: [Git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/) y [GitHub CLI](https://cli.github.com/). uv instala automáticamente Python 3.12 para el proyecto.

```powershell
git clone https://github.com/JANL-05/overlay-translator.git
cd overlay-translator
uv sync                                     # crea .venv e instala dependencias
uv run pre-commit install --install-hooks   # activa los hooks de calidad
uv run overlay-translator --version
```

Comprobaciones (las mismas que ejecuta el CI):

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

Lee [`CONTRIBUTING.md`](CONTRIBUTING.md) para la estrategia de ramas y el formato de commits.

## Estructura del repositorio

```
src/overlay_translator/
├── core/          # captura, detección de cambios, pipeline
├── ocr/           # motores OCR y preprocesamiento
├── translators/   # motores de traducción y caché
├── ui/            # overlay, selector de región, ajustes, bandeja
├── utils/         # logging, tiempos, Win32
└── config/        # configuración tipada
tests/             # pruebas unitarias, de integración y benchmarks
docs/              # arquitectura y decisiones (ADR)
```

## Hoja de ruta

| Versión | Hito | Estado |
|---|---|---|
| `0.1.0` | Setup del repositorio, CI y calidad | ✅ |
| `0.2.0` | Módulo 1: captura de pantalla ultrarrápida ([benchmarks](docs/benchmarks.md)) | ✅ |
| `0.3.0` | Módulo 2: overlay click-through y selector de región | ✅ |
| `0.4.0` | Módulo 3: OCR y preprocesamiento | ✅ |
| `0.5.0` | Módulo 4: traducción asíncrona con caché | 🚧 |
| `0.6.0` | Integración del pipeline, hotkeys, historial y ajustes | ⏳ |
| `1.0.0` | Módulo 5: ejecutable `.exe` e instalador | ⏳ |

## Licencia

Código bajo licencia [MIT](LICENSE). Los modelos de IA se descargan por separado y conservan su propia licencia; por ejemplo, NLLB-200 es CC-BY-NC 4.0 (solo uso no comercial).
