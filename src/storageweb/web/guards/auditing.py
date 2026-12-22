"""Apuntar en la auditoría lo que hace quien pide (``audit_event``, también sin sesión; ``audit_path`` con la ruta de
un archivo, que además lo anota en «Recientes»), con el nombre del token si entró con uno.
"""
from __future__ import annotations

from flask import g, request

from ... import changes
from ...core import apps, audit, recent, storage
from ..context import get_db
from .common import client_agent, client_ip


def with_token(detail: str | None) -> str | None:
    """El detalle de la auditoría con el token de la petición al final (``… token=<nombre>``), si se hizo con
    uno: distingue VS Code («Visual Studio Code (equipo)»), un script o la unidad de red de cada equipo. Si lo hizo la
    extensión de VS Code, antes su marca (``app=vscode``, :data:`apps.EXTENSION_MARK`): sigue siendo suya aunque el
    token deje de existir o sea uno hecho a mano."""
    token = g.get("api_token")
    if token is None:
        return detail
    tail = f"token={token['name']}"
    if apps.is_extension_agent(client_agent()):
        tail = f"{apps.EXTENSION_MARK} {tail}"
    return f"{detail} {tail}" if detail else tail


def audit_event(action: str, target: str | None = None, detail: str | None = None, *, username: str | None = None,
                level: str | None = None, target_uid: str | None = None) -> None:
    """Registra en la auditoría una acción del usuario de la petición (con su IP y, si lo hay, su token), por su nombre
    y su cuenta. Sin sesión (la pantalla de entrada), ``username`` o nadie. ``target_uid``: la cuenta a la que le pasa,
    cuando ya no se puede buscar por su nombre (una cuenta borrada); si no, la busca ``audit.log``."""
    user = g.get("user")
    mine = user is not None and not username
    audit.log(get_db(), action, target, username=username or (user["username"] if user is not None else None),
              user_uid=user["uid"] if mine else None, target_uid=target_uid, ip=client_ip(),
              detail=with_token(detail), level=level)


def audit_path(action: str, root: dict | str, rel: str, detail: str | None = None) -> None:
    """:func:`audit_event` de una operación sobre una ruta: el objetivo es ``<dirección>:/<ruta>`` (``root``: la raíz
    o su nombre). «Recientes» y las páginas en vivo, por su clave (``root["key"]``: lo que se guarda)."""
    name = root if isinstance(root, str) else root["address"]
    key = root if isinstance(root, str) else root.get("key", name)
    audit_event(action, f"{name}:/{rel}", detail)
    # «Recientes»: lo abierto, descargado, subido o editado desde la web (no la unidad de red, ni con un token, ni un
    # ZIP, que no es un archivo)
    if (action in recent.ACTIONS and request.blueprint != "dav" and g.get("api_token") is None
            and not str(detail or "").startswith(("webdav", "zip"))):
        recent.note(get_db(), g.get("user"), key, rel, action)
    # Las columnas Descargas y «Usado por ti» del explorador: su carpeta, al día (la personal, solo para su dueño)
    if action == "download" and g.get("user") is not None:
        changes.item_around(key, rel, g.user["id"] if key == storage.HOME else None)
