"""API de administración: los grupos y sus miembros (*Personas → Grupos*) y su acceso a las carpetas compartidas (la
matriz de accesos).

    GET    /api/v1/admin/groups[?q=&source=&enabled=&limit=&offset=]   los grupos, con cuántos miembros
    POST   /api/v1/admin/groups                      crear un grupo (con su rol y su cuota, si se quiere)
    GET    /api/v1/admin/groups/{uid}                uno, con sus miembros y sus carpetas compartidas
    PATCH  /api/v1/admin/groups/{uid}                cambiarlo (también activar/desactivar, rol y cuota)
    DELETE /api/v1/admin/groups/{uid}                eliminarlo (personas y archivos no se tocan)
    GET    /api/v1/admin/groups/{uid}/members        sus miembros (``origin``: manual o sync)
    POST   /api/v1/admin/groups/{uid}/members        añadir a alguien (``{"user": uid o nombre}``)
    PUT    /api/v1/admin/groups/{uid}/members        dejar exactamente estos miembros
    DELETE /api/v1/admin/groups/{uid}/members/{user_uid}   quitar a alguien
    PUT    /api/v1/admin/groups/{uid}/access         su acceso a carpetas compartidas (none, read, write)

Las mismas funciones que ``web/views/groups.py`` (``core/groups``: el grupo de serie ``admins`` no cambia, un grupo
nunca hace administradores) y la misma auditoría.
"""
from __future__ import annotations

from flask import abort, g, request, url_for

from .....core import groups as group_core
from .....core import people
from .....core.audit.details import detail_of
from .....i18n import _
from .....settings.layers import CONFIG_ORIGINS, runtime_view
from ....context import get_db, runtime, settings
from ....forms import yes_no
from ....guards import audit_event, deny
from ..common import _json
from .common import _flag, _page, _save, _user_or_404, _user_ref, admin_bp


def _group(row) -> dict:
    """Un grupo para la API (``members``: cuántos, en las listas)."""
    keys = row.keys()
    return {"uid": row["uid"], "label": group_core.label(row), "description": group_core.description(row),
            "source": row["source"], "external_id": row["external_id"], "builtin": bool(row["builtin"]),
            "enabled": bool(row["enabled"]), "role": row["role"],
            "home_quota_mb": (settings()["quotas"].get("group_quotas") or {}).get(row["uid"]),
            **({"member_count": row["member_count"]} if "member_count" in keys else {})}


def _member(m) -> dict:
    keys = m.keys()
    return {"uid": m["uid"], "username": m["username"], "display_name": m["display_name"],
            **({"origin": m["origin"]} if "origin" in keys else {})}


def _shares_of(group) -> list[dict]:
    """Las carpetas compartidas a las que da acceso el grupo, y cuánto (``access_level``: ``read`` o ``write``)."""
    return [{"uid": s["uid"], "address": s["address"], "label": s.get("label") or "", "access_level": s["access_level"]}
            for s in group_core.shares_of(group, settings()["storage"]["shares"])]


def _group_or_404(uid: str):
    row = group_core.get_by_uid(get_db(), uid)
    if row is None:
        abort(404, description=_("Group not found"))
    return row


def _save_quota(name: str, value) -> None:
    """La cuota de las carpetas personales de sus miembros (``quotas.group_quotas``; ``None`` = sin la suya)."""
    if value is not None and (not isinstance(value, int) or value < 0):
        abort(400, description=_("«home_quota_mb» must be a whole number of MB or null."))
    from ....views.groups import _save_group_quota  # noqa: PLC0415 (la misma que la página)
    try:
        _save_group_quota(name, "" if value is None else str(value))
    except group_core.GroupError as exc:
        abort(400, description=exc.message)


def _set_role(row, role) -> None:
    try:
        changed = group_core.set_role(get_db(), row, role or None, g.user["username"])
    except group_core.GroupError as exc:
        abort(400, description=exc.message)
    if changed:
        audit_event("group_role_changed", group_core.label(row), detail_of(role=role or "none"))


@admin_bp.route("/groups")
def groups_list():
    args = request.args
    rows = group_core.list_all(get_db(), args.get("q", "").strip(), source=args.get("source") or None,
                               enabled=yes_no("enabled"))
    page, total, offset = _page(list(rows))
    return {"total": total, "offset": offset, "groups": [_group(r) for r in page]}


@admin_bp.route("/groups", methods=["POST"])
def groups_create():
    data, conn = _json(), get_db()
    try:
        group_id = group_core.create_group(conn, label=str(data.get("label") or ""),
                                           description=str(data.get("description") or ""),
                                           source=str(data.get("source") or group_core.LOCAL),
                                           external_id=data.get("external_id"))
    except group_core.GroupError as exc:
        abort(400, description=exc.message)
    row = group_core.get_by_id(conn, group_id)
    audit_event("group_created", group_core.label(row), detail_of(source=row["source"], external_id=row["external_id"]))
    if data.get("role"):
        _set_role(row, data["role"])
    if "home_quota_mb" in data:
        _save_quota(row["uid"], data["home_quota_mb"])
    row = group_core.get_by_id(conn, group_id)
    return _group(row), 201, {"Location": url_for("api_v1_admin.groups_get", uid=row["uid"])}


@admin_bp.route("/groups/<uid>")
def groups_get(uid: str):
    row = _group_or_404(uid)
    return {**_group(row), "members": [_member(m) for m in group_core.members(get_db(), row)],
            "shares": _shares_of(row)}


@admin_bp.route("/groups/<uid>", methods=["PATCH"])
def groups_update(uid: str):
    conn = get_db()
    row, data = _group_or_404(uid), _json()
    try:
        if {"label", "description", "source", "external_id"} & data.keys():
            group_core.update_group(conn, row, label=str(data.get("label", row["label"]) or ""),
                                    description=str(data.get("description", row["description"]) or ""),
                                    source=str(data.get("source", row["source"])),
                                    external_id=data.get("external_id", row["external_id"]))
            audit_event("group_updated", group_core.label(row), detail_of(
                source=data.get("source", row["source"]), external_id=data.get("external_id", row["external_id"])))
        enabled = _flag(data, "enabled")
        if enabled is not None and group_core.set_enabled(conn, row, enabled):
            audit_event("group_enabled" if enabled else "group_disabled", group_core.label(row))
    except group_core.GroupError as exc:
        abort(400, description=exc.message)
    if "role" in data:
        _set_role(row, data["role"])
    if "home_quota_mb" in data:
        _save_quota(row["uid"], data["home_quota_mb"])
    return _group(group_core.get_by_id(conn, row["id"]))


@admin_bp.route("/groups/<uid>", methods=["DELETE"])
def groups_delete(uid: str):
    row = _group_or_404(uid)
    try:
        group_core.delete_group(get_db(), row)
    except group_core.GroupError as exc:
        abort(400, description=exc.message)
    try:
        from ....views.groups import _save_group_quota  # noqa: PLC0415
        _save_group_quota(row["uid"], "")     # su cuota ya no aplica a nadie
    except group_core.GroupError:
        pass                                   # fijada en config.json: un grupo que no existe no da cuota a nadie
    audit_event("group_deleted", group_core.label(row))
    return "", 204


@admin_bp.route("/groups/<uid>/members")
def groups_members(uid: str):
    return {"members": [_member(m) for m in group_core.members(get_db(), _group_or_404(uid))]}


@admin_bp.route("/groups/<uid>/members", methods=["POST"])
def groups_members_add(uid: str):
    """Añade a alguien (``{"user": uid o nombre}``)."""
    row = _group_or_404(uid)
    person = _user_ref(_json().get("user"))
    try:
        group_core.add_member(get_db(), row, person)
    except group_core.GroupError as exc:
        abort(400, description=exc.message)
    audit_event("group_member_added", group_core.label(row), detail_of(member=person["username"]))
    return {"members": [_member(m) for m in group_core.members(get_db(), row)]}, 201


@admin_bp.route("/groups/<uid>/members/<user_uid>", methods=["DELETE"])
def groups_members_remove(uid: str, user_uid: str):
    row = _group_or_404(uid)
    person = _user_or_404(user_uid)
    try:
        group_core.remove_member(get_db(), row, person, g.user)
    except group_core.GroupError as exc:
        abort(400, description=exc.message)
    audit_event("group_member_removed", group_core.label(row), detail_of(member=person["username"]))
    return "", 204


@admin_bp.route("/groups/<uid>/members", methods=["PUT"])
def groups_members_replace(uid: str):
    """Deja exactamente estas personas como miembros (``{"users": [uid o nombre…]}``): añade las que faltan y quita
    las que sobran. Lo que no se puede (un miembro que viene del proveedor…) va en ``errors`` sin parar lo demás."""
    row = _group_or_404(uid)
    wanted_refs = _json().get("users")
    if not isinstance(wanted_refs, list):
        abort(400, description=_("«users» must be a list."))
    wanted = {p["id"]: p for p in (_user_ref(ref) for ref in wanted_refs)}
    current = {m["id"]: m for m in group_core.members(get_db(), row)}
    added, removed, errors = [], [], []
    for user_id, person in wanted.items():
        if user_id not in current:
            try:
                group_core.add_member(get_db(), row, person)
                audit_event("group_member_added", group_core.label(row), detail_of(member=person["username"]))
                added.append(person["username"])
            except group_core.GroupError as exc:
                errors.append({"username": person["username"], "error": exc.message})
    for user_id in current:
        if user_id not in wanted:
            person = people.get_by_id(get_db(), user_id)
            try:
                group_core.remove_member(get_db(), row, person, g.user)
                audit_event("group_member_removed", group_core.label(row), detail_of(member=person["username"]))
                removed.append(person["username"])
            except group_core.GroupError as exc:
                errors.append({"username": person["username"], "error": exc.message})
    return {"added": added, "removed": removed, "errors": errors}


@admin_bp.route("/groups/<uid>/access", methods=["PUT"])
def groups_access_set(uid: str):
    """Su acceso a carpetas compartidas: ``{"shares": {"<uid de la carpeta>": "read", …}}`` (``none``, ``read`` o
    ``write``; las demás no cambian). Como la matriz de accesos de la web; las de config.json, 409."""
    row = _group_or_404(uid)
    wanted = _json().get("shares")
    if not isinstance(wanted, dict):
        abort(400, description=_("«shares» must be an object: {share uid: none|read|write}."))
    shares = runtime_view(settings())["storage"]["shares"]
    by_uid = {s["uid"]: s for s in shares}
    changes = []
    for share_uid, level in wanted.items():
        share = by_uid.get(str(share_uid).lower())
        if share is None:
            abort(404, description=_("Shared folder not found: %(name)s", name=share_uid))
        if share.get("origin") in CONFIG_ORIGINS:
            deny(409, "locked", runtime()._entity_lock_message("shares", share))
        try:
            shares = group_core.apply_access(shares, row, share["uid"], str(level))
        except group_core.GroupError as exc:
            abort(400, description=exc.message)
        changes.append(f"{group_core.label(row)}@{share['address']}:{level}")
    if changes:
        failed = _save({"storage": {"shares": shares}})
        if failed:
            return failed
        audit_event("group_access_updated", None, detail_of(access=", ".join(changes)[:500]))
    return {"shares": _shares_of(row)}
