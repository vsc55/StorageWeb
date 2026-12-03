"""API de administración: la seguridad (*Seguridad → Sesiones y tokens*, *Bloqueos de IP*, *Auditoría*).

    GET    /api/v1/admin/sessions                   las sesiones abiertas de todos
    DELETE /api/v1/admin/sessions/{sid}             cerrar una (la de esta petición, no)
    GET    /api/v1/admin/tokens                     los tokens de API de todos (sin el secreto)
    DELETE /api/v1/admin/tokens/{token_id}          revocar uno
    GET    /api/v1/admin/ip-rules[?kind=ban|allow]  las IP bloqueadas y las permitidas
    POST   /api/v1/admin/ip-rules                   bloquear (con minutos) o permitir siempre una IP o red
    DELETE /api/v1/admin/ip-rules/{rule_id}         quitar un bloqueo o un permiso
    GET    /api/v1/admin/audit[?user=&action=&level=&sort=&order=&limit=&offset=]   la auditoría, por páginas
    GET    /api/v1/admin/audit.csv[?user=&action=&level=]   exportarla en CSV
    POST   /api/v1/admin/audit/purge                borrar lo más viejo que la retención

Las sesiones y los tokens de una cuenta concreta, en ``/api/v1/admin/users/{uid}/…`` (``users.py``). Mismas funciones
que ``web/views/settings/sessions.py``, ``web/views/settings/ips.py`` y ``web/views/admin/audit.py``, y misma auditoría.
"""
from __future__ import annotations

from datetime import datetime, timezone

from flask import abort, g, request

from .....audit_levels import RANK
from .....core import ipban, maintenance, people
from .....db.repositories import api_tokens as token_repo, audit, ip_rules, sessions as session_repo
from .....i18n import _
from ....context import get_db, settings
from ....downloads import csv_response
from ....guards import audit_event, client_ip
from ..common import _int_arg, _json
from .common import _session, _token, admin_bp


# --------------------------------------------------------------------------- sesiones y tokens

@admin_bp.route("/sessions")
def sessions_list():
    return {"sessions": [_session(s) for s in session_repo.list_all(get_db())]}


@admin_bp.route("/sessions/<sid>", methods=["DELETE"])
def sessions_close(sid: str):
    row = session_repo.get(get_db(), sid)
    if row is None:
        abort(404)
    if sid == g.get("session_id"):
        abort(400, description=_("That is the session you are using."))
    session_repo.delete(get_db(), sid)
    owner = people.get_by_id(get_db(), row["user_id"])
    audit_event("session_closed", owner["username"] if owner else None, row["ip"])
    return "", 204


@admin_bp.route("/tokens")
def tokens_list():
    return {"tokens": [_token(t) for t in token_repo.list_all(get_db())]}


@admin_bp.route("/tokens/<int:token_id>", methods=["DELETE"])
def tokens_revoke(token_id: int):
    row = token_repo.get(get_db(), token_id)
    if row is None:
        abort(404)
    token_repo.delete(get_db(), token_id)
    owner = people.get_by_id(get_db(), row["user_id"])
    audit_event("api_token_revoked", owner["username"] if owner else None, row["name"])
    return "", 204


# --------------------------------------------------------------------------- bloqueos de IP

def _rule(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "network": r["network"], "reason": r["reason"],
            "automatic": bool(r["automatic"]), "created_by": r["created_by"], "created_at": r["created_at"],
            "expires_at": r["expires_at"]}


@admin_bp.route("/ip-rules")
def ip_rules_list():
    return {"rules": [_rule(r) for r in ip_rules.list_rules(get_db(), request.args.get("kind") or None)]}


@admin_bp.route("/ip-rules", methods=["POST"])
def ip_rules_add():
    """Bloquear (``kind: ban``, con ``minutes``; 0 = hasta quitarlo) o permitir siempre (``allow``) una IP o red."""
    data = _json()
    kind, reason = data.get("kind"), str(data.get("reason") or "")
    if kind not in ("ban", "allow"):
        abort(400, description=_("«kind» must be «ban» or «allow»."))
    minutes = data.get("minutes", 0)
    if not isinstance(minutes, int) or minutes < 0:
        abort(400, description=_("«minutes» must be a whole number (0 = until removed)."))
    try:
        if kind == "ban":
            net = ipban.ban(get_db(), str(data.get("network") or ""), by=g.user["username"], reason=reason,
                            minutes=minutes, current_ip=client_ip())
            audit_event("ip_banned", net, f"manual:{reason}"[:200])
        else:
            net = ipban.allow(get_db(), str(data.get("network") or ""), by=g.user["username"], reason=reason)
            audit_event("ip_allowed", net, reason[:200] or None)
    except ipban.IPBanError as exc:
        abort(400, description=str(exc))
    rule = next(r for r in ip_rules.list_rules(get_db(), kind) if r["network"] == net)
    return _rule(rule), 201


@admin_bp.route("/ip-rules/<int:rule_id>", methods=["DELETE"])
def ip_rules_remove(rule_id: int):
    rule = ipban.remove(get_db(), rule_id)
    if rule is None:
        abort(404)
    audit_event("ip_unbanned" if rule["kind"] == "ban" else "ip_allow_removed", rule["network"])
    return "", 204


# --------------------------------------------------------------------------- auditoría

def _audit_filters() -> dict:
    args = request.args
    level = args.get("level") or None
    if level is not None and level not in RANK:
        abort(400, description=_("«level» must be one of: %(names)s.", names=", ".join(RANK)))
    # De quién: ``user_uid`` (una cuenta: todo lo suyo, también con el nombre de antes) o ``user`` (un nombre; si
    # es el de una cuenta, esa cuenta)
    username, user_uid = people.filter_of(get_db(), uid=args.get("user_uid") or None, name=args.get("user") or None)
    return {"username": username, "user_uid": user_uid, "action": args.get("action") or None,
            "min_level": None if level == "debug" else level}


@admin_bp.route("/audit")
def audit_list():
    filters, conn = _audit_filters(), get_db()
    sort = request.args.get("sort", "ts")
    if sort not in audit.SORTS:
        abort(400, description=_("«sort» must be one of: %(keys)s.", keys=", ".join(audit.SORTS)))
    total = audit.count(conn, **filters)
    offset, limit = _int_arg("offset", 0, total), _int_arg("limit", 100, 1000)
    rows = audit.recent(conn, limit=limit, offset=offset, sort=sort,
                        descending=request.args.get("order", "desc") == "desc", **filters)
    return {"total": total, "offset": offset, "events": [
        {k: r[k] for k in ("id", *audit.CSV_COLUMNS)} for r in rows]}


@admin_bp.route("/audit.csv")
def audit_csv():
    rows = audit.recent(get_db(), limit=1_000_000, **_audit_filters())
    audit_event("audit_exported", None, f"{len(rows)} rows")
    return csv_response(list(audit.CSV_COLUMNS), audit.csv_cells(rows),
                        f"storageweb-audit-{datetime.now(timezone.utc):%Y%m%d-%H%M}.csv")


@admin_bp.route("/audit/purge", methods=["POST"])
def audit_purge():
    """Borra lo más antiguo que la retención (``maintenance.audit_retention_days``; sin ella, 400)."""
    days = int(settings()["maintenance"]["audit_retention_days"] or 0)
    if not days:
        abort(400, description=_("Set the audit retention first."))
    removed = maintenance.purge_audit(get_db(), days)
    audit_event("audit_purged", None, str(removed))
    return {"removed": removed}
