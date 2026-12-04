# Arquitectura

## Principios

1. **Ningún trabajo pesado en el hilo de la UI.** Qt solo pinta; captura, OCR y traducción viven en otros hilos.
2. **Colas de tamaño 1 ("último gana").** Si una etapa se retrasa, se descartan los elementos viejos en vez de acumular latencia.
3. **No procesar lo que no cambió.** Un hash del frame reducido evita ejecutar OCR sobre pantallas idénticas.
4. **Motores intercambiables.** Captura, OCR y traducción se definen como `Protocol` tipados; la aplicación solo depende de esas interfaces.

## Capas e interfaces

```mermaid
classDiagram
    direction LR
    class CaptureBackend {
        <<Protocol>>
        +grab(region) Frame
        +close()
    }
    class OcrEngine {
        <<Protocol>>
        +recognize(image) list~TextBlock~
    }
    class Translator {
        <<ABC>>
        +name: str
        +cache_key: str
        +prepare()
        +translate(texts, context) list~str~
        +aclose()
    }
    class Pipeline {
        -capture: CaptureBackend
        -ocr: OcrEngine
        -translator: Translator
        +start()
        +stop()
    }
    class OverlayWindow {
        +show_translations(list~Translation~)
    }
    Pipeline --> CaptureBackend
    Pipeline --> OcrEngine
    Pipeline --> Translator
    Pipeline ..> OverlayWindow : señal Qt
```

## Flujo de un frame

```mermaid
sequenceDiagram
    participant C as Hilo captura
    participant O as Hilo OCR
    participant T as Loop asyncio
    participant UI as Hilo Qt
    C->>C: grab() + hash
    alt frame sin cambios
        C->>C: descartar
    else frame nuevo
        C->>O: cola (último frame)
        O->>O: preprocesar + OCR
        O->>T: textos reconocidos
        T->>T: buscar en caché (memoria, luego SQLite)
        T->>UI: japonés + lo que ya estaba en caché
        opt faltan textos y no hay una lectura más nueva
            T->>T: traducir los que faltan (una petición)
            T->>T: guardar en caché e historial (SQLite)
            T->>UI: señal con traducciones y frases nuevas
        end
        UI->>UI: repintar overlay
    end
```

## Presupuesto de latencia (frame con cambios)

| Etapa | Objetivo |
|---|---|
| Captura | ≤ 5 ms |
| Hash / detección de cambios | < 1 ms |
| Preprocesamiento | ≤ 5 ms |
| OCR | 20–80 ms |
| Traducción | < 1 ms (caché) · ≤ 200 ms (local) · nube variable · ×2 con dos pasos |
| Render del overlay | ≤ 5 ms |
| **Total con motores locales** | **≤ 300 ms** |

## Persistencia

Una base SQLite local (`%LOCALAPPDATA%\overlay-translator\data.sqlite3`) guarda estas tablas:

| Tabla | Contenido | Límite |
|---|---|---|
| `translations` | Caché de traducciones por motor e idioma | 200 000 entradas, se descartan las menos usadas |
| `history` | Frases traducidas con hora y motor | 50 000 frases, se descartan las más antiguas |
| `glossaries`, `glossary_terms` | Glosarios por juego y sus términos | 200 caracteres por término |

Escribe solo el hilo de traducción, cada hilo con su propia conexión y en modo WAL: leer el historial desde la interfaz nunca bloquea una traducción. La caché en memoria va delante de la de disco, así que un texto frecuente no toca SQLite.

## Glosarios

`GlossaryStore` (`core/glossary.py`) guarda los glosarios en la base y publica una instantánea inmutable del activo. El hilo de traducción la lee en cada lectura, busca los términos de cada frase con una expresión regular precompilada y pasa solo esos al motor (`Translator.translate(..., terms=...)`). La clave de caché de la frase añade la huella de sus términos. Cada motor decide cómo aplicarlos: prompt (LLM), etiquetas ignoradas (DeepL, Google) o sustitución (resto). `core/term_suggestions.py` propone términos nuevos a partir del historial con expresiones regulares (hablante, tratamiento, katakana), en milisegundos y sin modelos. `core/vndb.py` consulta la API de VNDB desde un hilo *daemon* (nunca el hilo de la interfaz) y convierte los personajes de un juego en términos candidatos. Ver [ADR-0009](adr/0009-glosarios.md).

## Traducción en dos pasos

`PivotTranslator` (`translators/pivot.py`) encadena dos motores (origen → inglés → destino) y se presenta como un `Translator` más, así que el hilo de traducción no distingue entre un paso y dos. El primer paso se guarda en la caché con la clave de su motor (`bind_cache`), el glosario se aplica en el primero y se conserva en el segundo, y la versión intermedia llega al historial con `Translator.intermediate`. Ver [ADR-0010](adr/0010-traduccion-en-dos-pasos.md).

## Idioma del juego

`translation.source_language` (japonés o inglés) es el único ajuste de idioma de origen. El controlador lo pasa a la fábrica del OCR y a `OcrWorker`. RapidOCR solo cambia `Rec.lang_type` sobre el mismo modelo multilingüe; Windows OCR elige un reconocedor instalado compatible (`pick_language`). El worker desactiva furigana y texto vertical fuera del japonés. Las sugerencias de términos y el botón de VNDB también dependen del idioma. Ver [ADR-0011](adr/0011-juegos-en-ingles.md).

## Ajustes

`SettingsDialog` reúne cinco pestañas que solo leen y escriben controles. Al aceptar, la ventana valida un `AppSettings` completo y el controlador compara sección por sección:

| Cambia | Se reinicia |
|---|---|
| `overlay`, `hotkeys` | Nada (se repinta y se vuelven a registrar los atajos) |
| `translation` o una clave | Hilo de traducción |
| `ocr` | Hilos de OCR y traducción |
| `capture` | Todo el pipeline |

## Empaquetado

El ejecutable se compila con PyInstaller en modo carpeta y se distribuye como instalador de Inno Setup o como ZIP portable ([ADR-0007](adr/0007-empaquetado.md)). `config/paths.py` decide dónde vive cada archivo:

| Archivo | Instalado | Portable (`portable.txt` junto al `.exe`) |
|---|---|---|
| `settings.json`, `data.sqlite3`, `models\` | `%LOCALAPPDATA%\overlay-translator\` | `data\` |
| Registro | `%LOCALAPPDATA%\overlay-translator\Logs\` | `data\logs\` |

El aviso de nuevas versiones (`core/updates.py`) consulta GitHub en un hilo *daemon* al arrancar, como mucho una vez al día, y entrega el resultado a la interfaz con una señal Qt en cola. Solo avisa: nunca descarga.

## Interfaz

`MainWindow` y `TrayMenu` emiten las mismas señales y el controlador las conecta con el mismo código, así que la ventana y el menú de la bandeja no pueden divergir. Un filtro de eventos instalado en `QApplication` (`CaptureExclusionFilter`) excluye de la captura cada ventana de nivel superior en cuanto se muestra; ninguna ventana nueva depende de acordarse de hacerlo. La segunda ejecución de la aplicación se conecta a un `QLocalServer` de la primera, que muestra su ventana ([ADR-0008](adr/0008-ventana-principal.md)).

## Decisiones

Las decisiones de arquitectura se registran en [`docs/adr/`](adr/).
