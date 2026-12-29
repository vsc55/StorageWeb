# 0028. Los bloqueos de WebDAV, de verdad

- **Estado:** Aceptada
- **Fecha:** 2026-12-29

## Contexto

Windows, macOS y Office piden un bloqueo (`LOCK`) antes de escribir en una unidad de red. StorageWeb contestaba con uno que no se guardaba, para que esos programas funcionaran: dos personas podían editar el mismo documento, cada una creyendo que lo tenía reservado.

## Decisión

- **Bloqueos según el [RFC 4918](https://www.rfc-editor.org/rfc/rfc4918),** guardados en la base de datos: valen tras reiniciar y entre procesos.
- **Exclusivos y compartidos,** de un archivo o de una carpeta con todo lo de dentro (`Depth: infinity`). Se renuevan, caducan y se sueltan. El plazo máximo es un ajuste.
- **Se identifican por el sitio de verdad del archivo** (ubicación y ruta), no por la dirección con la que se llega: dos carpetas compartidas que llevan al mismo archivo comparten el bloqueo.
- **Valen para todas las formas de cambiar algo:** WebDAV, la web, la API, las subidas por un enlace, los trabajos en segundo plano y la papelera. Se comprueban en `core`, junto a la escritura y con el destino reservado.
- **Por WebDAV** hay que presentar el token, ser quien lo pidió y seguir teniendo permiso. Sin eso, `423 Locked`.
- **En la web y la API** se dice quién lo tiene y hasta cuándo. Pueden soltarlo quien lo pidió y un administrador, y queda en la auditoría.
- **Bloquear pide el mismo permiso que escribir** y respeta «Solo lectura para todos».
- **Hasta que estén,** WebDAV se anuncia de clase 1 y `LOCK` no se admite: no se confirma nada que no se cumpla.

## Alternativas consideradas

- **Seguir contestando sin bloquear:** los programas funcionan, pero se pisan los cambios sin que nadie lo sepa.
- **No admitirlos nunca:** Office abre los documentos en solo lectura, y macOS monta así la unidad entera.
- **En memoria:** se pierden al reiniciar y no valen con varios procesos.
- **El bloqueo del sistema de archivos:** distinto en cada sistema y sin equivalente en S3 ni Azure.

## Consecuencias

- Cada escritura consulta los bloqueos de su ruta y de las carpetas de encima: una consulta por índice.
- Un programa que se cierra mal deja su bloqueo hasta que caduca. Por eso se puede soltar desde la web.
- Lo que cambie un archivo por fuera de StorageWeb no ve los bloqueos.
- Un `PUT` sin bloqueo sobre un archivo libre sigue valiendo, como dice el estándar: contra eso están `If-Match` y las versiones.
