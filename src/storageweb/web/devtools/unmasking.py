"""Ver lo tapado: con el «Debugger PIN» de Werkzeug (o un código propio), un rato (``UNMASK_SECONDS``); y después,
un valor cada vez (``/_dev/reveal``), nunca en la página.
"""
from __future__ import annotations

import hmac
import re
import secrets
import time

from flask import Flask, jsonify, request, session

from .common import UNLOCK_TRIES, UNLOCK_WAIT_SECONDS, UNMASK_SECONDS, _unlock, bp
from .masking import _jsonable


def unmask_code() -> str:
    """El código de esta ejecución (``serve --dev`` lo escribe en la terminal)."""
    return _unlock["code"]


def _unmasked_until() -> float:
    until = float(session.get("sw_dev_unmask") or 0)
    return until if until > time.time() else 0.0


@bp.post("/_dev/unlock")
def unlock():
    """Con el código de la terminal, este navegador puede ver lo tapado (:data:`UNMASK_SECONDS`). Tras
    :data:`UNLOCK_TRIES` intentos mal, hay que esperar :data:`UNLOCK_WAIT_SECONDS` s."""
    now = time.time()
    if _unlock["until"] > now:
        return jsonify(error=f"demasiados intentos: espera {int(_unlock['until'] - now) + 1} s"), 429
    typed = str((request.get_json(silent=True) or {}).get("code") or "").strip().lower().replace("-", "")
    if not _unlock["code"] or not hmac.compare_digest(typed, _unlock["code"].replace("-", "")):
        _unlock["fails"] += 1
        if _unlock["fails"] >= UNLOCK_TRIES:
            _unlock.update(fails=0, until=now + UNLOCK_WAIT_SECONDS)
        return jsonify(error="ese no es (es el «Debugger PIN» de la terminal donde arrancaste serve --dev)"), 403
    _unlock["fails"] = 0
    session["sw_dev_unmask"] = now + UNMASK_SECONDS
    return jsonify(until=session["sw_dev_unmask"])


@bp.post("/_dev/lock")
def lock():
    session.pop("sw_dev_unmask", None)
    return jsonify(ok=True)


def _walk(root, path: str):
    """El valor en ``path`` (``a.b[2].c``; la primera parte puede llevar puntos o «:» si es una clave entera)."""
    if isinstance(root, dict) and path in root:
        return root[path]
    value = root
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            value = value[int(part[1:-1])]
        else:
            value = value[part]
    return value


@bp.post("/_dev/reveal")
def reveal():
    """Un valor tapado, tal cual: de la sesión de este navegador o de un ajuste (descifrado). Solo desbloqueado; no
    se guarda en la página (se pide al pulsarlo)."""
    if not _unmasked_until():
        return jsonify(locked=True), 403
    body = request.get_json(silent=True) or {}
    source, path = str(body.get("source") or ""), str(body.get("path") or "")
    try:
        if source == "session":
            value = _walk(dict(session), path)
        elif source == "settings":
            from ..context import settings  # noqa: PLC0415
            value = settings()
            for part in path.split("."):
                value = value[part]
        else:
            return jsonify(error="de ahí no se puede"), 400
    except (KeyError, IndexError, TypeError, ValueError):
        return jsonify(error="ya no está (la sesión o el ajuste cambiaron)"), 404
    return jsonify(value=_jsonable(value))


def _unlock_code(app: Flask) -> str:
    """El código para ver lo tapado: el PIN del depurador de Werkzeug (el que sale en la terminal como «Debugger
    PIN»: quien lo tiene ya puede ejecutar código en el servidor desde su consola, así que no da nada más) y, si está
    desactivado (``WERKZEUG_DEBUG_PIN=off``), uno propio, escrito en la terminal."""
    try:
        from werkzeug.debug import get_pin_and_cookie_name  # noqa: PLC0415
        pin = get_pin_and_cookie_name(app)[0]
    except Exception:  # noqa: BLE001 (sin el PIN, el código propio)
        pin = None
    if pin:
        print("\n  Panel DEV · para ver lo tapado, el «Debugger PIN» de Werkzeug (sale aquí mismo)\n", flush=True)
        return pin
    raw = secrets.token_hex(3)
    code = f"{raw[:3]}-{raw[3:]}"
    print(f"\n  Panel DEV · código para ver lo tapado: {code}\n", flush=True)
    return code
