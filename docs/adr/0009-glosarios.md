# ADR-0009: Glosarios por juego

- **Estado:** aceptado
- **Fecha:** 2026-12-03

## Contexto

Ningún motor sabe que 「桜」 es el nombre de la protagonista y no «cerezo», ni que 「先輩」 se deja como *senpai*. Sin ayuda, el mismo nombre sale de tres maneras distintas en una partida, y los títulos y lugares inventados se traducen literalmente. Entrenar un modelo propio no resuelve esto (cada juego tiene sus nombres) y cuesta mucho más que darle al motor las decisiones del usuario.

## Decisión

1. **Glosarios con nombre en la base SQLite local** (tablas `glossaries` y `glossary_terms`; esquema 2). Se crea uno por juego. Los ajustes solo guardan cuál está activo (`glossary.active`). Las tablas se crean con `IF NOT EXISTS`, así que una base de la versión 1 se actualiza sin perder la caché ni el historial.
2. **Instantánea inmutable para el hilo de traducción.** `GlossaryStore` publica un `Glossary` congelado; la interfaz crea otro al editar. El hilo lo lee en cada lectura sin bloqueos ni consultas a la base y no hace falta reiniciarlo al editar.
3. **Búsqueda con una sola expresión regular** compilada por versión del glosario, del término más largo al más corto (「桜井」 gana a 「桜」). En japonés y chino se busca la subcadena; si el término empieza o termina con letra latina se exige límite de palabra («Al» no coincide dentro de «Always»). No distingue mayúsculas.
4. **Cada motor recibe solo los términos que aparecen en el texto** y los aplica a su manera:

   | Motor | Cómo |
   |---|---|
   | LLM | Lista de términos (con nota) en el prompt de sistema. El modelo los adapta a la gramática de la frase. |
   | DeepL | Se sustituye el término por su traducción dentro de `<x>…</x>` con `tag_handling=xml` e `ignore_tags=x`. |
   | Google | Igual, con `<span translate="no">` y `format=html`. |
   | NLLB y otros | Sustitución directa en el texto original (implementación por defecto en `Translator`). |

5. **La clave de caché de cada frase incluye la huella de sus términos** (`motor|glossary:<sha256[:16]>`). Editar un término solo retraduce las frases que lo contienen. Al editar o cambiar de glosario se vuelve a traducir lo que hay en pantalla.
6. **CSV en UTF-8 con BOM**, separador detectado (`,`, `;` o tabulador) y cabecera opcional. Al exportar, las celdas que empiezan por `=`, `+`, `-` o `@` se prefijan con `'` para que Excel no las ejecute como fórmulas; al importar se quita el prefijo. Límite de 5 MB por archivo y de 200 caracteres por término.
7. **Sugerencias sin diccionarios ni modelos** (`core/term_suggestions.py`). Se analizan las últimas 5000 frases del historial con tres señales, de más a menos fiable: hablante (línea corta que solo es un nombre, o nombre seguido de 「), tratamiento (kanji o katakana antes de さん, くん, 様, 先輩…, con una lista de palabras comunes excluidas como 皆さん o 王様) y katakana repetido. Cada frase suma el peso de su señal más fuerte (3, 2 o 1) y solo se proponen términos que aparecen en dos frases o más. No se traducen los candidatos: costaría cuota por términos que quizá se descarten, y la traducción aislada de un nombre es peor que verla en contexto, así que se muestra una frase de ejemplo con su traducción. Las sugerencias ignoradas se guardan por glosario (`glossary_ignored`).
8. **Importación desde VNDB** (`core/vndb.py`, `ui/vndb_dialog.py`). Se usa la API pública *Kana* (`POST /kana/vn` y `/kana/character`, JSON, sin clave) en lugar de descargar un CSV de la web, que no existe como exportación oficial y obligaría a raspar HTML. De cada personaje con nombre original en japonés se generan el nombre completo sin espacio (「岡崎朋也」, conservando el 「・」 de los nombres en katakana), el apellido y el nombre por separado cuando ambos lados tienen dos partes de al menos dos caracteres, y los alias japoneses (desmarcados, porque su traducción no siempre es el nombre). La nota guarda el papel, el sexo y el identificador de VNDB; no se piden descripciones ni rasgos para no importar *spoilers*. Las peticiones van en un hilo *daemon* con un número de petición para descartar respuestas viejas, como mucho cinco páginas de 100 personajes (la API permite 200 peticiones cada 5 minutos) y un `User-Agent` con la versión. Por defecto no se sobrescriben términos existentes: lo que el usuario corrigió a mano vale más que lo que dice VNDB. Los datos de VNDB están bajo ODbL; el diálogo muestra la atribución y el proyecto no los redistribuye.
9. **Interfaz:** ventana *Glosarios* (desde la ventana principal y la bandeja), selector del glosario activo en la ventana principal y botón *Añadir al glosario…* en el historial que rellena el término con la fila elegida para recortarlo. Añadir un término cuando no hay glosario activo activa ese glosario.

## Alternativas descartadas

- **Glosarios nativos de la API de DeepL:** habría que crearlos y sincronizarlos en la cuenta del usuario, cuentan contra sus límites y no permiten notas. Las etiquetas ignoradas funcionan con cualquier par de idiomas y sin estado en el servidor.
- **Marcadores (`__T1__`) para todos los motores:** los motores clásicos los mueven, los traducen o los pierden. Con DeepL y Google hay un mecanismo oficial para proteger texto; con NLLB poner directamente la traducción del término da resultados más estables.
- **Enviar el glosario entero al LLM:** cientos de entradas en cada petición gastan tokens y diluyen la atención del modelo.
- **Analizador morfológico (MeCab, Sudachi) para las sugerencias:** detectaría mejor los nombres propios, pero añade decenas de MB de diccionario al paquete. Las tres señales cubren los casos más comunes de las novelas visuales.
- **Descargar un CSV de VNDB o raspar su web:** VNDB no ofrece exportación de personajes por juego y el HTML cambia sin aviso; la API es estable, documentada y devuelve solo los campos necesarios.
- **Detectar el juego automáticamente:** se deja para más adelante; elegir el glosario activo es un clic.

## Consecuencias

- En NLLB el término sustituido puede romper la frase si es una palabra común; para nombres propios funciona bien.
- Un glosario muy grande (miles de términos) alarga la compilación de la expresión regular a unos milisegundos, solo al editar.
- Las traducciones hechas con un glosario quedan en la caché con su huella; desactivar el glosario vuelve a usar las traducciones sin él.
