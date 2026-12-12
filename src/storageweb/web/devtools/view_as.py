"""«Ver como» otro idioma (``?_lang=``, también el pseudoidioma), otra persona o un rol (``?_as=``: solo si quien
está de verdad es administrador), y simular lentitud o un fallo en las siguientes peticiones (``/_dev/simulate``).
"""
from __future__ import annotations

import time

from flask import abort, g, jsonify, request, session

from ... import i18n
from ..context import static_request
from .common import _lock, _state, bp
from .recorder import _dev_path


def _simulate() -> None:
    """Las siguientes peticiones (no las del panel ni los ficheros estáticos), más lentas o con un fallo."""
    if _dev_path() or not _state["times"]:
        return
    with _lock:
        if not _state["times"]:
            return
        _state["times"] -= 1
        delay, status = _state["delay_ms"], _state["status"]
    if delay:
        time.sleep(delay / 1000)
    if status:
        abort(status)


def _view_as() -> None:
    """«Ver como»: ``?_lang=xx`` otro idioma; ``?_as=user:<uid>`` otra persona o ``?_as=role:<clave>`` un rol (solo si
    quien está de verdad es administrador); ``off`` lo quita. Se recuerda en la sesión. Va después de
    ``guards.load_current_user`` y ``select_locale``: cambia la persona y el idioma que eligieron."""
    if static_request():
        return
    wanted = request.args.get("_lang")
    if wanted == "off":
        session.pop("sw_dev_lang", None)
    elif i18n.normalize(wanted):
        session["sw_dev_lang"] = i18n.normalize(wanted)
    elif wanted == "pseudo":
        session["sw_dev_lang"] = "pseudo"
    forced = session.get("sw_dev_lang")
    if forced and g.get("locale_token") is not None:
        i18n.reset_locale(g.locale_token)
        # el pseudo-idioma: los textos del inglés, cambiados (se ve lo que no pasa por la traducción)
        g.locale_token = i18n.set_locale("en" if forced == "pseudo" else forced)
        if forced == "pseudo":
            g.sw_pseudo = i18n.set_pseudo(True)
    real = g.get("user")
    who = request.args.get("_as")
    if who == "off":
        session.pop("sw_dev_as", None)
    elif who and real is not None and real["role"] == "admin":
        session["sw_dev_as"] = who
    spec = session.get("sw_dev_as")
    if not spec or real is None or real["role"] != "admin":
        return
    from ...core import people as people_core  # noqa: PLC0415
    from ..context import get_db  # noqa: PLC0415
    kind, _, value = spec.partition(":")
    if kind == "role":
        user = dict(real)
        user["role"] = value
        label = f"rol {value}"
    else:
        found = people_core.get_by_uid(get_db(), value)
        if found is None:
            session.pop("sw_dev_as", None)
            return
        user, label = found, found["username"]
    g.user = user
    g.sw_dev_as = {"spec": spec, "label": label, "real": real["username"]}


@bp.post("/_dev/simulate")
def simulate():
    """Las siguientes ``times`` peticiones: ``delay_ms`` más lentas y, con ``status``, ese error."""
    body = request.get_json(silent=True) or {}
    with _lock:
        _state["delay_ms"] = max(0, min(int(body.get("delay_ms") or 0), 30000))
        _state["status"] = int(body.get("status") or 0) if int(body.get("status") or 0) in (400, 403, 404, 409, 500, 502, 503) else 0
        _state["times"] = max(0, min(int(body.get("times") or 0), 20))
    return jsonify(simulate=dict(_state))
