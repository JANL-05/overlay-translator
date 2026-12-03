# ADR-0004: Motor OCR y preprocesamiento

- **Estado:** aceptado
- **Fecha:** 2026-12-02

## Contexto

El idioma principal es el japonés, con cuatro tipos de texto: diálogos horizontales, menús, texto vertical y texto con furigana. El OCR corre al mismo tiempo que el juego, así que debe usar poca CPU y no depender de la GPU.

## Decisión

1. **Motor por defecto: RapidOCR con PP-OCRv6 sobre ONNX Runtime en CPU.**
   - El modelo `small` viene dentro del paquete `rapidocr`: funciona sin descargas ni conexión.
   - Lee texto vertical de forma nativa, cosa que Windows OCR no hace.
   - ONNX Runtime evita instalar PyTorch o PaddlePaddle (cientos de MB menos en el ejecutable final).
   - `medium` es opcional y se descarga en la carpeta de datos del usuario, con verificación SHA256. Los modelos nunca se guardan en el repositorio.
2. **Detección con `limit_type="max"` y `limit_side_len=960`.** Con el valor por defecto (`min`, 736) una región ancha de diálogo se amplía antes de detectar. Medido aquí, la opción elegida es entre 10 y 20 veces más rápida sin perder texto en las pruebas.
3. **Hilos fijos: 2 intra-op y 1 inter-op.** Deja núcleos libres al juego. DirectML queda como opción para quien instale `onnxruntime-directml`; si no está, RapidOCR vuelve a CPU con un aviso.
4. **Clasificador de orientación desactivado** (`use_cls=False`). El texto de un juego no viene girado 180° y el clasificador añade latencia en cada línea.
5. **Windows OCR como alternativa ligera**, cargado con las proyecciones `winrt` solo en Windows. Necesita el paquete de idioma; si falta, la aplicación lo indica en el diagnóstico en vez de fallar.
6. **Preprocesamiento desactivado por defecto.** PP-OCRv6 está entrenado con imágenes en color y lee mejor el frame original. El escalado y la binarización se ofrecen para casos concretos (texto diminuto o fondos muy ruidosos).
7. **Posprocesado propio e independiente del motor:**
   - Normalización NFKC y eliminación de espacios entre caracteres japoneses.
   - Filtro de furigana: una línea solo en kana, mucho más fina que la línea base (≤ 0,7) y pegada encima (horizontal) o a la derecha (vertical).
   - Agrupación en bloques con union-find y orden de lectura por bandas, estable ante cambios de un píxel.
   - Columnas verticales leídas de derecha a izquierda.
8. **Nombre de quien habla separado del diálogo.** En las novelas visuales el nombre va justo encima del texto con la misma letra, así que la proximidad no basta para separarlos. Dos líneas apiladas no se unen si:
   - la segunda abre comillas (「, 『, （, 【…), porque empieza una frase nueva;
   - la primera es una etiqueta (`【村長】`, `村長：`);
   - la primera es corta (8 caracteres como mucho), sin puntuación de frase y mide menos de la mitad que la segunda. En un párrafo que salta de línea, las líneas anteriores van llenas; solo la última puede ser corta.
9. **Colores del original estimados de la captura.** El fondo es la mediana del borde de la caja (ampliada 3 px). La letra, el grupo (k-medias, k=2) de píxeles alejados del fondo que menos toca el fondo: así, con letra contorneada se toma el relleno y no el contorno. Si el contraste WCAG queda por debajo de 2, se usan los colores configurados. Cuesta entre 2 y 10 ms por bloque.
10. **Publicar solo cuando cambia el texto.** El `OcrWorker` compara región y texto con el último resultado, de modo que la traducción del módulo 4 no se repite con cada frame.

## Consecuencias

- Latencia medida en un entorno de 2 núcleos: unos 220–260 ms para un diálogo de 1920x300 y entre 50 y 140 ms para regiones pequeñas. En un PC de escritorio debería ser menor.
- La descarga de `medium` y Windows OCR no se pueden probar en CI; quedan cubiertos por pruebas `hardware` y por la prueba manual de cada versión.
- Tesseract queda descartado por ahora: su japonés vertical es pobre y exige un instalador aparte.
