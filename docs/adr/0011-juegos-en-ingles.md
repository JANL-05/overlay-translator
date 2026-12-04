# ADR-0011: Juegos en inglés

- **Estado:** aceptado
- **Fecha:** 2026-12-03

## Contexto

Muchos juegos sin traducción al español están en inglés. La traducción ya admitía el inglés como origen (todos los motores lo soportan), pero el resto de la aplicación suponía japonés: el OCR cargaba el reconocedor japonés, Windows OCR exigía el paquete japonés y las reglas de furigana, texto vertical, sugerencias e importación desde VNDB solo tienen sentido en japonés.

## Decisión

1. **Un único ajuste, el idioma del juego** (`translation.source_language`, que ya existía). Admite `ja` y `en` (`SOURCE_LANGUAGES`). Se elige en la ventana principal y en *Configurar traducción…*. El destino no puede coincidir con él: al cambiar el idioma del juego al del destino, el destino pasa a español (`TranslationSettings.with_source`).
2. **El OCR recibe el idioma del controlador**, que reinicia OCR y traducción cuando cambia. No se duplica en `OcrSettings`, para que no puedan contradecirse.
3. **RapidOCR no descarga nada para inglés.** PP-OCRv6 es un único modelo multilingüe: japonés e inglés usan el mismo archivo incluido en el paquete y solo cambia `Rec.lang_type`. Se comprobó con una imagen de prueba en inglés (`tests/fixtures/ocr/english.png`). El postprocesado ya separa con espacios las palabras latinas al unir líneas.
4. **Windows OCR elige el reconocedor instalado que mejor lee el idioma**: el del propio idioma y, para inglés, cualquiera con alfabeto latino (español, portugués, francés…). Un Windows en español no necesita instalar nada.
5. **Las reglas propias del japonés se desactivan en otros idiomas.**
   - El filtro de furigana no se aplica (además, solo afecta a líneas que son solo kana).
   - No se detecta texto vertical: en inglés, una caja alta y estrecha es una palabra corta, no una columna.
   - El botón *Importar de VNDB…* se desactiva, porque VNDB da los nombres originales en japonés.
6. **Sugerencias de términos con reglas para inglés**, también sin diccionarios:
   - hablante: «Nombre:» al empezar la línea;
   - tratamiento: el nombre tras *Lord*, *Captain*, *Mr.*…;
   - mayúscula: palabras en mayúscula que no empiezan frase, o que siguen a un artículo al empezarla («The Iron Keep» → *Iron Keep*), y siglas como *HP*.
   Se descartan las palabras que van en mayúscula por regla (*I*, días, meses).
7. **El pivote se apaga solo** cuando el juego ya está en inglés (`uses_pivot`), y la pestaña de ajustes lo avisa.

## Alternativas descartadas

- **Detectar el idioma automáticamente en cada lectura:** añade latencia y falla con textos cortos (menús de una palabra). El idioma de un juego no cambia mientras se juega.
- **Un modelo de reconocimiento específico para inglés:** PP-OCRv6 ya lo cubre con el modelo incluido. Otro modelo solo añadiría tamaño a la descarga.
- **Más idiomas de origen (chino, coreano):** el OCR los soporta, pero necesitarían sus propias reglas de sugerencias y pruebas. La lista `SOURCE_LANGUAGES` deja el camino preparado.

## Consecuencias

- Los juegos en inglés suelen usar fuentes pixeladas o decorativas. La precisión del OCR dependerá más del juego que del idioma: puede ayudar subir la escala o usar el modelo «preciso».
- La caché y el historial no cambian: las claves de caché ya incluyen el par de idiomas.
