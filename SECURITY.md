# Política de seguridad

## Versiones con soporte

Solo la última versión publicada recibe correcciones de seguridad.

## Cómo informar de una vulnerabilidad

No abras un issue público. Usa el reporte privado de GitHub:
**Security → Report a vulnerability** en este repositorio.

Incluye la versión afectada, los pasos para reproducirlo y el impacto que estimas. Recibirás una respuesta en un plazo máximo de 7 días.

## Datos sensibles

- Las API keys (DeepL, OpenAI) se guardan en el almacén de credenciales del sistema o en un archivo `.env` local; nunca se versionan.
- La aplicación no envía capturas de pantalla a ningún servicio: a los proveedores de traducción en la nube solo llega el texto reconocido.
