# 0031. El índice de Buscar, en su propio archivo

- **Estado:** Aceptada
- **Fecha:** 2026-12-29

## Contexto

SQLite deja escribir a uno solo a la vez en cada archivo. La tarea que llena el índice de *Buscar* escribe sin parar mientras trabaja, y todo lo demás —un inicio de sesión, una línea de la auditoría, un enlace— se ponía a la cola detrás de ella.

Además, los dos piden cuidados distintos ([0027](0027-lo-confirmado-no-se-pierde.md)): lo que se confirma a una persona tiene que aguantar un corte de luz; el índice se puede volver a llenar. El modo de asegurar los datos (`synchronous`) es de todo el archivo, así que juntos no pueden tener cada uno el suyo.

## Decisión

- **Dos archivos, uno al lado del otro:** `storageweb.db` y `storageweb-finder.db`, con las tablas `finder_*`. El segundo va con `NORMAL` y tiene sus propias migraciones (`db/migrations/finder/`).
- **Dos conexiones que van juntas.** Quien usa el índice lo pide a la suya (`conn.finder()`), que lo abre la primera vez. Confirmar, deshacer y cerrar valen para las dos.
- **Se escribe primero en el índice y después en la base de datos.** Dos que lo hicieran al revés se quedarían esperándose. Quien se equivoca de orden recibe un error siempre, no solo cuando coinciden.
- **Se confirma primero la base de datos.** Con un corte entre las dos, el índice vuelve a ver el cambio y lo cuenta otra vez. Al revés, un caso de *Integridad* se perdería.
- **Un índice borrado, dañado o de una versión más nueva se crea de nuevo**, con un aviso en el registro, y la tarea lo vuelve a llenar.
- **Va en la copia de seguridad.** Se puede rehacer, pero no las huellas con las que *Integridad* sabe qué cambió: unas nuevas darían por bueno lo que hubiera. Si está dañado, la copia se hace sin él.

## Alternativas consideradas

- **Unir los dos archivos con `ATTACH`:** una sola conexión y ningún cambio en las consultas. Pero empezar a escribir (`BEGIN IMMEDIATE`) bloquea los dos, que es lo que se quería evitar.
- **Un motor de búsqueda aparte** (Elasticsearch, Meilisearch): otro servicio que instalar, para algo que SQLite ya contesta en milisegundos.
- **Dejarlo donde estaba y escribir menos de una vez:** acorta cada espera, pero no quita la cola ni el gasto de asegurar cada paso en el disco.

## Consecuencias

- El índice se queda en SQLite aunque la base de datos pase a otro motor ([0026](0026-otros-motores-de-base-de-datos.md)).
- Una consulta no puede cruzar las tablas de los dos. Hoy ninguna lo necesita.
- Un cambio que toca los dos no es una sola transacción. Por eso importa el orden.
- Hay dos archivos que mirar: el tamaño, la comprobación y la compactación de *Mantenimiento* cuentan los dos.
