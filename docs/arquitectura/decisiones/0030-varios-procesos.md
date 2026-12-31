# 0030. Varios procesos, por elección

- **Estado:** Aceptada
- **Fecha:** 2026-12-29

## Contexto

Python ejecuta un solo hilo a la vez en cada proceso: para servir más páginas en el mismo equipo hacen falta más procesos. Con cuatro, en la primera medida, se servían 2,6 veces más. Pero hay cosas que hoy viven en la memoria del proceso, y con dos cada uno tendría las suyas.

## Decisión

- **De serie, un proceso.** El número es un ajuste (`server.processes`), que se ofrece porque todo lo de abajo funciona con varios.
- **Se garantiza:**
    - el estado, los bloqueos y las reservas de cuota, comunes;
    - la autenticación y lo de un solo uso, una sola vez entre todos;
    - ninguna tarea programada repetida;
    - unos límites de concurrencia que valen para el conjunto;
    - las conexiones a la base de datos, propias de cada proceso;
    - que, si uno muere, se arranque otro y lo que tenía a medias se recupere;
    - una parada ordenada de todos;
    - métricas sumadas.
- **Lo que se comparte va en SQLite.** No hace falta Redis.
    - Lo que vale una sola vez (los códigos, los retos), en la base de datos.
    - Lo de ahora mismo (cómo va un trabajo, lo que ha cambiado, las reservas), en un archivo aparte, `storageweb-shared.db`. Se hace de nuevo en cada arranque y no se asegura en el disco: apuntar algo cuesta 0,06 ms y no 2,5, y nadie espera por ello en la base de datos.
    - Quien hace un trabajo o una búsqueda lo lleva en su memoria y cuenta cómo va cada medio segundo. Los demás leen eso y dejan dicho si hay que pararlo.
    - Con un solo proceso no existe ese archivo.
- **Uno los arranca y los vigila** (`cli/supervisor.py`), sin atender peticiones. Abre el puerto y lo comparten: nadie queda atado a un proceso. Si uno muere, devuelve lo que tenía y arranca otro; si muere él, los demás se dan cuenta y paran.
    - En Windows, para aceptar una conexión hace falta un turno (`cli/shared_socket.py`). Sin él, un proceso podía quedarse parado esperando una conexión que ya se había llevado otro.
- **Las tareas y las notificaciones las hace uno**, el que tiene el turno. Si no lo renueva en 15 segundos, sigue otro. Además, cada tarea se reserva mientras se hace: con el turno en duda, tampoco se repite.
- **Los límites son del conjunto:** los trabajos y las búsquedas a la vez, lo que se le pregunta a cada ubicación y los intentos de inicio de sesión. La excepción son las peticiones lentas: ese límite guarda hilos libres, y los hilos son de cada proceso.
- **Lo nuevo se escribe ya así:** un estado de módulo que cambia necesita una razón, y una prueba guarda la lista de los que hay.

## Alternativas consideradas

- **Redis:** otro servicio que instalar y vigilar. Lo que hay que compartir es poco y cambia despacio. Se puede volver a mirar con varios equipos.
- **Un proceso por tarea** (páginas, WebDAV, trabajos): más piezas, y no reparte lo que más gasta, que son las páginas.
- **Python sin GIL:** no todas las dependencias lo admiten, y no se ha probado.

## Consecuencias

- Cada proceso gasta su memoria: unos 100 MB, y 120 con carga.
- Con cuatro, en lo medido, se abren el triple de carpetas por segundo y la unidad de red contesta el triple. Guardar sube un 50 %: en la base de datos escribe uno solo cada vez ([medidas](../../proyecto/plan-de-concurrencia.md#varios-procesos-medidos)).
- Algunas consultas van a un archivo en vez de a la memoria.
- Los procesos tienen que estar en el mismo equipo, también con [otro motor](0026-otros-motores-de-base-de-datos.md): lo que comparten va en un archivo de la carpeta de datos.
