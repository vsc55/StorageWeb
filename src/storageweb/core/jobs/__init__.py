"""Tareas de archivos en segundo plano: eliminar, mover y copiar varios elementos; restaurar, eliminar y vaciar la
papelera.

El explorador manda **una** petición con todo lo elegido (``web/views/jobs.py``) y el servidor lo hace en un hilo
aparte, elemento a elemento, con su propia conexión a la base de datos y una copia de los ajustes de ese momento. La
página pregunta cómo va (``status``): una barra con cuántos lleva, el que está haciendo y los que no pudo, que se puede
dejar en segundo plano y seguir viendo en cualquier página, al cambiar de carpeta o al volver más tarde.

- Cada elemento hace lo mismo que si se hiciera solo: ``trash.delete_item`` (a la papelera, auditoría) o
  ``files.transfer_item`` (cuota, favoritos, enlaces, auditoría). Lo que no se puede se apunta y se sigue.
- **Cancelar** para antes del siguiente elemento (el que está a medias termina).
- **Se vuelve a comprobar** antes de cada elemento que la cuenta sigue activa y que sigue teniendo esas carpetas:
  si no, la tarea para (``stopped``).
- **Vaciar** (``empty``) no lleva la lista: recorre lo que la persona ve en la papelera (de una carpeta, con
  ``items = [carpeta]``) por tandas, sin leerlo todo, y deja una sola entrada de auditoría con cuántos.
- **Mantenimiento** (``maintenance``, solo administradores): «Ejecutar ahora» una o varias tareas de *Sistema →
  Mantenimiento* (:func:`create_maintenance`), una detrás de otra. Lo que cuenta cada tarea (``maintenance.Run``) es
  la barra (sin total, sin medida) y lo que encontró, el resultado; «Cancelar» para antes de la siguiente y, en las que
  saben parar a medias, también la que va.
- Las lleva el proceso que las hace: un reinicio del servicio las corta (lo hecho, hecho está). Con varios procesos se
  siguen y se cancelan desde cualquiera (``core/processes.py``). Como mucho
  :data:`MAX_RUNNING` por persona, y entre todas, las que diga ``server.jobs_at_once``: las demás esperan su turno
  (``core/workers.py``, ``waiting``). Las terminadas se guardan :data:`KEEP_SECONDS` para enseñar el resultado.

Un módulo por tema; este, solo reexporta lo que se usa desde fuera (``jobs.create``…):

* ``registry.py``    — las tareas: crearlas, verlas, cancelarlas, cuántas van
* ``items.py``       — hacer una (:func:`run`): elemento a elemento (eliminar, mover, copiar, restaurar, purgar) o
  la tarea entera de su clase
* ``empty.py``       — vaciar la papelera
* ``maintenance.py`` — ejecutar tareas de mantenimiento
* ``index.py``       — borrar el índice de Buscar
* ``dedupe.py``      — quedarse con una copia de cada grupo de duplicados
* ``orphans.py``     — eliminar una carpeta que no usa nadie de una ubicación
"""
from __future__ import annotations
from .registry import (  # noqa: F401
    _account,
    _JOBS,
    _LOCK,
    _log,
    _prune,
    ACTIONS,
    ask_to_stop,
    cancel,
    CANCELLED,
    clear_cache,
    create,
    discard,
    dismiss,
    DONE,
    everyone,
    FAILED,
    for_user,
    get,
    Job,
    JobError,
    KEEP_SECONDS,
    MAX_ITEMS,
    MAX_RUNNING,
    RUNNING,
    running,
    STOPPED,
    TRASH_ACTIONS,
    WHOLE_ACTIONS,
)
from .items import (  # noqa: F401
    _trash_item,
    run,
)
from .empty import (  # noqa: F401
    _empty,
)
from .maintenance import (  # noqa: F401
    create_maintenance,
)
from .index import (  # noqa: F401
    create_index_clear,
)
from .dedupe import (  # noqa: F401
    create_dedupe,
)
from .orphans import (  # noqa: F401
    create_orphan_delete,
)
