"""Las sesiones abiertas (tabla ``sessions``): la única puerta a ``db/repositories/sessions``. Nada más de la aplicación
(la web, la CLI, el resto de core) importa ese repositorio (``tests/unit/test_data_doors.py``). Lo que enseña
*Personas → Sesiones y tokens* (su estado, cómo entró cada una, las cifras) lo prepara ``core/sessions/page.py``.

Una sesión es una fila con su id (el ``sid`` de la cookie firmada) que se borra al cerrarla: ``web/guards`` la abre y la
comprueba en cada petición, *Mi perfil* y *Sesiones y tokens* las listan y las cierran, la tarea de mantenimiento quita
las caducadas y desactivar una cuenta o restaurar una copia las cierra todas. Lo que hay que hacer con ellas es leer y
borrar sin más reglas, así que aquí están las del repositorio con el mismo nombre, y la tarea que cierra las caducadas."""
from __future__ import annotations

from .. import maintenance
from ...clock import iso_ago
from ...db.types import Connection
from ...db.repositories import sessions as repo
from ...i18n import N_, _l


create = repo.create                          # abrir (al iniciar sesión)
get = repo.get                                # la de una cookie (None: ya se cerró)
touch = repo.touch                            # última vez vista y su dirección
list_all = repo.list_all                      # todas, o las de una persona (``user_id``)
count_for_user = repo.count_for_user
count = repo.count                            # cuántas abiertas (las métricas)
count_people_since = repo.count_people_since  # cuántas personas las han usado desde un momento
delete = repo.delete                          # cerrar una
delete_for_user = repo.delete_for_user        # cerrar las de una persona (``keep``: menos la actual)
delete_by_provider_sid = repo.delete_by_provider_sid   # cierre de sesión desde el proveedor (front-channel)
delete_idle = repo.delete_idle                # las caducadas (tarea de mantenimiento)
delete_all = repo.delete_all                  # todas (restaurar una copia, el rescate de la CLI)


@maintenance.task("session_cleanup", minutes=60, order=10, icon="logout", topic="access", details_page="sessions",
                  label=_l("Close expired sessions"),
                  hint=_l("Removes the sessions that went past their lifetime."))
def _close_idle_sessions(conn: Connection, cfg: dict, run: maintenance.Run) -> None:
    max_hours = cfg["session"].get("max_hours") or 0
    closed = delete_idle(conn, iso_ago(hours=cfg["session"]["idle_hours"]),
                         iso_ago(hours=max_hours) if max_hours else None)
    run.figure("closed", closed, N_("Expired sessions closed"), "fixed")
