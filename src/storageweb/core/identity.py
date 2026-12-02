"""El identificador de este servidor: el mismo aunque cambien su dirección o su puerto, distinto en cada instalación.

Lo usan los clientes que sincronizan (la extensión de VS Code) para saber si una dirección nueva es el mismo
servidor o es otro: con el mismo, siguen donde lo dejaron; con otro, empiezan de cero y preguntan antes de tocar
nada. Va en cada respuesta de la unidad de red (cabecera ``X-StorageWeb-Server``).

Se toma de ``server.instance_id`` (config.json o ``STORAGEWEB_SERVER__INSTANCE_ID``) o, si no está, se genera al azar
la primera vez y se guarda en la base de datos (así viaja con una copia de seguridad restaurada en otra máquina).
"""
from __future__ import annotations

import os
import secrets
from sqlite3 import Connection

from ..db.repositories import settings as settings_repo
from ..settings.env import env_name

STATE_KEY = "state:server_id"
HEADER = "X-StorageWeb-Server"


def server_id(conn: Connection, cfg: dict) -> str:
    configured = (cfg.get("server") or {}).get("instance_id") or ""
    if configured:
        return configured
    stored = settings_repo.get(conn, STATE_KEY) or {}
    if stored.get("id"):
        return stored["id"]
    new = secrets.token_hex(16)
    settings_repo.put(conn, STATE_KEY, {"id": new})
    return new


def origin(cfg: dict, environ=None) -> str:
    """De dónde sale: ``env`` (variable de entorno), ``file`` (config.json) o ``generated`` (al azar, en la base de
    datos)."""
    if not (cfg.get("server") or {}).get("instance_id"):
        return "generated"
    return "env" if (os.environ if environ is None else environ).get(env_name("server.instance_id")) else "file"
