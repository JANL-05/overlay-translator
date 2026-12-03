# Benchmarks

Mediciones de rendimiento por módulo. Cada tabla indica el comando con el que se generó para poder repetirla.

## Módulo 1: captura de pantalla

- **Fecha:** 2026-12-02
- **Equipo:** PC de desarrollo, Windows 11, monitor principal de 1920x1200
- **Condiciones:** vídeo reproduciéndose en el monitor principal para generar fotogramas nuevos; objetivo de 60 FPS durante 5 s por backend
- **Comando:** `uv run python scripts/benchmark_capture.py [--region ...]`

### Pantalla completa (1920x1200)

| Backend | grab p50 | grab p95 | grab p99 | FPS real | Fotogramas nuevos | Detector p50 | CPU (1 núcleo) |
|---|---|---|---|---|---|---|---|
| dxgi | 4.43 ms | 7.16 ms | 11.36 ms | 59.7 | 98 % | 2.93 ms | 29.6 % |
| winrt | 4.44 ms | 7.43 ms | 8.63 ms | 60.0 | 100 % | 2.80 ms | 24.7 % |
| mss | 18.51 ms | 24.79 ms | 29.46 ms | 45.0 | 100 % | 2.87 ms | 42.5 % |

### Región de diálogo (1920x300 en (0, 780))

| Backend | grab p50 | grab p95 | grab p99 | FPS real | Fotogramas nuevos | Detector p50 | CPU (1 núcleo) |
|---|---|---|---|---|---|---|---|
| dxgi | 1.96 ms | 3.79 ms | 4.82 ms | 60.0 | 90 % | 0.51 ms | 4.7 % |
| winrt | 2.31 ms | 5.09 ms | 8.05 ms | 60.0 | 99 % | 0.92 ms | 7.8 % |
| mss | 9.04 ms | 12.56 ms | 13.71 ms | 60.0 | 100 % | 0.59 ms | 11.6 % |

### Conclusiones

1. **DXGI se confirma como backend por defecto.** En una región de diálogo, el p99 (4.82 ms) queda dentro del objetivo de ≤ 5 ms y el consumo es de solo el 4.7 % de un núcleo a 60 FPS.
2. **El coste escala con el área.** Capturar la pantalla completa cuesta unas 6 veces más CPU que una región de diálogo. El modo recomendado es seleccionar la región; la pantalla completa debería usar un ritmo menor (10–15 FPS).
3. **WGC es una alternativa válida** con latencias similares a DXGI y menor variabilidad en pantalla completa (p99 de 8.63 ms frente a 11.36 ms).
4. **mss solo como respaldo:** 4 veces más lento y no llega a 60 FPS en pantalla completa.
5. **El detector de cambios** cuesta 0.5 ms en una región de diálogo y 2.9 ms en pantalla completa. Con regiones grandes conviene un `sample_step` mayor.

## Módulo 3: OCR

Medido con RapidOCR (PP-OCRv6 small, CPU, 2 hilos) sobre las imágenes de `tests/fixtures/ocr`, en el entorno de desarrollo (2 núcleos virtuales, sin GPU). Son valores orientativos: repítelos en tu PC con el diagnóstico del overlay (p50/p95).

| Imagen | Tamaño | Tiempo |
|---|---|---|
| Diálogo | 1920x300 | 220–260 ms |
| Menú, vertical y furigana | regiones pequeñas | 50–140 ms |

Con la detección por defecto de RapidOCR (`limit_type="min"`, 736) el diálogo tardaba entre 10 y 20 veces más; por eso se usa `limit_type="max"` con 960 (ver ADR-0004).
