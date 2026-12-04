# Overlay Translator

[![CI](https://github.com/JANL-05/overlay-translator/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/JANL-05/overlay-translator/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-lightgrey)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Traductor en tiempo real para videojuegos y aplicaciones sin traducción oficial, en japonés o en inglés. Captura una región de la pantalla, reconoce el texto con OCR, lo traduce y lo superpone en un **overlay transparente y click-through** que no interfiere con el juego.

> **Estado:** `v1.3.0`. Listos la captura de pantalla (también en juegos con animación), el overlay con selector de región y atajos, el OCR de japonés e inglés, la traducción con DeepL, Google, un LLM o NLLB local (también en dos pasos a través del inglés), los glosarios por juego (con importación desde VNDB), el historial de diálogos, la ventana principal, la ventana de ajustes y el instalador para Windows. Consulta la [hoja de ruta](#hoja-de-ruta).

## Características previstas

- Captura de pantalla por GPU (Windows Graphics Capture / DXGI) con detección de cambios por hash: si la pantalla no cambia, no se procesa nada.
- OCR intercambiable, optimizado para **japonés** y compatible con **inglés**: RapidOCR (modelos PP-OCR en ONNX), Windows OCR y Tesseract.
- Traducción intercambiable: modelo local offline (NLLB-200 vía CTranslate2), APIs en la nube (DeepL, Google) o cualquier LLM compatible con OpenAI (OpenAI, Ollama, LM Studio), con caché en memoria.
- Overlay transparente, click-through y excluido de la propia captura; compatible con *Borderless Windowed*.
- Selector de región, hotkeys globales, historial de diálogos y estilo de texto configurable.
- Glosarios por juego para que nombres y términos se traduzcan siempre igual, con sugerencias desde el historial e importación de personajes desde VNDB.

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

## Instalación

Descarga la última versión desde [Releases](https://github.com/JANL-05/overlay-translator/releases/latest). Hay dos formatos:

| Archivo | Para qué |
|---|---|
| `OverlayTranslator-X.Y.Z-win64-setup.exe` | Instalador por usuario: no pide permisos de administrador, crea accesos directos y se desinstala desde *Configuración → Aplicaciones*. Opcionalmente arranca con Windows. |
| `OverlayTranslator-X.Y.Z-win64-portable.zip` | Versión portable: descomprímela donde quieras (p. ej. un USB). Configuración, historial y modelos se guardan en la carpeta `data\` junto al ejecutable. |

El programa no está firmado digitalmente, así que la primera vez Windows SmartScreen puede mostrar «Windows protegió su PC». Pulsa **Más información → Ejecutar de todas formas**. Si quieres comprobar la descarga, compara su hash con `SHA256SUMS.txt` de la misma release:

```powershell
Get-FileHash .\OverlayTranslator-X.Y.Z-win64-setup.exe -Algorithm SHA256
```

Para actualizar no hace falta desinstalar: el instalador cierra la aplicación si está abierta y conserva tus ajustes.

## Uso

Abre **Overlay Translator** desde el menú Inicio (o, desde el código fuente, `uv run overlay-translator`). Se abre la **ventana principal**, con todas las opciones:

- estado y región que se está traduciendo;
- **Seleccionar región** (la ventana se minimiza para que veas el juego) y **Mostrar overlay**;
- modo de visualización, motor OCR y motor de traducción;
- furigana, colores del texto original y diagnóstico;
- **Historial**, **Ajustes…**, el aviso de nueva versión y **Salir**.

Al cerrar la ventana con la X, la aplicación **sigue funcionando en la bandeja del sistema** (icono 訳): un clic en el icono vuelve a abrirla, y su menú tiene las mismas opciones. Para cerrarla del todo, usa **Salir**. Si abres la aplicación cuando ya está en marcha, aparece la ventana existente.

La ventana principal, los ajustes, los avisos y el menú de la bandeja **no aparecen en las capturas** (`WDA_EXCLUDEFROMCAPTURE`): aunque queden encima de la región, el OCR lee el juego que hay detrás y nunca traduce la propia interfaz. Por lo mismo, tampoco salen en las capturas de pantalla de Windows (Recortes, Xbox Game Bar).

Con la opción *Iniciar con Windows* del instalador, la aplicación arranca solo en la bandeja (`--minimized`), sin abrir la ventana.

Atajos globales:

| Acción | Atajo por defecto |
|---|---|
| Seleccionar la región a traducir | `Ctrl+Alt+R` |
| Mostrar u ocultar el overlay | `Ctrl+Alt+T` |
| Abrir el historial de diálogos | `Ctrl+Alt+H` |
| Salir | `Ctrl+Alt+Q` |

El modo de visualización (subtítulo debajo, subtítulo encima o sobre el texto original) se cambia al momento en **Modo de visualización**. Todo lo demás está en **Ajustes…**. La configuración se guarda en `%LOCALAPPDATA%\overlay-translator\settings.json`.

### Ajustes

**Ajustes…** abre una ventana con cinco pestañas. Los cambios se aplican al pulsar *Aceptar* y solo reinician la parte que cambia: cambiar el color de la letra no interrumpe la traducción.

| Pestaña | Qué contiene |
|---|---|
| Visualización | Modo, fuente, tamaños, colores, opacidad del fondo, márgenes y esquinas, con vista previa. |
| Traducción | Motor, idioma de destino, contexto, claves de API y servidor LLM. |
| OCR | Motor, CPU o GPU, confianza mínima, furigana y preprocesamiento de la imagen. |
| Atajos | Los atajos globales. Mientras la ventana está abierta, los atajos se desactivan para poder escribirlos. |
| Rendimiento | Método de captura, capturas por segundo, hilos de CPU, caché y botón para borrarla, y el aviso de nuevas versiones. |

Si el juego va justo de CPU, baja los hilos de OCR y de NLLB en **Rendimiento**: la traducción tarda un poco más, pero el juego no pierde fotogramas.

### Nuevas versiones

Al arrancar, como mucho una vez al día, la aplicación consulta las releases públicas de GitHub. Si hay una versión nueva, lo avisa con una notificación y una entrada **Descargar la versión X…** en la bandeja, que abren la página de la release. Nunca descarga ni instala nada por su cuenta. Se desactiva en **Ajustes… → Rendimiento → Buscar nuevas versiones al iniciar**.

### Registros

Si algo falla, el registro está en `%LOCALAPPDATA%\overlay-translator\Logs\overlay-translator.log` (en la versión portable, en `data\logs\`). Adjúntalo al abrir una incidencia; nunca contiene claves de API.

### Historial

**Historial** (`Ctrl+Alt+H`) abre una ventana con todas las frases traducidas, con su hora y su original. Sirve para releer un diálogo que pasó demasiado rápido.

- El buscador encuentra texto en el original o en la traducción, sin distinguir mayúsculas.
- **Copiar** (o `Ctrl+C`) copia las filas seleccionadas, o todas si no hay selección.
- **Exportar…** guarda en un `.txt` todo lo que coincide con la búsqueda.
- **Siempre encima** mantiene la ventana sobre el juego (en modo ventana sin bordes).

La ventana no aparece en las capturas, así que el OCR nunca la lee.

### Idioma del juego

En la ventana principal, **Idioma del juego** elige entre **japonés** e **inglés** (también en **Configurar traducción…**). El cambio se aplica al momento: el OCR y la traducción se reinician con el nuevo idioma.

- **RapidOCR** lee el inglés con el mismo modelo incluido, sin descargar nada.
- **Windows OCR** usa cualquier reconocedor de alfabeto latino instalado: en un Windows en español o en inglés no hace falta instalar nada.
- Con un juego en inglés no se aplican el filtro de furigana ni la detección de texto vertical, y **Importar de VNDB…** se desactiva. Las **Sugerencias…** usan reglas para inglés: nombres antes de «:» al empezar una línea, nombres tras *Lord*, *Captain*, *Mr.*… y nombres propios en mayúscula a mitad de frase.
- La traducción en dos pasos no tiene sentido si el juego ya está en inglés, así que se omite.

Muchos juegos en inglés usan fuentes pixeladas o decorativas. Si el OCR falla, prueba **Ajustes… → OCR** (más escala, escala de grises) o el modelo **RapidOCR preciso** (más lento: ver [Motor OCR](#motor-ocr)).

En juegos con animación (personajes, partículas o un fondo en movimiento) la región nunca deja de cambiar. En vez de esperar a que se detenga, se lee como mucho cada segundo (**Ajustes… → Rendimiento → Si la imagen no deja de cambiar, leer cada**). Para que vaya más rápido y gaste menos CPU, selecciona solo el cuadro de diálogo, no toda la pantalla del juego.

### Glosarios

Un glosario fija cómo se traducen los nombres y términos de un juego: que 「桜」 sea siempre *Sakura* y no «cerezo», o que 「先輩」 quede como *senpai*. Crea uno por juego y elige el activo en la ventana principal (**Glosario**).

- **Editar…** (o **Glosarios…** en la bandeja) abre la lista de términos: original, traducción y una nota opcional («protagonista», «ciudad») que ayuda al LLM.
- En el **Historial**, selecciona una frase y pulsa **Añadir al glosario…**: el término llega prerrellenado; recórtalo para dejar solo el nombre.
- **Sugerencias…** propone términos sacados del historial: nombres antes de さん, くん, 様…, nombres que aparecen solos como hablante y palabras en katakana repetidas (en inglés, las reglas de [Idioma del juego](#idioma-del-juego)). Cada una muestra una frase de ejemplo con su traducción para que elijas la forma correcta. Lo que no te sirva, márcalo con **Ignorar** y no volverá a salir en ese glosario.
- **Importar de VNDB…** busca el juego en [VNDB](https://vndb.org) por su título (romaji, inglés o japonés) y trae los nombres de sus personajes: nombre completo, apellido, nombre y alias. Marca los que quieras, elige el glosario (por defecto, uno con el título del juego) y pulsa **Importar**. Los términos que ya tenías se conservan salvo que marques **Sobrescribir**. Después puedes exportarlo a CSV como cualquier otro glosario. Necesita conexión a internet; solo se envía el texto de búsqueda. Datos de VNDB bajo licencia [ODbL](https://opendatacommons.org/licenses/odbl/1-0/).
- **Importar CSV…** / **Exportar CSV…**: columnas `original`, `traduccion`, `nota` (la cabecera es opcional). Desde Excel, guarda como *CSV UTF-8*.

Cómo lo usa cada motor: el **LLM** recibe los términos de la frase en sus instrucciones; **DeepL** y **Google** los mantienen sin traducir dentro de la frase; **NLLB** los sustituye en el texto original (funciona bien con nombres propios). Al editar el glosario, lo que hay en pantalla se vuelve a traducir.

### Motor OCR

En la bandeja, **Motor OCR** permite elegir:

| Opción | Cuándo usarla |
|---|---|
| RapidOCR rápido (PP-OCRv6 small) | Por defecto. Incluido en el paquete, lee texto horizontal y vertical. |
| RapidOCR preciso (PP-OCRv6 medium) | Fuentes pequeñas o muy estilizadas. Se descarga la primera vez (unos 140 MB) en `%LOCALAPPDATA%\overlay-translator\models`. En CPU es unas 20 veces más lento que el rápido (varios segundos por lectura en una región grande): úsalo con una región pequeña o con DirectML. |
| Windows OCR | Equipos muy modestos. No lee texto vertical. |

Para juegos en japonés, Windows OCR necesita el paquete de reconocimiento japonés. Para instalarlo, abre PowerShell **como administrador**:

```powershell
Add-WindowsCapability -Online -Name "Language.OCR~~~ja-JP~0.0.1.0"
```

La opción **Filtrar furigana** quita la lectura en kana que aparece sobre los kanji para que no se mezcle con el texto principal.

En el modo **Sobre el texto original**, **Copiar colores del texto original** (en *Modo de visualización*) pinta cada bloque con el color de letra y de fondo del juego, de modo que el nombre de un personaje conserva su color y el texto se integra en la caja de diálogo.

### Traducción

En la bandeja, **Traducción** elige el motor. Mientras llega la traducción, el overlay muestra el texto original reconocido.

| Motor | Qué necesita | Notas |
|---|---|---|
| DeepL (recomendado) | Clave de la [API de DeepL](https://www.deepl.com/pro-api) | El plan Free da 500 000 caracteres al mes. Usa los diálogos anteriores como contexto. |
| Google Translate | Clave de [Cloud Translation](https://cloud.google.com/translate) | De pago por carácter tras el crédito gratuito. |
| LLM | Un servidor compatible con OpenAI y un modelo | OpenAI necesita clave; Ollama y LM Studio funcionan en local sin clave. |
| NLLB local | Nada (descarga unos 630 MB la primera vez) | Sin conexión, en CPU con 2 hilos. Licencia del modelo CC-BY-NC 4.0: solo uso no comercial. |
| Desactivada | — | Muestra solo el texto original. |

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

#### Traducción en dos pasos

Muchos motores traducen japonés → inglés mucho mejor que japonés → español, y casi cualquiera hace bien inglés → español. En **Configurar traducción…**, marca **Pasar por el inglés** y elige el motor del primer paso. El motor principal traduce entonces del inglés al idioma de destino. Por ejemplo, un LLM (o DeepL) para el japonés y Google o NLLB para el español.

- El inglés intermedio aparece en el **Historial** (columna *Intermedia*) y también se puede buscar.
- El glosario se respeta en los dos pasos.
- El inglés se guarda en la caché, así que cambiar el segundo motor no repite el primero.
- Cada frase nueva espera a los dos motores, uno detrás de otro, y gasta cuota en ambos si son de pago. Las frases repetidas salen de la caché al instante.
- NLLB no se puede usar en los dos pasos, porque cargaría el modelo dos veces.

Las traducciones se guardan en una caché en memoria y en disco: un texto repetido se muestra al instante, también tras reiniciar la aplicación, y no gasta cuota. La caché, el historial y los glosarios están en `%LOCALAPPDATA%\overlay-translator\data.sqlite3`; para borrar la caché usa **Ajustes… → Rendimiento**.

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

### Compilar el ejecutable

Requiere Windows y [Inno Setup 6](https://jrsoftware.org/isinfo.php) para el instalador:

```powershell
winget install JRSoftware.InnoSetup
uv sync --group build
uv run --group build python scripts/build.py                    # ejecutable, ZIP e instalador en dist\
uv run --group build python scripts/build.py --skip-installer   # solo ejecutable y ZIP
uv run --group build python scripts/build.py --test-installer   # además instala, prueba y desinstala
```

El script ejecuta una prueba de humo dentro del binario (`OverlayTranslator.exe --smoke-test informe.json`) que comprueba OCR, Qt, TLS y keyring. Al publicar una release en GitHub, el workflow [`release.yml`](.github/workflows/release.yml) hace lo mismo y adjunta los archivos. Detalles en [ADR-0007](docs/adr/0007-empaquetado.md).

## Estructura del repositorio

```
src/overlay_translator/
├── core/          # captura, detección de cambios, base local, historial y glosarios
├── ocr/           # motores OCR y preprocesamiento
├── translators/   # motores de traducción y caché
├── ui/            # overlay, selector de región, ajustes, bandeja
├── utils/         # logging, tiempos, Win32
└── config/        # configuración tipada y rutas (normal o portable)
packaging/         # spec de PyInstaller e instalador de Inno Setup
scripts/           # compilación y notas de versión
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
| `0.5.0` | Módulo 4: traducción asíncrona con caché | ✅ |
| `0.6.0` | Integración del pipeline, hotkeys, historial y ajustes | ✅ |
| `1.0.0` | Módulo 5: ejecutable `.exe` e instalador | ✅ |
| `1.1.0` | Ventana principal y toda la interfaz excluida del OCR | ✅ |
| `1.2.0` | Glosarios por juego (manual, historial, CSV, sugerencias y VNDB) y traducción en dos pasos | ✅ |
| `1.3.0` | Juegos en inglés (OCR, sugerencias y reglas por idioma) y lectura en juegos con animación | ✅ |

## Licencia

Código bajo licencia [MIT](LICENSE). Los modelos de IA se descargan por separado y conservan su propia licencia; por ejemplo, NLLB-200 es CC-BY-NC 4.0 (solo uso no comercial).
