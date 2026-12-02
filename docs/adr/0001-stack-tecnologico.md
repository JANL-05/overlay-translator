# ADR-0001: Stack tecnológico

- **Estado:** aceptado
- **Fecha:** 2026-12-02

## Contexto

La aplicación debe capturar la pantalla, reconocer texto (principalmente japonés), traducirlo y superponerlo en tiempo real sin restar rendimiento perceptible al juego. Los motores de OCR y traducción deben poder intercambiarse, e incluir opciones locales offline.

## Decisión

| Capa | Elección |
|---|---|
| Lenguaje | Python 3.12 (fijado con `.python-version`; uv lo instala aislado) |
| UI y overlay | PySide6 (Qt 6) con flags Win32 para click-through |
| Captura | Windows Graphics Capture / DXGI, con `mss` como respaldo |
| OCR | RapidOCR (PP-OCR japonés en ONNX Runtime) por defecto; Windows OCR y Tesseract como alternativas |
| Traducción | CTranslate2 (NLLB-200 / OPUS-MT, int8) local; DeepL y OpenAI en la nube |
| Herramientas | uv, Ruff, mypy estricto, pytest, pre-commit, GitHub Actions |
| Empaquetado | Nuitka (PyInstaller como alternativa) + Inno Setup |

## Alternativas consideradas

- **C# / .NET 8:** overlays nativos excelentes y Windows OCR integrado, pero ecosistema de OCR y traducción local mucho más pobre.
- **Rust + Tauri:** máximo rendimiento y binarios pequeños, pero overlays transparentes click-through poco fiables sobre WebView2 y bindings de IA inmaduros.

## Consecuencias

- El cálculo pesado ocurre en código nativo que libera el GIL (ONNX Runtime, CTranslate2, OpenCV), así que Python solo orquesta y la penalización de rendimiento es pequeña.
- **Python 3.12 en lugar de 3.15:** varias dependencias nativas publican wheels para Windows con meses de retraso respecto a cada versión de Python. Se reevaluará cuando todo el stack tenga wheels para versiones más nuevas.
- El ejecutable será grande (150–400 MB). Los modelos se descargan en el primer arranque y no se incluyen en el repositorio ni en el `.exe`, lo que también evita redistribuir modelos con licencias no comerciales como NLLB.
- Windows es la plataforma principal; Linux (X11) queda como secundaria y Wayland fuera de alcance.
