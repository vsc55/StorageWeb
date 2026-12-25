"""Una notificación de ejemplo de cualquier evento (``/_dev/notify``): se escribe por ``delivery.send`` en la bandeja
de correo de prueba (no con ella apagada).
"""
from __future__ import annotations

from flask import current_app, g, jsonify, request

from ... import clock
from .common import _state, bp


def _sample_row(event, user) -> dict:
    """Una fila de la cola como la que dejaría ``event`` de verdad, con datos de ejemplo."""
    from ...audit_levels import level_of  # noqa: PLC0415
    now = clock.now_iso()
    who = user["username"] if user is not None else "ana"
    if event.key in ("alert", "alert_resolved"):
        payload = {"kind": "alert", "state": "resolved" if event.key == "alert_resolved" else "new",
                   "title": "Ejemplo: la copia automática lleva 3 días sin hacerse", "level": "warning",
                   "detail": "Revisa la carpeta de copias.", "page": "backups", "alert_since": now, "at": now}
    elif event.key == "link_expiring":
        payload = {"kind": "link_expiring", "name": "Informe 2026.pdf", "expires_at": clock.iso_in(days=2), "at": now,
                   "link_uid": "ejemplo"}
    elif event.key == "quota_near":
        payload = {"kind": "quota_near", "percent": 92, "used": 9_420_000_000, "limit": 10_240_000_000, "at": now}
    else:
        action = event.actions[0] if event.actions else event.key
        payload = {"kind": "audit", "audit_row": {"at": now, "level": level_of(action, ""), "username": who, "action": action,
                                              "target": "home:/Proyectos/informe.pdf", "ip": "192.0.2.10",
                                              "detail": "ejemplo"}}
    return {"id": 0, "event": event.key, "audience": "user" if event.personal else "admin", "user_id": None,
            "tries": 0, "created_at": now, "payload": payload}


@bp.get("/_dev/notify")
def notify_events():
    from ...core.notifications.events import EVENTS  # noqa: PLC0415
    return jsonify(events=[{"key": e.key, "label": str(e.admin_label), "personal": e.personal} for e in EVENTS],
                   capture=_state["capture"])


@bp.post("/_dev/notify")
def notify_sample():
    """Escribe el aviso de ejemplo de un evento por cada canal y lo deja en el correo de prueba (sin enviar nada)."""
    from ...core.notifications import delivery  # noqa: PLC0415
    from ...core.notifications.events import BY_KEY  # noqa: PLC0415
    from ..background import notify_links  # noqa: PLC0415
    from ..context import get_db, settings  # noqa: PLC0415
    if not _state["capture"]:
        return jsonify(error="enciende el correo de prueba: si no, se enviaría de verdad"), 409
    event = BY_KEY.get(str((request.get_json(silent=True) or {}).get("event") or ""))
    if event is None:
        return jsonify(error="ese aviso no existe"), 404
    cfg = settings()
    row = _sample_row(event, g.get("user"))
    done, failed = [], {}
    for channel in ("email", "telegram", "teams", "webhook"):
        try:
            delivery.send(get_db(), cfg, channel, [row], notify_links(current_app, cfg),
                          to=["ejemplo@localhost"] if channel == "email" else None, kind="notification")
            done.append(channel)
        except Exception as exc:  # noqa: BLE001 (un canal que no sabe escribirlo no para los demás)
            failed[channel] = str(exc)[:200]
    return jsonify(done=done, failed=failed)
