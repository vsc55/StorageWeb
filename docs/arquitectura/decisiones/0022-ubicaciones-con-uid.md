# 0022. Las ubicaciones se identifican por un uid, no por un nombre

- **Estado:** Aceptada
- **Fecha:** 2026-12-03

## Contexto

Una ubicación de almacenamiento (`storage.locations`) tenía un **nombre** escrito a mano (`nas`, `s3`…) que hacía tres papeles a la vez:

1. **Su dirección en la web:** `/admin/locations/<nombre>`. Una llamada `new`, `try` o `field-info` chocaba con las páginas fijas de *Almacenamiento externo*, así que había que reservar esos nombres.
2. **La referencia desde lo que la usa:** las carpetas compartidas (`shares[].location_uid`), las carpetas personales (`storage.home_location`) y la copia fuera (`maintenance.offsite_location`).
3. **La clave de todo lo que se guarda de ella:** la última prueba, el espacio y su historial, el modo (mantenimiento, solo lectura), los tamaños del explorador, los avisos del Resumen y sus aplazamientos, las métricas y las filas de la papelera.

Por el tercer papel, si se borraba «nas» y se creaba otra «nas», la nueva heredaba la última prueba, el historial de espacio, el modo y los avisos de la vieja. Además, el nombre era un dato técnico que había que inventar, con reglas de caracteres, y no se podía cambiar después.

## Decisión

**Cada ubicación tiene un `uid`, un UUID**, en la web y en `config.json`:

- **En la web lo crea el servidor al guardarla** (UUID v4, aleatorio). El formulario solo pide la **etiqueta**, que es lo que ve la gente, es obligatoria y se puede cambiar.
- **En `config.json` (y en `STORAGEWEB_STORAGE__LOCATIONS`) se escribe uno**, junto a su `label`. No hay campo `name`; un archivo con el formato anterior da error al cargar.
- **Todo va por el `uid`:** las referencias (`location_uid`, `home_location`, `offsite_location`), las URL (`/admin/locations/<uid>`), el estado guardado y los avisos. En el código, el campo de cada ubicación es `uid` (la columna de la tabla `locations` también), y `settings/layers.ENTITY_ID` dice la clave de cada entidad: entonces, las carpetas compartidas siguieron yendo por su nombre; desde el [0024](0024-carpetas-compartidas-por-uid.md), también van por su uid.
- **Lo que se enseña a la gente es la etiqueta:** listas, avisos, el buscador y la auditoría (su *target* es la etiqueta, como el nombre de la persona en los sucesos de cuentas).

## Alternativas consideradas

- **Mantener el nombre y reservar los que chocan:** es lo que había. No resuelve la herencia de estado entre una ubicación borrada y otra nueva con el mismo nombre, y la lista de reservados hay que mantenerla al día con las rutas y los ids de la página.
- **El `uid` solo para las de la web y el nombre para las de `config.json`:** dos formas de identificar lo mismo según de dónde venga, y las referencias tendrían que aceptar las dos.
- **Que el campo siguiera llamándose `name` aunque guardara un UUID:** menos cambios, pero un `name` que no es un nombre confunde en `config.json` y en el código.

## Consecuencias

- Una ubicación nueva nunca hereda nada de una borrada, aunque tenga la misma etiqueta.
- Desaparecen los nombres reservados: un UUID no coincide con ninguna página ni con ningún id fijo.
- Escribir una ubicación en `config.json` pide un UUID. Se saca con `python -c "import uuid; print(uuid.uuid4())"`, y el ejemplo de la ⓘ de una ubicación nueva ya trae uno.
- No hay conversión de los `config.json` antiguos (con `name`): no hay instalaciones en producción. Tampoco de bases de datos: al fundirse las migraciones en una (ADR 0007) se quitó la que daba un `uid` a las ya guardadas.
- Las pruebas nombran sus ubicaciones con `tests/helpers.L("nas")`, que da siempre el mismo UUID para cada nombre, como `U()` y `G()` para personas y grupos.
