# ADR-0002: Backends de captura de pantalla

- **Estado:** aceptado
- **Fecha:** 2026-12-02

## Contexto

La captura es la primera etapa del pipeline y se ejecuta decenas de veces por segundo mientras el juego está en primer plano. Debe ser rápida, consumir poca CPU y no procesar pantallas idénticas.

## Decisión

1. **dxcam 0.3 como backend principal**, con dos modos tras una misma interfaz:
   - `dxgi` (Desktop Duplication), el modo por defecto.
   - `winrt` (Windows Graphics Capture), como alternativa.

   Ambos copian en la GPU y devuelven `None` sin coste cuando la pantalla no cambió.
2. **mss como respaldo**: es multiplataforma y no necesita GPU, pero copia por CPU en cada llamada.
3. **Interfaz `CaptureBackend`**, una clase abstracta de la que dependen el resto de los módulos; ninguno conoce las librerías concretas.
4. **Detección de cambios en dos fases**: primero un hash xxh3 de una miniatura y después una diferencia tolerante contra la última imagen aceptada.
5. **Espera de estabilización** (`settle_time_s`, 150 ms por defecto) antes de publicar un fotograma, para no lanzar el OCR por cada letra de un texto que aparece progresivamente.
   La espera tiene un límite (`max_wait_s`, 1 s por defecto, añadido en 1.3.0). En un juego con animación la región cambia en todos los fotogramas y nunca se estabiliza; sin el límite, el OCR no recibiría nada hasta que la escena se detuviera.
6. **Buzón "el último gana"** (`LatestSlot`) entre captura y OCR, en lugar de una cola.

## Alternativas consideradas

- **windows-capture** (WGC + DXGI en Rust): muy rápido, pero su API se basa en callbacks y en un hilo propio, lo que complica el control del ritmo y de la región. Además, dxcam ya ofrece WGC.
- **BetterCam / D3DShot**: derivados de dxcam con menos mantenimiento.

## Consecuencias

- Los backends de dxcam solo capturan el **monitor principal**. Las regiones de otros monitores requieren mss. Ampliarlo implica traducir las coordenadas del escritorio virtual a cada salida DXGI.
- dxcam mantiene una cámara única por monitor y modo, así que solo puede haber un backend `dxgi` activo por proceso.
- Cada backend debe usarse en el hilo que lo creó, porque GDI y COM ligan sus recursos al hilo. Por eso `CaptureWorker` recibe una fábrica en vez de una instancia.
- El proceso debe declararse *Per-Monitor DPI Aware*; de lo contrario, con escalado de Windows distinto del 100 %, las coordenadas no coinciden con los píxeles reales.
