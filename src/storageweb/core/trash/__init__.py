"""Papelera: borrar se puede deshacer.

Borrar (web, unidad de red, VS Code) **mueve** el archivo o la carpeta, con todo lo de dentro, a
``.sw-trash/<ab>/<uid>/<nombre>`` en la misma carpeta de StorageWeb (personal o compartida) y lo apunta en la tabla
``trash``. En el disco, SMB, SFTP, FTP y WebDAV es un renombrado; en S3 y Azure, copiar y borrar cada
objeto (``Backend.slow_move``: se avisa). ``.sw-trash`` no existe para nadie: ``storage.is_hidden`` la trata como
oculta (ni se lista, ni se abre, ni se crea), también por la unidad de red y los enlaces.

- **Quién la ve** (permiso ``view_trash`` del rol; los administradores, todas): lo borrado en su carpeta personal y, en
  las compartidas, lo que borró él mismo. Lo que ve lo puede restaurar y eliminar para siempre.
- **Restaurar** vuelve a su sitio (creando las carpetas que falten); si ya hay algo con ese nombre, se elige:
  conservar los dos (``nombre (restaurado).ext``) o reemplazar (lo que hay va a la papelera).
- **Lo que acompaña**: las estrellas (de todos) se apartan y vuelven al restaurar; los enlaces para compartir quedan
  quitados (no reviven); «Recientes» lo marca «En la papelera» (:func:`recent_states`).
- **Cuota** (``trash.counts_quota``, apagado de serie): si no cuenta, borrar libera la cuota y restaurar necesita
  que quepa.
- **Limpieza** (tarea ``trash_cleanup``, cada hora): lo borrado hace más de ``trash.keep_days`` días y, mientras la
  papelera de una carpeta pase de ``trash.max_percent`` (de su cuota; sin cuota, de su almacenamiento) o de
  ``trash.max_mb``, lo más antiguo. Todo a 0: no se elimina nada solo.
- **Comprobación** (tarea ``trash_check``, una vuelta completa al día, por pasadas de :data:`TASK_SECONDS` que
  siguen donde se quedó la anterior): lo apuntado que ya no está (alguien lo borró a mano) sale de la papelera, y lo
  que hay en ``.sw-trash/`` sin apuntar (p. ej. tras restaurar una copia de la base de datos) se recupera como una
  entrada más. Si el almacenamiento no responde o la carpeta no está, no se toca nada.
- **Muchos elementos**: ``.sw-trash/<ab>/<uid>`` (por los dos primeros caracteres del uid: nunca millones de carpetas
  en un mismo sitio); la página va por trozos ordenados en la
  base de datos; los totales de cada sitio están en ``trash_usage`` (disparadores); la limpieza va por tandas con un
  tiempo máximo; y una carpeta enorme se mide al borrarla como mucho :data:`MEASURE_SECONDS` (``size_complete`` = 0:
  «al menos») y la tarea ``trash_measure`` termina de medirla.
- Sin papelera (``trash.enabled``, ``trash.home_enabled``, ``storage.shares[].trash_enabled``), borrar elimina al momento; queda una
  fila ``purged`` para que «Recientes» no enseñe lo que ya no existe.

Un módulo por tema; aquí se reúne lo que usa el resto de StorageWeb (``trash.discard(...)``, ``trash.visible(...)``…):

- :mod:`.common`: ajustes, constantes, errores y dónde está cada cosa dentro de ``.sw-trash``.
- :mod:`.deleting`: borrar (a la papelera o para siempre) y «Eliminar» con varios.
- :mod:`.listing`: quién ve qué, cómo se enseña cada fila y lo de dentro de una carpeta borrada.
- :mod:`.restoring`: restaurar y eliminar para siempre.
- :mod:`.limits`: límites, limpieza (``trash_cleanup``), los resúmenes y el aviso de casi llena.
- :mod:`.checking`: la comprobación (``trash_check``) y terminar de medir (``trash_measure``).
- :mod:`.recent`: lo borrado en «Recientes».

Para sustituir algo en un test, hay que hacerlo en el módulo donde vive (p. ej. ``limits.size_limit``): cambiarlo
aquí no cambia lo que llaman los demás módulos.
"""
from __future__ import annotations

from .checking import _check_task, _measure_task, check, measure_pending
from .common import (ADOPT_AFTER_SECONDS, LISTING_BATCH, CHECK_HOURS, CHECK_CURSOR_KEY, HOME, RESTORE_KEEP, MB,
                     MEASURE_SECONDS, MEASURE_CURSOR_KEY,
                     MEASURE_TASK_SECONDS, NEAR_LIMIT, PREFIXES, PURGE_REASONS, RESTORE_REPLACE, TASK_SECONDS, TrashConflict,
                     TrashError, _late, counts_quota, enabled_for, kind_of, section, shard_of, slow, slow_location)
from .deleting import can_skip, delete_item, discard
from .limits import _cheap_limit, _enforce_size, cleanup, overview, size_limit, summary, totals_by_root
from .listing import (browse, can_download, can_see, clean_sub, describe, download_target, each_visible, find,
                      folder_label, folders, place_folders, place_root, roots_cache, scope, sort_entries, visible,
                      SORTS)
from .recent import recent_states
from .restoring import can_replace, purge, restore, restore_to, restored_label

__all__ = [
    "ADOPT_AFTER_SECONDS", "LISTING_BATCH", "CHECK_HOURS", "CHECK_CURSOR_KEY", "HOME", "RESTORE_KEEP", "MB",
    "MEASURE_SECONDS", "MEASURE_CURSOR_KEY",
    "MEASURE_TASK_SECONDS", "NEAR_LIMIT", "PREFIXES", "PURGE_REASONS", "RESTORE_REPLACE", "TASK_SECONDS", "TrashConflict",
    "SORTS", "TrashError", "_check_task", "_cheap_limit", "_enforce_size", "_late", "_measure_task", "browse", "can_download",
    "can_replace", "can_see", "can_skip", "check", "clean_sub", "cleanup", "counts_quota", "delete_item", "describe", "discard",
    "download_target", "each_visible", "enabled_for", "find", "folder_label", "folders", "kind_of", "place_folders", "measure_pending",
    "overview", "place_root", "purge", "recent_states", "restore", "restore_to", "restored_label", "roots_cache",
    "scope", "section", "shard_of", "size_limit", "slow", "totals_by_root", "slow_location", "sort_entries", "summary", "visible",
]
