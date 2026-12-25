# 0023. Los grupos se nombran por su uid; lo de serie, con uid fijos de un rango reservado

- **Estado:** Aceptada
- **Fecha:** 2026-12-04

## Contexto

Un grupo tenía un **identificador** escrito a mano al crearlo (`rrhh`, `permitir-instalacion`…) que no se podía cambiar y hacía de referencia en todo lo que daba acceso: las carpetas compartidas (`groups`, `read_only_groups`), las cuotas por grupo (`quotas.group_quotas`), la lista efectiva de cada persona (`users.effective_groups`) y `config.json`. El nombre visible iba aparte.

Era el mismo problema que tenían las ubicaciones ([0022](0022-ubicaciones-con-uid.md)): si se borraba `rrhh` y se creaba otro `rrhh`, el nuevo heredaba el acceso a las carpetas del viejo; el identificador había que inventarlo (con reglas de caracteres, o sacado del nombre de Entra ID) y no se podía corregir después.

Lo de serie (el grupo *Administradores* y quien firma la auditoría sin ser una cuenta: `system`, `cli`) no tenía uid propio, o lo tenía distinto en cada instalación.

## Decisión

- **Un grupo se nombra por su `uid`** (UUID v4 que pone StorageWeb al darlo de alta) en las carpetas compartidas, las cuotas por grupo, `users.effective_groups` y `config.json`. La tabla `groups` no tiene columna de nombre. El alta solo pide el nombre visible, que es obligatorio y se puede cambiar.
- **Un grupo de un proveedor que no está dado de alta** se sigue nombrando por su identificador externo (Object ID o App Role de Entra ID, grupo del sistema con PAM): así funciona antes de darlo de alta y después (`core/groups.refs`).
- **Lo de serie tiene uid fijos de un rango reservado** (`storageweb/uids.py`): el grupo *Administradores* es `00000000-0000-5000-8000-000000000001`; `system` y `cli`, `00000000-0000-1000-8000-000000000001` y `…0002` (la auditoría los guarda en `user_uid`). Son iguales en todas las instalaciones, así que se pueden escribir en un `config.json`.
- **El rango no choca con los generados:** empieza por `00000000-0000-` y lleva un `1` (cuentas) o un `5` (grupos) donde un UUID v4 lleva siempre un `4`. Lo que llega de fuera sí se comprueba: un uid del rango que no sea de serie es un error al cargar los ajustes.
- **`core/groups` es la única puerta a los datos de los grupos** (como `core/people` para las cuentas): fuera de `db/` y de él nadie importa `db/repositories/groups` (`tests/unit/test_data_doors.py`). La CLI y la web pasan por él, y por él se leen también los directorios de los proveedores.
- **Borrar un grupo quita su acceso** de las carpetas guardadas desde la web; las de `config.json` conservan su uid, que ya no da acceso a nadie porque ningún grupo nuevo lo tendrá.

## Alternativas consideradas

- **Mantener el identificador y prohibir reutilizarlo:** habría que guardar los borrados para siempre, y seguiría sin poder cambiarse.
- **Uid aleatorio también para el grupo de serie:** distinto en cada instalación, así que un `config.json` no podría darle una carpeta sin mirarlo antes en la web.
- **Rango reservado con otra forma (otro prefijo, un UUID v5 de un nombre):** el v5 no se distingue a simple vista de uno generado; el rango con ceros se lee y se valida con una expresión.

## Consecuencias

- Un grupo nuevo nunca hereda el acceso de uno borrado, y el nombre de cualquier grupo, el de serie incluido, se cambia cuando haga falta.
- Escribir un grupo en `config.json` pide su uid, que se copia desde la cabecera de su ficha.
- La CLI (`user-create --groups`) acepta el uid o el nombre visible de un grupo; uno que no existe se crea como grupo local con ese nombre.
- No hay conversión de `config.json` antiguos: no hay instalaciones en producción. Tampoco de bases de datos: al fundirse las migraciones en una (ADR 0007) se quitó la que convertía las de desarrollo.
