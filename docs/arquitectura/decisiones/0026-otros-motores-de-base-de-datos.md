# 0026. Otros motores de base de datos, con SQLite de serie

- **Estado:** Aceptada
- **Fecha:** 2026-12-29; corregida el 2026-12-30, con la prueba hecha

## Contexto

StorageWeb guarda sus datos en SQLite. Para instalaciones grandes o porque la empresa ya tiene un servidor, tiene que poder usar PostgreSQL, MySQL o MariaDB. Es un requisito, no una mejora opcional.

Hay 508 sentencias SQL en 27 archivos, todas dentro de `db/`. Fuera se nombra `sqlite3` sobre todo en anotaciones: de las 997 funciones que reciben una conexión, 452 ejecutan SQL y 535 solo se la pasan a otra; 32 leen además del disco o de la red.

## Decisión

- **SQLite sigue siendo el de serie.** Después, por este orden: PostgreSQL, y MySQL y MariaDB.
- **SQL propio, el mismo para todos, con una pieza por cada cosa que un motor escribe distinto** (el día en la zona de StorageWeb, comparar sin tildes, insertar si no está…). Los repositorios siguen siendo las mismas funciones. Las piezas están en `db/sql.py`.
- **Las migraciones, las nuestras ([0007](0007-migraciones.md)).** Cada una se escribe una vez, para SQLite, y `db/schema.py` la pasa a los demás: los tipos, las claves y la fecha de ahora. Lo que no se puede traducir (los disparadores) va en un archivo por motor. Una orden que no se entiende hace fallar las pruebas.
- **Las pruebas pasan en todos los motores.** Un error en el SQL de uno solo se ve al ejecutarlo.
- **Los controladores son extras opcionales:** quien usa SQLite no instala ninguno.
- **La base se elige con `database`:** la ruta de un archivo o la dirección de un servidor. La contraseña va aparte (`database_password`) para poder enseñar la dirección.
- **A otro equipo, con TLS y comprobando el certificado,** si no se dice otra cosa en la dirección. Van por ahí las cuentas y las sesiones.
- **La conexión de cada motor se usa como la de SQLite:** las mismas filas, los mismos errores y una transacción que empieza con la primera escritura. Así los repositorios y quien los llama no cambian.
- **Donde SQLite bloquea toda la base, los demás piden un bloqueo con nombre** (`write_lock(conn, "accounts")`): solo espera quien pide el mismo. En PostgreSQL es un `pg_advisory_xact_lock`; en MySQL y MariaDB, una fila de `named_locks`, que se suelta sola con la transacción (`GET_LOCK` no lo hace, y es de todo el servidor).
- **MySQL y MariaDB comparten el código** (`db/mysql.py`): cuál es se le pregunta al servidor. Con PyMySQL, que está escrito solo en Python: se instala igual en todas partes.
- **Las copias de seguridad llevan siempre un archivo de SQLite,** también las de un servidor. Una hecha con un motor se restaura en otro, y no hace falta instalar los programas de cada uno (`pg_dump`).
- **El índice de *Buscar* se queda en SQLite,** en su propio archivo, con cualquier motor. Se puede rehacer.
- **Nada fuera de `db/` depende de SQLite:** ni `sqlite3`, ni `PRAGMA`, ni su manera de bloquear. Usan los nombres de `db/types.py`, y una prueba lo vigila.

## Alternativas consideradas

- **`mysqlclient` o el conector de Oracle, en vez de PyMySQL:** el primero hay que compilarlo en Linux, y el segundo es GPL. Los dos leen antes las filas, pero StorageWeb pide pocas cada vez.
- **Solo SQLite:** no cubre a quien ya tiene un servidor con sus copias y su vigilancia, ni a mucha gente escribiendo a la vez.
- **SQLAlchemy Core:** era la propuesta de partida. Se probó con los favoritos y la auditoría en los cuatro motores ([medidas](../../proyecto/plan-de-concurrencia.md#fase-6-otros-motores-de-base-de-datos)): contesta lo mismo y con menos líneas, pero construir cada consulta cuesta 0,2 ms de procesador, unos 6 por página, y es el procesador lo que limita a cada proceso. Obligaba además a escribir de nuevo los 37 repositorios.
- **Alembic, para el esquema:** era también la propuesta de partida. No funciona sin SQLAlchemy: juntos son 11,6 MB, unas cinco veces lo que Flask, Jinja, Werkzeug y Waitress, y tardan de 1,4 a 2 segundos en cargarse en cada arranque. Usarlo solo con los otros motores obliga a escribir dos veces cada cambio. Y no resuelve lo que cuesta en MySQL: que un texto largo sea único hay que decírselo igual.
- **SQLAlchemy ORM:** los repositorios ya son funciones que devuelven filas. Sería otra forma de hacer lo mismo.
- **Controladores asíncronos:** solo tienen sentido con una aplicación asíncrona de punta a punta. Cambiarían las 452 funciones que ejecutan SQL y quien las llama. Las otras no tienen que cambiar por sí mismas. Se vuelve a mirar si cambia el [0025](0025-seguir-con-flask-y-waitress.md).
- **El índice de *Buscar* en cada motor:** cada uno busca texto de una manera, y es lo que más escribe.

## Consecuencias

- Las pruebas tienen que pasar contra servidores de verdad de cada motor, en el CI: la versión más antigua que se admite, con todas; la última, con las que hablan con el servidor.
- MySQL y MariaDB cuestan más: sin índices parciales, con un tope al indexar rutas largas, sin distinguir mayúsculas de serie y sin deshacer un cambio de esquema a medias. Por eso se apunta por qué orden de la migración se va, y si se corta se sigue desde ahí.
- En MySQL, un `UPDATE` ve ya cambiadas las columnas que ha puesto antes: la que leen las demás va la última.
- La traducción del esquema, unas 250 líneas, la mantenemos nosotros.
- En PostgreSQL, un error a mitad de una transacción la deja inservible: quien lo captura y sigue tiene que deshacerla antes. Si no lo hace, confirmar falla en vez de perder los datos sin decirlo.
- Una columna que no distingue mayúsculas (el nombre de una cuenta) usa en PostgreSQL la extensión `citext`, que viene con él pero hay que activar en cada base.
- MySQL, con su registro binario activo (lo está de serie), no deja crear disparadores a una cuenta normal si no se permite (`log_bin_trust_function_creators`).
- Los datos pasan de un motor a otro con `db-copy`, por medio de un archivo de SQLite: con cada motor nuevo basta con que sepa leerse y llenarse desde ese archivo.
