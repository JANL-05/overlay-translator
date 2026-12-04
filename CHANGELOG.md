# Changelog

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto usa [Versionado Semántico](https://semver.org/lang/es/).

## [Unreleased]

## [1.3.0] - 2026-12-04

### Added

- **Juegos en inglés**: nuevo selector *Idioma del juego* (japonés o inglés) en la ventana principal y en Configurar traducción….
  - RapidOCR lee el inglés con el mismo modelo incluido: no se descarga nada.
  - Windows OCR usa cualquier reconocedor de alfabeto latino instalado (un Windows en español no necesita instalar nada).
  - Las sugerencias de términos tienen reglas para inglés: hablantes («Elder: …»), nombres tras tratamientos (*Lord*, *Captain*, *Mr.*) y nombres propios en mayúscula.
  - En inglés no se aplican el filtro de furigana ni la detección de texto vertical, y la importación desde VNDB se desactiva.
- ADR-0011.
- El diagnóstico en pantalla muestra cuántas capturas se enviaron al OCR y cuántas sin estabilizarse.

### Changed

- El modelo «RapidOCR preciso» avisa en su nombre de que es lento en CPU.

### Fixed

- En juegos con animación el texto tardaba mucho en aparecer, o no aparecía: la región no se estabilizaba nunca y la captura no enviaba nada al OCR. Ahora se lee igualmente pasado un tiempo máximo (**Ajustes… → Rendimiento**, 1 s por defecto).

## [1.2.0] - 2026-12-03

### Added

- **Glosarios por juego**: términos (nombres, lugares, tratamientos) que se traducen siempre igual.
  - Ventana *Glosarios* (ventana principal → Glosario → Editar…, o la bandeja): crear, renombrar y eliminar glosarios; añadir, editar, quitar y buscar términos con una nota opcional.
  - Selector del glosario activo en la ventana principal.
  - **Añadir al glosario…** en el historial, prerrellenado con la fila elegida.
  - Importar y exportar CSV (UTF-8, separador `,` `;` o tabulador, compatible con Excel).
  - Cada motor aplica los términos a su manera: el LLM los recibe en el prompt, DeepL y Google los protegen con etiquetas que no traducen y NLLB los sustituye en el texto.
  - Editar un término retraduce lo que hay en pantalla y solo invalida en la caché las frases que lo contienen.
- **Sugerencias de términos** (Glosarios → Sugerencias…): candidatos sacados de las últimas 5000 frases del historial.
  - Detecta nombres antes de さん, くん, 様, 先輩…, nombres que aparecen solos como hablante (【アリス】, アリス「…」) y palabras en katakana repetidas.
  - Cada sugerencia muestra cuántas frases la contienen y un ejemplo con su traducción, que también aparece en el diálogo al añadirla.
  - **Ignorar** descarta una sugerencia para ese glosario; **Restaurar ignoradas** las recupera.
- **Importar de VNDB** (Glosarios → Importar de VNDB…): busca el juego en [VNDB](https://vndb.org) y descarga los nombres de sus personajes sin pasar por un CSV.
  - Genera el nombre completo, el apellido y el nombre por separado, y los alias en japonés (desmarcados, para revisarlos).
  - Vista previa con casillas antes de importar; opción de orden occidental (*Tomoya Okazaki*).
  - Crea el glosario con el título del juego, lo activa y no sobrescribe los términos que ya tenías salvo que lo pidas.
  - Datos de VNDB bajo licencia ODbL; solo se envía el texto de búsqueda.
- **Traducción en dos pasos** (Configurar traducción… → *Pasar por el inglés*): un motor traduce del japonés al inglés y el principal, del inglés al idioma de destino.
  - Por ejemplo, un LLM para el japonés y DeepL o Google para el español.
  - El inglés se guarda en la caché (cambiar el segundo motor no repite el primero) y en el historial, que muestra la columna *Intermedia* y permite buscar en ella.
  - El glosario se respeta en los dos pasos.
- ADR-0009 y ADR-0010.

### Changed

- La base de datos local pasa al esquema 3 (glosarios y traducción intermedia en el historial). La actualización es automática y conserva la caché y el historial.

## [1.1.0] - 2026-12-03

### Added

- **Ventana principal** al abrir la aplicación, con todas las opciones del menú de la bandeja: estado y región, seleccionar región, mostrar overlay, modo de visualización, motor OCR, traducción, furigana, colores, diagnóstico, historial, ajustes, aviso de nueva versión y salir. Bandeja y ventana se mantienen sincronizadas.
- Cerrar la ventana la deja en la bandeja (con un aviso la primera vez); **Salir** cierra la aplicación.
- Abrir la aplicación cuando ya está en marcha muestra la ventana existente en lugar de un aviso.
- `--minimized`: arranca solo en la bandeja. El acceso directo de *Iniciar con Windows* lo usa.
- ADR-0008.

### Changed

- **Todas las ventanas de la aplicación quedan fuera de la captura** (ventana principal, ajustes, avisos, menú de la bandeja), no solo el overlay y el historial: el OCR nunca lee ni traduce la propia interfaz.
- Un clic en el icono de la bandeja abre la ventana principal (antes empezaba a seleccionar la región; eso sigue en el botón y en `Ctrl+Alt+R`).
- Al pulsar **Seleccionar región**, la ventana principal se minimiza para dejar ver el juego.

## [1.0.0] - 2026-12-03

### Added

- **Ejecutable para Windows** compilado con PyInstaller en modo carpeta, en dos formatos:
  - **Instalador** por usuario, sin permisos de administrador. Ofrece acceso directo en el escritorio y arranque con Windows; al desinstalar pregunta si borrar los datos.
  - **ZIP portable**, que guarda todo en `data\` junto al ejecutable.
- `SHA256SUMS.txt` en cada release para comprobar las descargas.
- **Aviso de nuevas versiones**: al arrancar, como mucho una vez al día, consulta las releases de GitHub y avisa en la bandeja. Nunca descarga nada. Se desactiva en **Ajustes… → Rendimiento**.
- Registro rotativo en `%LOCALAPPDATA%\overlay-translator\Logs\`; las excepciones no capturadas, también las de los hilos, quedan registradas.
- `--smoke-test INFORME`: prueba de humo del ejecutable (ajustes, base de datos, Qt, OCR, CTranslate2, TLS, keyring).
- Una segunda ejecución avisa de que la aplicación ya está abierta en lugar de duplicar atajos.
- Icono de la aplicación en todos los tamaños de Windows (16–256 px).
- `scripts/build.py` y workflow `release.yml`: compilan, prueban (también instalando en silencio) y adjuntan los archivos a la release.
- ADR-0007.

### Fixed

- La documentación decía que `settings.json` estaba en `%APPDATA%`; siempre ha estado en `%LOCALAPPDATA%\overlay-translator\`.

## [0.6.0] - 2026-12-03

### Added

- **Historial de diálogos** en una ventana aparte (bandeja → **Historial** o `Ctrl+Alt+H`): búsqueda sin distinguir mayúsculas (también con tildes: «Héroe» = «héroe»), copiar al portapapeles (`Ctrl+C`), exportar a `.txt`, borrar con confirmación y opción «Siempre encima». Se guarda entre sesiones (50 000 frases como máximo) y no se repiten frases que siguen en pantalla.
- **Caché de traducciones persistente**: además de la caché en memoria, las traducciones se guardan en disco (hasta 200 000, se descartan las menos usadas). Un diálogo ya visto se muestra traducido al instante también tras reiniciar, sin gastar cuota.
- Base de datos SQLite local en `%LOCALAPPDATA%\overlay-translator\data.sqlite3` (modo WAL). Si no se puede abrir, la aplicación sigue con una base en memoria y lo avisa.
- **Ventana de ajustes** (bandeja → **Ajustes…**) con cinco pestañas que se validan juntas al aceptar:
  - **Visualización**: modo, fuente, tamaño y tamaño mínimo, colores, opacidad del fondo, márgenes, esquinas y vista previa en vivo.
  - **Traducción**: motor, idioma, contexto, claves de API y servidor LLM.
  - **OCR**: motor, dispositivo, confianza mínima, furigana y preprocesamiento.
  - **Atajos**: los cuatro atajos globales, con restablecer valores por defecto.
  - **Rendimiento**: método de captura, fps, espera de estabilización, hilos de OCR y NLLB, tamaño de la caché, tiempo máximo por petición y botón para borrar la caché.
- Atajo `Ctrl+Alt+H` para mostrar el historial (`hotkeys.show_history`).
- ADR-0006.

### Changed

- Al aceptar los ajustes solo se reinicia la etapa del pipeline que cambia: un cambio de estilo no detiene nada, uno de traducción no corta la captura ni el OCR.
- **Configurar traducción…** abre la pestaña Traducción de la nueva ventana.

### Removed

- Diálogos sueltos **Configurar atajos…** y **Configurar traducción…**, sustituidos por la ventana de ajustes.

## [0.5.0] - 2026-12-02

### Added

- Traducción en tiempo real con cuatro motores intercambiables desde la bandeja (**Traducción**):
  - **DeepL** (API Free y Pro; la clave que termina en `:fx` usa el plan gratuito). Envía los bloques anteriores como contexto.
  - **Google Translate** (Cloud Translation v2).
  - **LLM compatible con OpenAI**: OpenAI, Ollama o LM Studio, con modelo elegido por el usuario.
  - **NLLB-200 local** (600M, CTranslate2 int8): sin conexión tras descargar unos 630 MB la primera vez, en una revisión fijada y con huellas verificadas.
- El overlay muestra primero el japonés reconocido y lo sustituye por la traducción en cuanto llega.
- Hilo `TranslationWorker` con bucle `asyncio`: traduce todos los bloques de la pantalla en una sola petición, sin textos repetidos, y descarta los resultados que ya quedaron viejos.
- Caché LRU en memoria (5000 entradas por defecto): un diálogo repetido aparece traducido al instante y no gasta cuota.
- Diálogo **Configurar traducción…** con idioma de destino, líneas de contexto, claves de API y servidor LLM.
- Las claves se guardan en el Administrador de credenciales de Windows (`keyring`) o se leen de las variables `OVERLAY_TRANSLATOR_{DEEPL,GOOGLE,LLM}_KEY`; nunca en `settings.json`.
- Diagnóstico de traducción: motor, textos traducidos, aciertos de caché, latencia p50, errores y progreso de descarga del modelo.
- Sección `translation` en la configuración y ADR-0005.

### Fixed

- El menú de la bandeja marca ahora el motor OCR y el filtro de furigana guardados al arrancar.

## [0.4.0] - 2026-12-02

### Added

- Reconocimiento de texto japonés con RapidOCR y modelos PP-OCRv6: `small` incluido en el paquete (por defecto) y `medium` descargado bajo demanda, con verificación SHA256.
- Motor alternativo Windows OCR (requiere el paquete de idioma japonés de Windows).
- Lectura de diálogos horizontales, menús, texto vertical (columnas de derecha a izquierda) y filtro de furigana desactivable.
- Agrupación de líneas en bloques y orden de lectura estable aunque las cajas se muevan algún píxel.
- Preprocesamiento opcional (escalado, escala de grises, binarización Otsu o adaptativa), desactivado por defecto.
- Hilo `OcrWorker` que solo publica cuando cambia el texto, con estadísticas de latencia (p50/p95) en el diagnóstico.
- Submenú **Motor OCR** en la bandeja y sección `ocr` en la configuración.
- El nombre de quien habla en una novela visual se reconoce como un bloque aparte del diálogo (también etiquetas como `【村長】` o `村長：` y frases que abren comillas).
- Opción **Copiar colores del texto original** (activada por defecto): en el modo sobre el texto, cada bloque usa el color de letra y de fondo del original, estimados de la captura.
- ADR-0004 sobre la elección del motor OCR.

### Changed

- El overlay muestra ahora el texto japonés reconocido, a la espera del módulo de traducción.
- `FrameBridge` se sustituye por `SlotBridge`, genérico para cualquier etapa del pipeline.

### Fixed

- En el modo «Sobre el texto original», los bloques cercanos (como el nombre de quien habla y el diálogo en una novela visual) ya no se superponen: los bloques estrechos se ensanchan en vez de partirse en líneas y, si aun así chocan, se separan. El margen interior se adapta al tamaño del texto para que la letra no quede diminuta.

## [0.3.0] - 2026-12-02

### Added

- Overlay transparente, *click-through*, siempre encima y excluido de la captura de pantalla.
- Dos modos de visualización configurables: subtítulo (debajo o encima de la región) y sobre el texto original.
- Selector de región por arrastre, con soporte multimonitor y escalado DPI.
- Atajos globales configurables (`Ctrl+Alt+R`, `Ctrl+Alt+T` y `Ctrl+Alt+Q` por defecto) mediante `RegisterHotKey`, con un diálogo para cambiarlos.
- Icono en la bandeja del sistema con el menú principal y diagnóstico de captura en el overlay.
- Configuración persistente en JSON validada con pydantic (`%APPDATA%\overlay-translator\settings.json`).
- Opciones `--settings` y `--capture-backend` en la línea de comandos.
- ADR-0003 sobre el overlay y los atajos.

### Changed

- `overlay-translator` abre ahora la aplicación gráfica en lugar de solo registrar la versión.
- Con el backend `auto`, las regiones fuera del monitor principal usan `mss`.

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

[Unreleased]: https://github.com/JANL-05/overlay-translator/compare/v1.3.0...HEAD
[1.3.0]: https://github.com/JANL-05/overlay-translator/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/JANL-05/overlay-translator/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/JANL-05/overlay-translator/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/JANL-05/overlay-translator/compare/v0.6.0...v1.0.0
[0.6.0]: https://github.com/JANL-05/overlay-translator/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/JANL-05/overlay-translator/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/JANL-05/overlay-translator/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/JANL-05/overlay-translator/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/JANL-05/overlay-translator/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/JANL-05/overlay-translator/releases/tag/v0.1.0
