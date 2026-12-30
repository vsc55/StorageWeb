"""El identificador de este servidor: el mismo aunque cambien su dirección o su puerto, distinto en cada instalación.

Lo usan los clientes que sincronizan (la extensión de VS Code) para saber si una dirección nueva es el mismo
servidor o es otro: con el mismo, siguen donde lo dejaron; con otro, empiezan de cero y preguntan antes de tocar
nada. Va en cada respuesta de la unidad de red (cabecera ``X-StorageWeb-Server``).

Se toma de ``server.id`` (config.json o ``STORAGEWEB_SERVER__ID``) o, si no está, se genera al azar
la primera vez y se guarda en la base de datos (así viaja con una copia de seguridad restaurada en otra máquina).
"""
from __future__ import annotations

import os
import secrets

from . import state
from ..db.types import Connection
from ..db.connection import write_lock
from ..settings.env import env_name

STATE_KEY = "state:server_id"
HEADER = "X-StorageWeb-Server"


def server_id(conn: Connection, cfg: dict) -> str:
    """El identificador de este servidor: el de ``server.id`` o el que se generó la primera vez, que se guarda."""
    configured = (cfg.get("server") or {}).get("id") or ""
    if configured:
        return configured
    stored = state.get(conn, STATE_KEY) or {}
    if stored.get("id"):
        return stored["id"]
    with write_lock(conn, "server_id"):              # dos primeras peticiones a la vez: el mismo para las dos
        stored = state.get(conn, STATE_KEY) or {}
        if not stored.get("id"):
            stored = {"id": secrets.token_hex(16)}
            state.put(conn, STATE_KEY, stored)
    return stored["id"]


def origin(cfg: dict, environ=None) -> str:
    """De dónde sale: ``env`` (variable de entorno), ``file`` (config.json) o ``generated`` (al azar, en la base de
    datos)."""
    if not (cfg.get("server") or {}).get("id"):
        return "generated"
    return "env" if (os.environ if environ is None else environ).get(env_name("server.id")) else "file"
