"""Abrir y cerrar la sesión de la web: su fila en ``sessions`` (cerrar una sesión = borrar la fila) y su id en la
cookie firmada.
"""
from __future__ import annotations

import secrets

from flask import request, session

from ...core import sessions
from ...db.connection import acting_as
from ..context import get_db
from .common import client_ip


def clear_session() -> None:
    """Vacía la sesión conservando el idioma y el tema elegidos (para que no cambien al entrar o salir)."""
    keep = {key: session[key] for key in ("locale", "theme") if session.get(key)}
    session.clear()
    session.update(keep)


def start_session(user, provider_sid: str | None = None) -> None:
    """``provider_sid``: la sesión del proveedor SSO (claim ``sid``), para su cierre de sesión de canal frontal."""
    clear_session()
    session.permanent = True
    session["user_id"] = user["id"]
    session["source"] = user["source"]
    with acting_as(user["id"], user["username"]):        # la abre quien entra (aún no es g.user)
        session["session_id"] = _new_session(user["id"], provider_sid)


def _new_session(user_id: int, provider_sid: str | None = None) -> str:
    session_id = secrets.token_urlsafe(24)
    sessions.create(get_db(), session_id, user_id, client_ip(), request.headers.get("User-Agent"), provider_sid)
    return session_id


def end_session() -> None:
    """Cierra la sesión actual (también en el servidor)."""
    session_id = session.get("session_id")
    if session_id:
        sessions.delete(get_db(), session_id)
    clear_session()


TOUCH_SECONDS = 60
