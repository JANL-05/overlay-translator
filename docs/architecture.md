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
        T->>T: buscar en caché
        T->>UI: japonés + lo que ya estaba en caché
        opt faltan textos y no hay una lectura más nueva
            T->>T: traducir los que faltan (una petición)
            T->>UI: señal con traducciones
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
| Traducción | < 1 ms (caché) · ≤ 200 ms (local) · nube variable |
| Render del overlay | ≤ 5 ms |
| **Total con motores locales** | **≤ 300 ms** |

## Decisiones

Las decisiones de arquitectura se registran en [`docs/adr/`](adr/).
