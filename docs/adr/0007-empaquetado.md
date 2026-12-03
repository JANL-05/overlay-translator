# ADR-0007: Empaquetado, instalador y aviso de nuevas versiones

- **Estado:** aceptado
- **Fecha:** 2026-12-03

## Contexto

Hasta la versión 0.6.0 la aplicación solo se podía ejecutar con `uv run` desde el repositorio. Para la 1.0.0 hace falta un ejecutable que un usuario sin Python pueda instalar, actualizar y desinstalar, y que el CI compile y pruebe antes de publicarlo. Las restricciones son:

- **Arranque rápido** y sin escribir nada en carpetas del sistema.
- **Sin redistribuir modelos con licencias restrictivas** (NLLB es CC-BY-NC). Los modelos pequeños de RapidOCR (Apache-2.0) vienen dentro del paquete `rapidocr` y sí se incluyen.
- **Sin permisos de administrador.**
- **Errores visibles:** una aplicación sin consola no puede perder las excepciones.

## Decisión

1. **PyInstaller en modo carpeta (`onedir`)**, compilado con `packaging/overlay-translator.spec` y sin UPX.
   - El modo `onefile` descomprime cientos de MB en `%TEMP%` en cada arranque. Eso tarda varios segundos y los antivirus lo marcan con más frecuencia.
   - Sin UPX porque las DLL comprimidas también disparan falsos positivos y apenas ahorran espacio frente al LZMA del instalador.
   - Se excluyen binarios que no se usan: el renderizador OpenGL por software de Qt, el módulo de vídeo FFmpeg de OpenCV, Qt PDF y las traducciones de Qt.
2. **Dos formatos de distribución:**
   - **Instalador de Inno Setup** (`packaging/installer.iss`). Se instala por usuario (`PrivilegesRequired=lowest`, en `%LOCALAPPDATA%\Programs`), sin UAC. Antes de actualizar, el instalador cierra la aplicación (mutex `overlay-translator-instance`) y borra `_internal` para no dejar DLL de la versión anterior. Al desinstalar pregunta (por defecto **No**) si borrar la configuración, el historial y los modelos.
   - **ZIP portable** con un archivo `portable.txt` junto al `.exe`. Si existe, todo (configuración, base de datos, modelos y registros) se guarda en `data\` junto al ejecutable y no en `%LOCALAPPDATA%`.
3. **Rutas centralizadas** en `config/paths.py`: un solo sitio decide si la aplicación es portable y dónde vive cada archivo.
4. **Diagnóstico en el ejecutable congelado:**
   - Registro rotativo en `%LOCALAPPDATA%\overlay-translator\Logs\overlay-translator.log` (1 MB × 3).
   - `sys.excepthook` y `threading.excepthook` dejan cualquier excepción no capturada en el registro.
   - Con `console=False`, `sys.stdout` y `sys.stderr` son `None`; se redirigen a `os.devnull` para que ninguna biblioteca falle al escribir en ellos.
5. **Prueba de humo dentro del binario:** `OverlayTranslator.exe --smoke-test informe.json` comprueba ajustes, base de datos, Qt (sin pantalla), OCR real sobre un texto japonés renderizado, CTranslate2, certificados TLS, keyring y los módulos de Windows. Detecta el fallo típico de PyInstaller: un módulo o un archivo de datos que no se incluyó y que solo falla al usarlo.
6. **Instancia única** con un mutex de Win32. Una segunda ejecución avisa y sale, en lugar de registrar los atajos dos veces.
7. **`scripts/build.py`** hace todo el proceso, igual en local que en el CI:
   - genera el icono;
   - ejecuta PyInstaller y la prueba de humo;
   - crea el ZIP y el instalador;
   - opcionalmente instala en silencio, vuelve a probar y desinstala;
   - escribe `SHA256SUMS.txt`.
   - Comprueba además que la etiqueta de la release coincide con la versión del código.
8. **GitHub Actions** (`.github/workflows/release.yml`):
   - Se compila y se prueba en `windows-latest` en cada PR hacia `main` y al publicar una release.
   - La subida a la release la hace un segundo trabajo en Linux, el único con `contents: write`. Ese trabajo no ejecuta código del proyecto y verifica las sumas antes de subir.
9. **Aviso de nuevas versiones, sin autoactualización:**
   - Al arrancar, como mucho una vez al día y desactivable, se consulta `releases/latest` de la API pública de GitHub en un hilo *daemon*, sin autenticación ni datos del usuario.
   - Si hay una versión más nueva aparece una notificación y una entrada en la bandeja que abren la página de la release.
   - La URL se construye a partir de la etiqueta y no se toma de la respuesta, así que solo puede abrir páginas de este repositorio.

## Alternativas descartadas

- **Nuitka:** compila a C y arranca algo más rápido, pero cada compilación tarda decenas de minutos con estas dependencias (onnxruntime, OpenCV, PySide6). Además, su soporte de los *plugins* de Qt y de onnxruntime es menos maduro.
- **PyInstaller `onefile`:** arranque lento y más falsos positivos de antivirus (véase el punto 1).
- **MSI (WiX):** más complejo de mantener. Para instalar por usuario sin UAC, Inno Setup es más sencillo.
- **Autoactualización (descargar e instalar sola):** sin firma de código no hay forma de verificar que el instalador descargado es legítimo más allá de HTTPS. Avisar y dejar que el usuario descargue es más honesto y seguro.
- **Incluir NLLB en el instalador:** lo impide su licencia (CC-BY-NC) y además multiplicaría el tamaño. Se sigue descargando bajo demanda con revisión fijada y hashes.

## Consecuencias

- El programa ocupa unos cientos de MB. En una compilación de prueba en Linux, la mayor parte eran OpenCV (~170 MB), las bibliotecas de CTranslate2 (~83 MB), PySide6 (~100 MB), onnxruntime (~35 MB) y RapidOCR (~31 MB). En Windows el reparto cambia, y el instalador con LZMA2 es bastante más pequeño.
- **Sin firma de código**, Windows SmartScreen avisa la primera vez («Windows protegió su PC» → **Más información** → **Ejecutar de todas formas**). Las sumas SHA-256 de cada release permiten comprobar la descarga. Firmar requiere un certificado de pago y queda fuera de la 1.0.0.
- Compilar en local requiere Windows e Inno Setup 6 (`winget install JRSoftware.InnoSetup`).
- La versión se define en un solo sitio (`overlay_translator.__version__`), y el instalador, la información de versión del `.exe` y los nombres de los archivos la leen de ahí.
