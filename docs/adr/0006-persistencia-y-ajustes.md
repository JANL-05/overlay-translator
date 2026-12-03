# ADR-0006: Persistencia en SQLite y ventana de ajustes unificada

- **Estado:** aceptado
- **Fecha:** 2026-12-02

## Contexto

En la versión 0.5.0 la caché de traducciones solo vivía en memoria: al reiniciar, cada diálogo volvía a costar una petición y cuota. Tampoco había forma de releer un diálogo que pasó deprisa. Además, la configuración estaba repartida entre el menú de la bandeja y dos diálogos sueltos (atajos y traducción), y muchas opciones de `settings.json` (estilo del overlay, hilos, preprocesamiento) solo se podían cambiar editando el archivo a mano.

## Decisión

1. **SQLite de la biblioteca estándar** en `%LOCALAPPDATA%\overlay-translator\data.sqlite3`, con dos tablas: `translations` (caché) e `history`. Está en `LOCALAPPDATA` y no en `APPDATA` porque es un dato que se puede regenerar y no conviene sincronizarlo con el perfil itinerante.
2. **Una conexión por hilo, modo WAL y `synchronous=NORMAL`.** Solo escribe el hilo de traducción; la interfaz lee el historial sin bloquearlo. Con WAL, `NORMAL` es seguro ante un cierre inesperado de la aplicación (como mucho se pierde la última transacción si se va la luz) y evita un `fsync` por cada frase.
3. **Caché en dos niveles.** El LRU en memoria responde primero; si falla, se consulta el disco y la entrada se promueve a memoria. La tabla es `WITHOUT ROWID` con clave primaria `(engine_key, source)`, así una búsqueda es un único recorrido del índice. Se poda por `used_at` (las menos usadas) al arrancar.
4. **Historial escrito por el hilo de traducción.** Las frases nuevas viajan a la interfaz dentro de `TranslatedResult.recorded`, así la ventana se actualiza sin consultar la base. Las frases que siguen en pantalla no se repiten: se comparan con las últimas 32.
5. **Búsqueda con una función SQL `casefold`.** El `LIKE` de SQLite solo ignora mayúsculas en ASCII; con `casefold()` de Python también funciona con «Héroe» frente a «héroe».
6. **Errores de base de datos no detienen la traducción.** Si la base no se puede abrir (disco lleno, permisos, archivo de una versión más nueva), se usa una base en memoria y se avisa una vez. Un fallo de escritura se registra y se trata como un fallo de caché.
7. **Una sola ventana de ajustes con pestañas.** Las pestañas solo leen y escriben controles; la ventana valida un `AppSettings` entero al aceptar. Así un error en una pestaña (un atajo repetido, una URL inválida) no deja guardada la mitad de los cambios, y la ventana muestra la pestaña que tiene el problema.
8. **Reinicio mínimo del pipeline.** El controlador compara la configuración nueva sección por sección y solo reinicia la etapa que cambió y las posteriores.

## Alternativas descartadas

- **Archivos JSON para caché e historial:** habría que reescribir el archivo entero en cada cambio o inventar un formato de registro. Además, buscar en 50 000 frases exige cargarlas todas en memoria.
- **`shelve` o `dbm`:** sin búsquedas por texto ni orden por fecha, y el formato depende de la plataforma.
- **Un ORM (SQLAlchemy):** dos tablas no justifican la dependencia ni el tiempo de arranque.
- **Aplicar cada cambio al momento, sin botón Aceptar:** cambiar el motor OCR o la captura reinicia hilos y recarga modelos; hacerlo con cada clic en un control sería lento y confuso.

## Consecuencias

- La caché ocupa unos 30–60 MB con 200 000 entradas. Se puede vaciar desde **Ajustes… → Rendimiento**.
- El historial guarda en claro el texto de los juegos en el disco del usuario. Es local y nunca se envía a ningún sitio, y se puede borrar desde la ventana del historial.
- Cambiar el esquema exige una migración: `PRAGMA user_version` indica la versión, y una base más nueva que la aplicación se rechaza en lugar de dañarse.
