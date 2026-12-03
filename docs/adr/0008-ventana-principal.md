# ADR-0008: Ventana principal y exclusión de la captura para toda la interfaz

- **Estado:** aceptado
- **Fecha:** 2026-12-03

## Contexto

Hasta la versión 1.0.0 la aplicación solo vivía en la bandeja del sistema. Al abrirla no aparecía ninguna ventana, y quien no conocía el icono 訳 creía que no había arrancado. Además, solo el overlay y el historial estaban excluidos de la captura. Si la ventana de ajustes o un aviso quedaban encima de la región, el OCR los leía y traducía la propia interfaz.

## Decisión

1. **Una ventana principal (`MainWindow`) con las mismas acciones que el menú de la bandeja.** Emite las mismas señales que `TrayMenu` y el controlador conecta ambas con el mismo método (`_connect_controls`). Cada cambio se refleja en las dos con `apply_settings`, así no pueden quedar desincronizadas.
2. **Cerrar la ventana no cierra la aplicación.** El overlay y los atajos tienen que seguir funcionando mientras se juega, así que la X oculta la ventana en la bandeja y la primera vez se avisa. Solo si el sistema no tiene bandeja, cerrar equivale a salir, porque si no no habría forma de volver a abrirla.
3. **Un filtro de eventos en `QApplication` excluye de la captura cada ventana de nivel superior** (`SetWindowDisplayAffinity` con `WDA_EXCLUDEFROMCAPTURE`) al recibir `Show`. Se aplica en cada `Show` porque un cambio de flags crea otra ventana nativa. Así quedan cubiertas también las ventanas que se añadan en el futuro, los cuadros de mensaje y el menú de la bandeja.
4. **Seleccionar región minimiza la ventana principal** para dejar ver el juego. Aunque la ventana esté excluida de la captura, el usuario sí la ve.
5. **Segunda ejecución → activar la primera.** La primera instancia escucha en un `QLocalServer` (una tubería con nombre en Windows) con `UserAccessOption` y un nombre derivado del usuario. La segunda se conecta y termina. De la conexión no se lee nada: solo puede pedir que se muestre la ventana. Si el canal falla, se mantiene el aviso anterior.
6. **`--minimized`** arranca solo en la bandeja. El acceso directo de *Iniciar con Windows* del instalador lo usa, para no abrir una ventana en cada arranque del equipo.

## Alternativas descartadas

- **Excluir ventana por ventana en `showEvent`:** así se hacía con el overlay y el historial, pero cada ventana nueva dependería de acordarse, y los `QMessageBox` y los menús quedarían fuera.
- **Ocultar la ventana mientras se captura:** sin la exclusión, el OCR fallaría cada vez que el usuario la abriera durante una partida.
- **Que la X cierre la aplicación:** obligaría a dejar una ventana abierta sobre el juego para seguir traduciendo.
- **Enviar órdenes por el canal de activación:** no hace falta, y aceptar solo la conexión elimina cualquier superficie de ataque más allá de mostrar la ventana.

## Consecuencias

- Las capturas de pantalla de Windows (Recortes, Xbox Game Bar) tampoco muestran las ventanas de la aplicación. Para un informe de error hay que describir la ventana o copiar el registro.
- La exclusión requiere Windows 10 2004 o posterior, que ya es el mínimo del instalador.
- El ejecutable incluye QtNetwork, unos pocos MB. La prueba de humo crea la ventana principal y el canal para detectar si falta algo en el paquete.
