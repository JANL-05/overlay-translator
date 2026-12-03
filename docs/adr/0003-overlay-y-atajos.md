# ADR-0003: Overlay, selector de región y atajos globales

- **Estado:** aceptado
- **Fecha:** 2026-12-02

## Contexto

La traducción debe verse encima del juego sin robarle el foco, sin bloquear los clics y sin volver a entrar en la captura. El usuario necesita elegir la zona que se traduce y controlar la aplicación sin salir del juego.

## Decisión

1. **Una sola ventana Qt sin marco, translúcida y `WindowTransparentForInput`.** Se reafirma con Win32:
   - `WS_EX_TRANSPARENT | WS_EX_LAYERED` para que los clics pasen al juego.
   - `WS_EX_NOACTIVATE` para que no robe el foco.
   - `WS_EX_TOOLWINDOW` para que no aparezca en Alt+Tab.

   Se pinta con `QPainter` (sin widgets hijos), así que cada actualización es un único repintado.
2. **`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`**, que excluye el overlay de toda captura. Sin esto, cada traducción pintada cambiaría la imagen capturada, el OCR leería nuestro propio texto y se formaría un bucle. Requiere Windows 10 2004 o posterior.
3. **Reafirmar `HWND_TOPMOST` cada segundo** sin activar la ventana. Algunos juegos *borderless* se colocan encima al recuperar el foco.
4. **Dos modos de visualización configurables**, según la elección del usuario:
   - **Subtítulo** (por defecto): un panel del ancho de la región, debajo o encima de ella. Si no cabe en ese lado, pasa al otro.
   - **Sobre el texto original**: un bloque por cada caja de texto. La fuente se reduce hasta el mínimo configurado y después el bloque crece.

   El cálculo es una función pura y la medición del texto se inyecta, así que se prueba sin Qt.
5. **Coordenadas.** La captura trabaja en píxeles físicos y Qt en lógicos. La conversión se hace con la escala de cada monitor (`ScreenMapper`). El selector abre una ventana por monitor para que cada una use su propio factor.
6. **Atajos globales con `RegisterHotKey`**, sin hooks de teclado:
   - No necesita administrador.
   - No añade latencia a cada pulsación.
   - Los anti-cheat no lo marcan.

   Los atajos se guardan como texto de Qt (`Ctrl+Alt+R`), se validan con pydantic y se cambian desde un diálogo. Mientras ese diálogo está abierto, los atajos se suspenden para poder capturar la combinación nueva.
7. **Configuración en JSON** (`%APPDATA%\overlay-translator\settings.json`), validada con pydantic y escrita de forma atómica. Un archivo inválido se aparta como `.bak` y se arranca con los valores por defecto.
8. **Interfaz en la bandeja del sistema**, sin ventana principal.

## Alternativas consideradas

- **Hook de teclado (`keyboard`, `pynput`)**: permite atajos de una tecla, pero intercepta todas las pulsaciones y algunos anti-cheat lo detectan.
- **Una ventana de overlay por bloque**: más simple de colocar, pero cada ventana *layered* añade coste de composición en DWM.
- **Overlay inyectado en el juego (hook de DirectX)**: funcionaría en pantalla completa exclusiva, pero es intrusivo, frágil entre versiones y arriesga baneos.

## Consecuencias

- La pantalla completa exclusiva no es compatible: se necesita *Borderless Windowed*.
- Un atajo que ya usa otra aplicación no se puede registrar. Se notifica en la bandeja y el usuario lo cambia.
- Con el backend `auto`, una región fuera del monitor principal usa `mss`, porque dxcam solo cubre ese monitor.
