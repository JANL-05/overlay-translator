# ADR-0010: Traducción en dos pasos a través del inglés

- **Estado:** aceptado
- **Fecha:** 2026-12-03

## Contexto

La calidad de los motores no es la misma en todos los pares de idiomas. Casi todo el texto paralelo japonés que existe está emparejado con inglés, así que muchos motores (sobre todo los LLM locales pequeños) traducen japonés → inglés mucho mejor que japonés → español. Al mismo tiempo, inglés → español es un par que casi cualquier motor resuelve bien, incluso uno local o gratuito. Además, la comunidad de novelas visuales suele razonar en inglés: ver la versión inglesa ayuda a entender una traducción española dudosa.

## Decisión

1. **Pivote opcional** (`translation.pivot`: `enabled`, `engine`, `language="en"`). El motor del pivote traduce del origen al idioma intermedio y el motor principal, del intermedio al destino. Así, cambiar el motor en la bandeja sigue cambiando el que produce el texto final. Si el intermedio es el origen o el destino, el pivote se ignora y se traduce en un solo paso (`TranslationSettings.uses_pivot`).
2. **Motor compuesto** (`translators/pivot.py`, `PivotTranslator`). Para el resto de la aplicación es un `Translator` más, con nombre «A → B» y una clave de caché que combina las dos. El hilo de traducción, la caché de frases finales, la retraducción al cambiar el glosario y la interfaz no cambian.
3. **El primer paso se guarda en la caché con la clave de su propio motor** (y la huella de los términos del glosario). Cambiar el motor del segundo paso no repite el primero, que suele ser el caro, y el modo directo japonés → inglés aprovecha esas traducciones. El motor recibe la caché del hilo con `Translator.bind_cache`, que los demás motores ignoran.
4. **Glosario en los dos pasos.** Las traducciones del glosario ya están en el idioma final. En el primer paso se aplican como siempre (prompt, etiquetas protegidas o sustitución). En el segundo se pasan como términos que se conservan tal cual (`Sakura → Sakura`), para que el segundo motor no las vuelva a traducir.
5. **Contexto del segundo paso:** las versiones intermedias de las frases anteriores que el motor recuerda (las últimas 256). Las que no conoce se omiten en vez de mezclar idiomas en el contexto.
6. **La versión intermedia se guarda en el historial** (columna `history.pivot`; esquema 3, que se añade con `ALTER TABLE` si falta). La ventana del historial muestra la columna *Intermedia* solo si alguna fila la tiene, y se puede buscar por ella. Para no inflar la tasa de aciertos de la caché, el hilo la consulta con `TranslationCache.peek`, que no cuenta en las estadísticas.
7. **Combinaciones rechazadas o avisadas.** NLLB en los dos pasos se rechaza: cargaría dos veces un modelo de 600 MB para un resultado peor que el directo. El mismo motor en los dos pasos se permite, pero la pestaña de ajustes avisa de que gasta el doble de cuota o de tiempo.

## Alternativas descartadas

- **Lógica de dos pasos en el hilo de traducción:** obligaría a duplicar la gestión de caché, errores, cancelación y glosario por paso. El motor compuesto la reutiliza entera.
- **Idioma intermedio configurable en la interfaz:** el inglés es el único que tiene sentido en la práctica; el ajuste existe en `settings.json` para casos especiales.
- **Mostrar el inglés en el overlay:** se queda en el historial para no cargar la pantalla de juego; quien quiera verlo en vivo puede abrir el historial con *Siempre encima*.

## Consecuencias

- **Latencia:** con el pivote, una frase nueva espera a dos motores en serie. Con dos motores en la nube, esto suma unos 300–800 ms. Con un LLM local en el primer paso, la espera es la del LLM más la del segundo motor. Las frases repetidas no cambian: se sirven de la caché final.
- **Coste:** cada frase nueva consume cuota en los dos servicios si ambos son de pago.
- **Errores:** si falla el segundo paso, el resultado del primero ya queda en la caché y no se vuelve a pedir al reintentar.
