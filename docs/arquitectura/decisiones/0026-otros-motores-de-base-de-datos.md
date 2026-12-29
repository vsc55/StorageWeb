# 0026. Otros motores de base de datos, con SQLite de serie

- **Estado:** Aceptada
- **Fecha:** 2026-12-29

## Contexto

StorageWeb guarda sus datos en SQLite. Para instalaciones grandes, para varios equipos o porque la empresa ya tiene un servidor, tiene que poder usar PostgreSQL, MySQL o MariaDB. Es un requisito, no una mejora opcional.

Hay 508 sentencias SQL en 27 archivos, todas dentro de `db/`. Fuera se nombra `sqlite3` sobre todo en anotaciones: de las 997 funciones que reciben una conexión, 452 ejecutan SQL y 535 solo se la pasan a otra; 32 leen además del disco o de la red.

## Decisión

- **SQLite sigue siendo el de serie.** Después, por este orden: PostgreSQL, y MySQL y MariaDB.
- **SQLAlchemy Core, síncrono y sin ORM,** es la propuesta de partida para escribir una sola consulta para todos los motores. **Alembic,** para el esquema y sus cambios.
- **La prueba con dos repositorios decide cómo, no si se hace.** Si Core no sirve, se prueba otra manera (SQL propio por motor detrás de los mismos repositorios); el soporte de varios motores se mantiene.
- **Los controladores son extras opcionales:** quien usa SQLite no instala ninguno.
- **El índice de *Buscar* se queda en SQLite,** en su propio archivo, con cualquier motor. Se puede rehacer.
- **Desde ya**, nada nuevo fuera de `db/` depende de SQLite: ni `sqlite3`, ni `PRAGMA`, ni su manera de bloquear. Una prueba guarda la lista de los que ya lo hacen y no deja que crezca.

## Alternativas consideradas

- **Solo SQLite:** no cubre varios equipos.
- **SQLAlchemy ORM:** los repositorios ya son funciones que devuelven filas. Sería otra forma de hacer lo mismo.
- **Controladores asíncronos:** solo tienen sentido con una aplicación asíncrona de punta a punta. Cambiarían las 452 funciones que ejecutan SQL y quien las llama. Las otras no tienen que cambiar por sí mismas. Se vuelve a mirar si cambia el [0025](0025-seguir-con-flask-y-waitress.md).
- **El índice de *Buscar* en cada motor:** cada uno busca texto de una manera, y es lo que más escribe.

## Consecuencias

- Las pruebas tienen que pasar contra servidores de verdad de cada motor, en el CI.
- MySQL y MariaDB van al final porque cuestan más: sin índices parciales, con un tope al indexar rutas largas, sin distinguir mayúsculas de serie y sin deshacer un cambio de esquema a medias.
- Hay que pasar los datos de un motor a otro con una orden que los compruebe.
