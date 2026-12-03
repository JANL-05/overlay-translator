# ADR-0005: Motores de traducción, caché y claves

- **Estado:** aceptado
- **Fecha:** 2026-12-02

## Contexto

El texto reconocido llega varias veces por segundo mientras el juego corre. Hay que traducirlo sin bloquear la interfaz, sin gastar cuota en textos repetidos y sin robar CPU ni GPU al juego. Cada usuario tiene necesidades distintas: calidad máxima, gratuidad, privacidad o funcionamiento sin conexión. Por eso hay varios motores, todos intercambiables desde la bandeja.

## Decisión

1. **Cuatro motores tras una misma interfaz `Translator`.** Cada uno traduce una lista de textos y devuelve otra del mismo tamaño:
   - **DeepL**: la mejor calidad para japonés → español en nuestras pruebas manuales. Admite `context` (no se cobra), que ayuda con el género y el registro.
   - **Google Translate**: alternativa conocida. No admite contexto.
   - **LLM compatible con OpenAI**: un mismo cliente sirve para OpenAI, Ollama y LM Studio. La respuesta se pide en JSON (`{"translations": [...]}`). Se toleran los bloques `<think>` y las cercas Markdown que añaden algunos modelos. El modelo lo elige el usuario: los nombres cambian demasiado como para fijar uno.
   - **NLLB-200 600M destilado**, en local con CTranslate2 int8 y SentencePiece. No usa PyTorch ni `transformers`, así que el ejecutable final no crece cientos de MB. Corre en CPU con 2 hilos para dejar la GPU al juego.
2. **Asíncrono en un hilo propio.** `TranslationWorker` ejecuta un bucle `asyncio` y usa `httpx.AsyncClient`, que reutiliza la conexión entre peticiones. NLLB, que sí ocupa CPU, se ejecuta con `asyncio.to_thread`. La interfaz solo recibe resultados por un buzón «el último gana».
3. **«Japonés y luego traducción».** Cada lectura se publica al momento con lo que haya en caché y el resto en japonés. Así nunca queda la pantalla vacía esperando a la red.
4. **Una petición por pantalla, sin repetidos.** Todos los bloques que faltan se envían juntos (DeepL acepta 50 por petición, Google 128). Antes de llamar al motor se comprueba si el OCR ya publicó algo más nuevo: si es así, se descarta la lectura vieja sin pagar por ella.
5. **Caché LRU en memoria**, compartida entre cambios de motor y segura entre hilos. La clave incluye el motor, el modelo y los idiomas, para que dos configuraciones nunca mezclen traducciones. Persistirla en disco queda para la versión 0.6.0, junto con el historial.
6. **Errores en dos categorías.**
   - Puntuales (red, 429, 5xx, timeout): se reintentan una vez y, si siguen, se indican en el diagnóstico sin desactivar nada.
   - Persistentes (clave ausente o inválida, cuota agotada, modelo inexistente): desactivan la traducción hasta reiniciar el motor, con una sola notificación. El japonés se sigue mostrando.
7. **Claves fuera del repositorio y de la configuración.** Se guardan en el Administrador de credenciales de Windows mediante `keyring`, o se leen de las variables `OVERLAY_TRANSLATOR_*_KEY`. Viajan en cabeceras HTTP, nunca en la URL, y `httpx`/`httpcore` no escriben en el registro de la aplicación.
8. **Modelos descargados, nunca redistribuidos.** NLLB tiene licencia CC-BY-NC 4.0. Se descarga de Hugging Face en una revisión fijada por hash de commit, y cada archivo se verifica con SHA-256 o con el SHA-1 de blob de git que publica Hugging Face. La descarga va a un `.part` y se renombra solo si la huella coincide. Un marcador `.verified` evita recalcular las huellas de 600 MB en cada arranque.

## Alternativas descartadas

- **Argos Translate / OPUS-MT:** no hay un buen par japonés → español directo. Pasar por el inglés duplica la latencia y los errores.
- **`transformers` + PyTorch para NLLB:** unos 2,5 GB de dependencias y más lento en CPU que CTranslate2 int8.
- **Traducir bloque a bloque:** más peticiones y más latencia total, y DeepL pierde el contexto entre bloques de la misma pantalla.
- **Guardar las claves en `settings.json`:** quedarían en texto plano y es fácil subirlas por error a un repositorio o compartirlas al pedir ayuda.

## Consecuencias

- La calidad y el coste dependen del motor que elija el usuario. El diagnóstico muestra la latencia y el porcentaje de aciertos de la caché para poder comparar.
- La primera traducción con NLLB requiere conexión y unos 650 MB libres. Después funciona sin red.
- Un LLM local compite por la GPU con el juego. La documentación lo advierte.
