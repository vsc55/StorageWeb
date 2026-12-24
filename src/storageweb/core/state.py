"""El estado interno de StorageWeb (tabla ``settings``, clave → JSON): la única puerta a ``db/repositories/settings``
desde core y la web (``tests/unit/test_data_doors.py``; la capa de ajustes, por debajo de core, lo usa por su cuenta).

No son ajustes (esos van en ``settings_values``): es lo que StorageWeb recuerda entre arranques, cada cosa en su clave,
escrita y leída por el módulo que la lleva: ``state:maintenance`` (core/maintenance), el identificador del servidor
(core/server_id), el último inicio de sesión de cada método (core/accounts), la cuenta de Microsoft 365 del correo
(core/notifications/m365)…"""
from __future__ import annotations

from ..db.repositories import settings as repo

get = repo.get                # el valor de una clave (None si no hay)
get_many = repo.get_many      # los de varias claves en una consulta: {clave: valor}
put = repo.put                # guardarlo entero (``username``: quién, para el historial)
revision = repo.revision      # cuántas veces cambió (para saber si lo que hay en memoria sigue valiendo)
info = repo.info              # la fila: valor, revisión, cuándo y quién
delete = repo.delete          # borrarla (True si estaba)
