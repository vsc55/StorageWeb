"""API v1: lo que el servidor propone y obliga a las aplicaciones de StorageWeb que se conectan con él (hoy, la
extensión de Visual Studio Code: *Seguridad → VS Code*, ajustes ``vscode.*``), ya resuelto para quien
pregunta (lo de todo el mundo y, por encima, lo de sus grupos).

    GET    /api/v1/clients/{client}/settings        lo que el servidor propone y obliga a esa aplicación (y si se usa
                                                    solo: ``servers``)
"""
from __future__ import annotations

from flask import abort, g

from ....core import server_id, storage
from ....settings import vscode_client
from ...context import get_db, settings
from .common import bp


@bp.route("/clients/<client>/settings")
def client_settings(client: str):
    if client != "vscode":
        abort(404)
    cfg = settings()
    vscode = cfg["vscode"]
    proposed, required = vscode_client.resolve(vscode, storage.effective_groups(g.user))
    # Solo este servidor (y los permitidos, por su identificador): la extensión no lo usa junto a otros
    servers = {"exclusive": vscode["exclusive"], "allowed_ids": vscode["allowed_server_ids"] if vscode["exclusive"] else []}
    # La cuenta (su uid: el mismo aunque se renombre): la extensión la guarda con su conexión y nota si cambia
    return {"client": client, "server_id": server_id.server_id(get_db(), cfg),
            "user": {"uid": g.user["uid"], "username": g.user["username"]}, "proposed": proposed, "required": required,
            "servers": servers, "revision": vscode_client.revision({"proposed": proposed, "required": required, "servers": servers})}
