# 0007. Migraciones SQL versionadas con `PRAGMA user_version`

- **Estado:** Aceptada
- **Fecha:** 2026-11-12

## Contexto

Al principio el esquema se creaba con `CREATE TABLE IF NOT EXISTS` y los cambios se aplicaban con `ALTER TABLE` sueltos en el código. Así no se sabe en qué versión está una base de datos, y cada cambio nuevo complica el arranque.

## Decisión

- **Archivos numerados:** `db/migrations/NNN_descripcion.sql`, consecutivos y que **nunca se modifican** una vez publicados.
- **Versión en la base de datos:** `PRAGMA user_version` guarda la última migración aplicada.
- **Aplicación:** `migrate()` aplica las pendientes en orden, cada una en una transacción (`BEGIN … PRAGMA user_version = N; COMMIT`). Se ejecuta al arrancar y con `storageweb db-init`.
- **Una base de datos de otro esquema no se abre:** `check_schema()` la rechaza sin cambiarla, y StorageWeb no arranca y dice qué hacer. Si el número pasa de la última migración, es de una versión más nueva. Si no tiene la tabla `state`, es anterior a la `001` de ahora: el número no lo dice, porque la cuenta volvió a empezar.
- **Otros motores:** `db/schema.py` traduce los mismos archivos ([0026](0026-otros-motores-de-base-de-datos.md)).
- **Tests:** comprueban la numeración consecutiva, la idempotencia y el rollback de una migración fallida.

## Historia

Antes de la primera instalación en producción (noviembre de 2026), las doce migraciones que había se fundieron en una sola `001_initial.sql` con el esquema completo y comentado: no había ninguna base de datos que actualizar, y así el esquema se lee de un vistazo. En diciembre de 2026, todavía sin producción, se volvió a hacer con las 44 que había (con sus conversiones de datos, que ya no hacían falta): una base de desarrollo con el mismo esquema solo cambia su `user_version` a 1. Ese mismo mes se fundieron también las dos siguientes (las lecturas de `/metrics` y las carpetas compartidas por uid, [0024](0024-carpetas-compartidas-por-uid.md), con su conversión), y a finales de mes las quince que unificaron los nombres (de `002_dates` a `016_structure`), con sus conversiones. Desde entonces solo se añaden migraciones nuevas, y la regla de no tocar una ya aplicada vale desde ese momento.

## Alternativas consideradas

- **Alembic:** potente, pero no funciona sin SQLAlchemy, que no se usa aquí. Se volvió a mirar al preparar otros motores de base de datos, con medidas, y se descartó también ([0026](0026-otros-motores-de-base-de-datos.md)).
- **Seguir con `IF NOT EXISTS` y `ALTER` sueltos:** no escala y no deja constancia de la versión.

## Consecuencias

- Las actualizaciones aplican las migraciones solas, de forma atómica.
- No hay migraciones hacia atrás: volver a una versión anterior requiere restaurar una copia ([Copias de seguridad](../../administracion/sistema/copias.md)). `backup-restore` se niega a restaurar copias de un esquema más nuevo que el instalado.
