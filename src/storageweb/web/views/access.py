"""Acceso → Carpetas compartidas (solo rol admin): cada carpeta con quién entra y con qué permiso.

Edita ``storage.shares`` como el resto de ajustes (se guarda la diferencia con config.json y se
aplica al guardar). La vista por grupos de lo mismo es la matriz de accesos (``access.matrix_view``).
"""
from __future__ import annotations

import copy

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for

from ...core import groups as group_core
from ...core import locations as location_core
from ...core import people as people_core
from ...core import named, quota, storage
from ...core import shares as share_core
from ...core.shares import page as share_page
from ...core import trash as trash_core
from ...i18n import _, _l, format_size, ngettext
from ... import uids
from ...core.audit.details import detail_of
from ...text import fold, initials
from ..context import external_url, get_db, runtime, settings
from ..guards import admin_required, audit_event
from .. import search
from ..forms import MAX_QUERY, checked, query_arg, remembered
from .settings.common import save_partial
from ...settings.layers import CONFIG_ORIGINS

bp = Blueprint("access", __name__, url_prefix="/admin/access")


_audit = audit_event


def _shares() -> list[dict]:
    return settings()["storage"]["shares"]


def _directory() -> dict:
    """Nombres visibles de grupos y usuarios para las entradas de acceso y las sugerencias."""
    rows = group_core.list_all(get_db())
    groups: dict[str, dict] = {}
    for row in rows:
        info = {"label": group_core.label(row), "source": row["source"], "member_count": row["member_count"],
                "enabled": bool(row["enabled"])}
        groups[row["uid"]] = info
        if row["external_id"]:
            groups[row["external_id"].lower()] = info
    refs = {ref for s in _shares() for ref in s["groups"] if ref not in groups}
    for ref, (source, name) in group_core.directory_lookup(settings(), sorted(refs)).items():
        groups[ref] = {"label": name, "source": source, "member_count": None}
    every = people_core.list_all(get_db())        # las personas, por su uid (lo que guardan los accesos)
    person_labels = {u["uid"]: people_core.shown_name(u) for u in every}
    accounts = {u["uid"]: {"email": u["email"] or "", "enabled": bool(u["enabled"])} for u in every}
    return {"groups": groups, "person_labels": person_labels, "people": accounts, "group_rows": rows}


def _people(share: dict) -> dict:
    """Quién entra de verdad (las cuentas habilitadas): por cada vía, quiénes entran por ella (``ways``: (tipo, ref) →
    filas) y, en total, cuántas con escritura y cuántas solo lectura (``write``, ``read``)."""
    ways: dict[tuple[str, str], list] = {}
    totals = {"write": 0, "read": 0}
    for user in people_core.list_all(get_db(), enabled=True):
        user_uid, ugroups = user["uid"], storage.effective_groups(user)
        level = storage.share_access(share, user_uid, ugroups)
        if level in totals:
            totals[level] += 1
        if "*" in share["users"]:
            ways.setdefault(("all", "*"), []).append(user)
        if user_uid in share["users"]:
            ways.setdefault(("user", user_uid), []).append(user)
        for ref in ugroups.intersection(share["groups"]):
            ways.setdefault(("group", ref), []).append(user)
    return {"ways": ways, **totals}


def _describe(share: dict, directory: dict, people: dict | None = None) -> list[dict]:
    """Las vías de acceso de la carpeta, listas para la tabla: nombre, de qué tipo, el detalle (miembros, correo,
    origen) y quiénes entran por ella (``people``, de :func:`_people`)."""
    result = []
    for entry in share_core.entries(share):
        if entry["kind"] == "group":
            info = directory["groups"].get(entry["ref"])
            entry = {**entry, "label": info["label"] if info else entry["ref"], "known": bool(info),
                     "source": info["source"] if info else "", "enabled": info.get("enabled", True) if info else True}
        elif entry["kind"] == "user":
            person = directory["people"].get(entry["ref"])
            entry = {**entry, "label": directory["person_labels"].get(entry["ref"], entry["ref"]),
                     "known": entry["ref"] in directory["person_labels"], "email": person["email"] if person else "",
                     "enabled": person["enabled"] if person else True}
        else:
            entry = {**entry, "label": _("All users"), "known": True, "enabled": True}
        entry["initials"] = "✱" if entry["kind"] == "all" else initials(entry["label"])
        if people is not None:
            entry["people"] = people["ways"].get((entry["kind"], entry["ref"]), [])
        result.append(entry)
    return result


def _form_share(original: dict | None) -> dict:
    """La carpeta tal como viene del formulario (sin validar: lo hace el cargador de ajustes)."""
    f = request.form
    items = [{"kind": k, "ref": r, "access_level": lv}
             for k, r, lv in zip(f.getlist("entry_kind"), f.getlist("entry_ref"), f.getlist("entry_access_level"),
                                strict=False)
             if lv != "none"]
    if f.get("add_ref", "").strip() or f.get("add_kind") == "all":
        kind, ref = f.get("add_kind", "group"), f.get("add_ref", "").strip()
        if kind == "user" and not uids.is_uuid(ref):        # sin JS se escribe su nombre: se guarda su uid
            person = people_core.get_by_username(get_db(), ref)
            ref = person["uid"] if person else ref
        items.append({"kind": kind, "ref": ref, "access_level": f.get("add_access_level", "write")})
    # Su uid: el de siempre si ya existe; uno nuevo y aleatorio si se crea. Su dirección se puede cambiar; una nueva
    # sin dirección la saca de su nombre visible (el JavaScript la va rellenando, esto es lo que hace sin él)
    uid, label = original["uid"] if original else uids.new(), f.get("label", "").strip()
    address = f.get("address", original["address"] if original else "").strip()
    if not address and original is None:
        address = share_core.address_for(label, _shares())
    base = {"uid": uid, "address": address,
            "label": label, "location_uid": f.get("location_uid", "").strip(),
            "path": f.get("path", "").strip(),
            "read_only": checked("read_only"),
            "trash_enabled": checked("trash_enabled"),
            "quota_mb": f.get("quota_mb", "").strip() or 0}  # lo valida el cargador de ajustes
    return share_core.with_entries(base, items)


def entity_lock(kind: str, item: dict | None) -> str:
    """Si la carpeta (o ubicación) está fijada en config.json o en el entorno: el mensaje; se ve pero no se edita.
    Las de la web (tabla ``shares``) se editan."""
    if not item or item.get("origin") not in CONFIG_ORIGINS:
        return ""
    return runtime()._entity_lock_message(kind, item)


def lock_context(kind: str, item: dict | None = None) -> dict:
    """Lo que necesitan las plantillas de la lista y la ficha (``shares`` o ``locations``) para el aviso de fijado."""
    return {f"{kind}_origin": None, "locked_message": entity_lock(kind, item)}


def refuse_if_locked(kind: str, item: dict | None, back_endpoint: str):
    """Si ``item`` está fijado en config.json o el entorno: el aviso y de vuelta a la lista; si no, ``None``."""
    notice = entity_lock(kind, item)
    if notice:
        flash(notice, "error")
        return redirect(url_for(back_endpoint))
    return None


def _lock_context(share: dict | None = None) -> dict:
    return lock_context("shares", share)


def _refuse_if_locked(share: dict | None):
    return refuse_if_locked("shares", share, "access.shares")


def _share_usage(uid: str | None) -> dict | None:
    """Uso y cuota de una carpeta compartida ya guardada (para la ficha)."""
    saved = share_core.find(settings()["storage"]["shares"], uid) if uid else None
    if saved is None:
        return None
    root = storage.share_root(settings(), saved, quota_mb=saved.get("quota_mb", 0))
    used, size_complete = quota.usage(root)
    return {"used": format_size(used), "size_complete": size_complete, "quota": quota.status(root)}


def _address_bases() -> dict:
    """Dónde queda una carpeta con su dirección: en la web y en la unidad de red (``{address}`` = su dirección), para
    enseñarlo junto al campo."""
    mark = "__address__"
    return {"web": external_url("files.browse", address=mark, path="").replace(mark, "{address}"),
            "dav": external_url("dav.item", path=mark).replace(mark, "{address}")}


def _render_share(share: dict, original_uid: str | None, status: int = 200, error=None):
    """La ficha de una carpeta compartida, o el alta si ``original_uid`` es ``None``. ``share`` es lo que se enseña
    en los campos: lo guardado o, tras un error, lo que se había escrito."""
    directory = _directory()
    title = (share.get("label") or share["address"]) if original_uid else _("New shared folder")
    people = _people(share)
    items, band = page_rows()
    row = next((r for r in items if r["share"]["uid"] == original_uid), None)       # ``original_uid``: su uid
    return render_template("admin/access/folder.html", share=share, original_uid=original_uid, title=title,
                           rows=items, band=band, row=row, address_bases=_address_bases(),
                           taken=",".join(sorted({"home"} | {s["address"].lower() for s in _shares()
                                                             if s["uid"] != original_uid})),
                           story=share_page.story(get_db(), settings(), share) if original_uid else [],
                           story_icons=share_page.ICONS, story_tones=share_page.TONES,
                           stamps=runtime().entity_stamps(get_db(), "shares", original_uid) if original_uid else None,
                           cfg_quota_enforce=settings()["quotas"]["enforce"],
                           entries=_describe(share, directory, people), people=people, directory=directory,
                           has_directory=group_core.has_directories(settings()),
                           error=error,
                           exists=location_core.local_exists(share.get("location_uid", ""), share.get("path", "")),
                           where=location_core.where(settings(), share.get("location_uid", ""), share.get("path", "")),
                           locations=settings()["storage"]["locations"], usage=_share_usage(original_uid),
                           trash_enabled=settings()["trash"]["enabled"],
                           trash_slow=trash_core.slow_location(settings(), share.get("location_uid", "")),
                           **_lock_context(share_core.find(_shares(), original_uid) if original_uid else None),
                           level_labels=share_core.ACCESS_LEVEL_LABELS, group_source_labels=group_core.group_source_labels(),
                           entry_kind_labels=share_core.KIND_LABELS), status


def _store(original_uid: str | None):
    """Guarda la carpeta del formulario (``original_uid``: su uid; ``None`` = una nueva). Devuelve la respuesta
    (redirección o el formulario con el error)."""
    refused = _refuse_if_locked(share_core.find(_shares(), original_uid) if original_uid else None)
    if refused:
        return refused
    share = None
    try:
        share = _form_share(share_core.find(_shares(), original_uid) if original_uid else None)
        new_list = share_core.put(_shares(), original_uid, share)
    except share_core.ShareError as exc:
        draft = share or {"uid": original_uid or "", "address": request.form.get("address", ""), "label": request.form.get("label", ""),
                 "location_uid": request.form.get("location_uid", ""), "path": request.form.get("path", ""), "read_only": False, "users": [], "read_only_users": [],
                 "groups": [], "read_only_groups": []}
        return _render_share(draft, original_uid, 400, exc)
    _draft, error = save_partial(lambda: {"storage": {"shares": new_list}}, strict=True)
    if error:
        return _render_share(share, original_uid, 400, error)
    if original_uid is None:
        _audit("share_created", share["address"], detail_of(where=location_core.where(settings(), share["location_uid"], share["path"])))
        flash(_("Shared folder «%(label)s» created.", label=share["label"] or share["address"]), "ok")
    else:
        _audit("share_updated", share["address"], _entries_detail(share))
        flash(_("Shared folder «%(label)s» saved.", label=share["label"] or share["address"]), "ok")
    return redirect(url_for("access.share", uid=share["uid"]))        # la ficha, como la de una ubicación


def _entries_detail(share: dict) -> str | None:
    """Las vías de acceso para la auditoría, con el nombre de cada persona (en la carpeta, su uid)."""
    def name(entry):
        if entry["kind"] != "user":
            return entry["ref"]
        person = people_core.get_by_uid(get_db(), entry["ref"])
        return person["username"] if person else entry["ref"]
    parts = [f"{name(e)}:{e['access_level']}" for e in share_core.entries(share)]
    return detail_of(access=", ".join(parts)[:500], read_only=share["read_only"] or None)


@bp.route("/")
@admin_required
def index():
    return redirect(url_for("access.shares"))


FOLDER_VIEW_KEY = "access_folders_view"        # la vista de Carpetas compartidas que se recuerda: list | matrix


@bp.route("/shares")
@admin_required
def shares():
    """Las carpetas en Lista (la banda, los filtros ``?state=`` —se recuerda— y la búsqueda ``?q=``). Sin ``?view=``, la
    última vista elegida (la Matriz, ``access.matrix_view``, va aparte); una búsqueda es siempre de la Lista."""
    asked = request.args.get("view")
    if asked == "matrix" or (asked is None and "q" not in request.args and session.get(FOLDER_VIEW_KEY) == "matrix"):
        return redirect(url_for("access.matrix_view"))
    session[FOLDER_VIEW_KEY] = "list"
    items, band = page_rows()
    state = remembered("state", "folders_state", list(share_page.BUCKETS), "all")
    query = query_arg()
    return render_template("admin/access/folders.html", rows=items, found=share_page.filtered(items, state, query),
                           buckets=share_page.buckets(items), state=state, query=query, band=band,
                           level_labels=share_core.ACCESS_LEVEL_LABELS, **_lock_context())


def page_rows() -> tuple[list[dict], dict]:
    """Las carpetas de la página (core/shares/page.rows) con quién entra en cada una (``entries``, y en texto para la
    búsqueda) y la banda: lo comparten la Lista, la Matriz y la ficha."""
    directory = _directory()
    items = share_page.rows(get_db(), settings())
    for r in items:
        r["entries"] = _describe(r["share"], directory)
        r["who_text"] = " ".join(str(e["label"]) for e in r["entries"])
    return items, share_page.band(items, share_page.people_inside(get_db(), settings()))


# --------------------------------------------------------------------------- «Quién entra»: buscar y comprobar

MAX_CANDIDATES = 8                       # cuántos grupos y cuántas personas enseña el buscador


def _matches(query: str, *texts) -> bool:
    return not query or any(query in fold(str(t or "")) for t in texts)


@bp.route("/candidates", methods=["POST"])
@admin_required
def candidates():
    """El buscador de «Quién entra» (JSON; lo buscado en el cuerpo, nunca en la URL): grupos y personas de StorageWeb
    por nombre, identificador, descripción, usuario o correo, sin tildes ni mayúsculas; con ``where`` = directory,
    los grupos de los directorios de los proveedores (Entra ID) que aún no están en StorageWeb."""
    data = request.get_json(silent=True) or {}
    text = str(data.get("q") or "")[:MAX_QUERY].strip()
    query = fold(text)
    if data.get("where") == "directory":
        if len(query) < 2:
            return jsonify(groups=[], readable=True)
        known = {(row["external_id"] or "").lower() for row in group_core.list_all(get_db())}
        found, readable = group_core.search_directories(settings(), text)
        return jsonify(readable=readable, groups=[
            {"ref": str(g["external_id"]).lower(), "label": g["label"] or str(g["external_id"]),
             "initials": initials(g["label"] or "?"),
             "detail": _("%(method)s group · not in StorageWeb yet", method=g["method"])}
            for g in found if str(g["external_id"]).lower() not in known][:MAX_CANDIDATES])
    groups = []
    for row in group_core.list_all(get_db()):
        label = group_core.label(row)
        if not _matches(query, label, row["description"], row["external_id"]):
            continue
        detail = [ngettext("%(num)s member", "%(num)s members", row["member_count"] or 0)]
        if row["source"] != "local":
            detail.append(str(group_core.group_source_labels().get(row["source"], row["source"])))
        if not row["enabled"]:
            detail.append(str(_("disabled: it gives no access")))
        groups.append({"ref": row["uid"], "label": label, "initials": initials(label), "enabled": bool(row["enabled"]),
                       "detail": " · ".join(detail), "member_count": row["member_count"]})
    people = [people_core.choice(user)
              for user in people_core.search(get_db(), text)]
    everyone = str(_("All users"))
    return jsonify(groups=groups[:MAX_CANDIDATES], people=people[:MAX_CANDIDATES],
                   more_group_count=max(0, len(groups) - MAX_CANDIDATES),
                   more_people_count=max(0, len(people) - MAX_CANDIDATES), all=_matches(query, everyone, "*", _("everyone")),
                   all_label=everyone)


@bp.route("/check", methods=["POST"])
@admin_required
def check_person():
    """«Comprobar a una persona»: con qué permiso entraría y por qué vías, con las entradas que hay ahora en el
    formulario (también las que aún no se han guardado). JSON."""
    data = request.get_json(silent=True) or {}
    user = people_core.get_by_uid(get_db(), str(data.get("user_uid") or ""))
    if user is None:
        abort(404)
    try:
        share = share_core.with_entries({"uid": "", "address": "x", "read_only": data.get("read_only") is True},
                                        [{"kind": str(e.get("kind")), "ref": str(e.get("ref") or ""),
                                          "access_level": str(e.get("access_level"))}
                                         for e in data.get("entries") or [] if isinstance(e, dict)
                                         and e.get("access_level") != "none"])
    except share_core.ShareError as exc:
        return jsonify(error=exc.message), 400
    ugroups = storage.effective_groups(user)
    level = storage.share_access(share, user["uid"], ugroups)
    labels = {ref: info["label"] for ref, info in _directory()["groups"].items()}
    reasons = storage.share_reasons(share, user["uid"], ugroups, labels)
    name = people_core.shown_name(user)
    if not user["enabled"]:
        text = _("%(name)s has a disabled account: it does not enter anywhere.", name=name)
        level = "none"
    elif level == "none":
        text = _("%(name)s does not enter this folder.", name=name)
    else:
        text = _("%(name)s enters with %(level)s: %(reasons)s.", name=name,
                 level=str(share_core.ACCESS_LEVEL_LABELS[level]).lower(), reasons=", ".join(reasons))
    return jsonify(access_level=level, text=text)


@bp.route("/shares/new", methods=["GET", "POST"])
@admin_required
def share_new():
    if request.method == "POST":
        return _store(None)
    blank = {"uid": "", "address": "", "label": "", "location_uid": "", "path": "", "read_only": False, "users": [],
             "read_only_users": [], "groups": [], "read_only_groups": []}
    source = share_core.find(_shares(), request.args.get("copy", ""))
    if source is not None:                  # Clonar: lo mismo, con otro nombre y otra dirección (la ruta, a cambiar)
        label = named.copy_label(source.get("label") or source["address"],
                                 [s.get("label") or s["address"] for s in _shares()])
        blank = {**copy.deepcopy({k: v for k, v in source.items() if k not in ("origin", "uid")}), "uid": "",
                 "address": share_core.address_for(label, _shares()), "label": label}
    return _render_share(blank, None)


@bp.route("/shares/<uid>", methods=["GET", "POST"])
@admin_required
def share(uid: str):
    """La ficha de una carpeta compartida, por su uid (su dirección, ``address``, se puede cambiar)."""
    share = share_core.find(_shares(), uid)
    if share is None:
        abort(404)
    if request.method == "POST":
        return _store(uid)
    return _render_share(share, uid)


@bp.route("/shares/<uid>/delete", methods=["POST"])
@admin_required
def share_delete(uid: str):
    share = share_core.find(_shares(), uid)
    if share is None:
        abort(404)
    refused = _refuse_if_locked(share)
    if refused:
        return refused
    _draft, error = save_partial(lambda: {"storage": {"shares": share_core.remove(_shares(), uid)}}, strict=True)
    if error:
        flash(_("The changes were not saved: %(error)s", error=error.message), "error")
        return redirect(url_for("access.share", uid=uid))
    _audit("share_deleted", share["address"], detail_of(where=location_core.where(settings(), share["location_uid"], share["path"])))
    flash(_("Shared folder «%(label)s» deleted. Its files are still on the server.", label=share["label"]), "ok")
    return redirect(url_for("access.shares"))


search.action("share", _l("New shared folder"), "access.share_new",
              words="crear carpeta compartida share add create", order=30)


@search.provider("share", _l("Shared folders"), order=30)
def _search_shares(terms, conn, cfg):
    return [search.item("share", s["label"], f"/f/{s['address']}", url_for("access.share", uid=s["uid"]),
                        icon="folder")
            for s in cfg["storage"]["shares"] if search.matches(terms, s["label"], s["address"], s["path"])]


# La vista Matriz (access.matrix_view), en su propio módulo con las rutas de este blueprint
from . import matrix  # noqa: E402,F401
