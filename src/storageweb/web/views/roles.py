"""Acceso → Roles (``core/roles.py``): la lista de roles en dos vistas, **Lista** (una tabla) y **Paneles** (la lista a
la izquierda y la ficha del elegido a la derecha), con el mismo diseño que Personas → Usuarios y Grupos: cabecera
con la vista, *Nuevo rol* y la búsqueda debajo. La última vista se recuerda en la sesión (``roles_view``).

Aquí también la ficha de cada rol: crear, editar y borrar los propios; los permisos del de serie Usuario (el ajuste
``permissions.user``, con sus bloqueos de config.json/entorno) y «Usar para las cuentas nuevas»
(``permissions.default_role``). Administrador y Sin permisos no se editan."""
from __future__ import annotations

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ...core import roles
from ...core.audit.details import detail_of
from ...core.permissions import (ADMIN, PERMISSION_GROUPS, PERMISSION_HELP, PERMISSION_LABELS, USER,
                                 default_role, role_label)
from ...i18n import _, ngettext
from ...settings import PERMISSIONS
from ...text import fold
from ..context import get_db, runtime, settings
from ..forms import back, choice, last_view, pick, use_view
from ..guards import admin_required, audit_event

bp = Blueprint("roles", __name__, url_prefix="/admin/access/roles")

KINDS = ("builtin", "custom")


def _list_url(role: str | None = None):
    """La lista de roles en la vista en la que estaba (Lista o Paneles, con el rol ``role`` elegido)."""
    if last_view("roles_view") == "panel":
        return url_for("roles.panel_view", role=role)
    return url_for("roles.list_view")


def _locked(role: dict | None) -> set[str]:
    """Los permisos de Usuario fijados en config.json o el entorno (no se cambian desde la web)."""
    if not (role and role.get("builtin")):
        return set()
    return {p for p in PERMISSIONS if runtime().lock_of(f"permissions.user.{p}")}


def _filters() -> dict:
    return {"q": request.args.get("q", "").strip(), "kind": choice("kind", KINDS, "")}


def _filtered(all_roles: list[dict], f: dict) -> list[dict]:
    """Los que casan con la búsqueda (sin mayúsculas ni tildes) y el tipo, por orden alfabético en las dos vistas."""
    q = fold(f["q"])
    found = [r for r in all_roles
             if (not q or q in fold(r["label"]) or q in fold(r["description"] or "") or q in r["key"])
             and (not f["kind"] or (f["kind"] == "builtin") == r["builtin"])]
    return sorted(found, key=lambda r: fold(r["label"]))


def _common(cfg: dict, all_roles: list[dict], f: dict) -> dict:
    return {"filters": f, "default_key": default_role(cfg), "permission_labels": PERMISSION_LABELS,
            "permission_groups": PERMISSION_GROUPS, "permission_help": PERMISSION_HELP,
            "roles_band": roles.band(get_db(), cfg, all_roles),
            "permissions": PERMISSIONS, "default_locked": bool(runtime().lock_of("permissions.default_role")),
            "counts": {"all": len(all_roles), "custom": sum(1 for r in all_roles if not r["builtin"])}}


@bp.route("/")
@admin_required
def index():
    return redirect(_list_url())


@bp.route("/list")
@admin_required
def list_view():
    use_view("roles_view", "list")
    cfg = settings()
    all_roles = roles.all_roles(get_db(), cfg)
    f = _filters()
    return render_template("admin/roles/list.html", roles_list=_filtered(all_roles, f), **_common(cfg, all_roles, f))


def _tabs(role: dict) -> list[tuple[str, str]]:
    """Las pestañas de la ficha en Paneles, como las de Usuarios: *General* (nombre y descripción, solo los propios),
    *Permisos* y *Quién lo tiene*."""
    tabs = [] if role["builtin"] else [("general", _("General"))]
    perms = len(PERMISSIONS) if role["key"] == ADMIN else len(role["permissions"])
    tabs.append(("permissions", _("Permissions (%(count)s)", count=perms)))
    tabs.append(("members", _("Who has it (%(count)s)", count=role["user_count"] + role["group_count"])))
    tabs.append(("compare", _("Compare")))
    return tabs


@bp.route("/panel")
@admin_required
def panel_view():
    """Vista Paneles: los roles a la izquierda y la ficha del elegido (``?role=``) a la derecha, en pestañas
    (``?tab=``)."""
    use_view("roles_view", "panel")
    cfg = settings()
    all_roles = roles.all_roles(get_db(), cfg)
    f = _filters()
    shown = _filtered(all_roles, f)
    current = pick(shown, request.args.get("role"), key="key")
    record = _record(cfg, all_roles, current) if current is not None else {"tab": ""}
    return render_template("admin/roles/panel.html", roles_list=shown, current=current, **record,
                           tab_url=lambda key: url_for("roles.panel_view", role=current["key"], tab=key,
                                                       q=f["q"] or None, kind=f["kind"] or None),
                           **_common(cfg, all_roles, f))


def _record(cfg: dict, all_roles: list[dict], current: dict, form: dict | None = None, tab: str | None = None) -> dict:
    """La ficha de ``current`` (admin/roles/_record.html), en Paneles y en su página: sus pestañas, la abierta
    (``?tab=`` o ``tab``) y lo suyo. ``form``: lo escrito, tras un error."""
    tabs = _tabs(current)
    tab = tab or choice("tab", dict(tabs), tabs[0][0])
    if form is None:
        permissions = current["permissions"]
        if current["key"] == ADMIN:
            permissions = list(PERMISSIONS)
        elif current["key"] == USER:
            permissions = [p for p in PERMISSIONS if cfg["permissions"]["user"].get(p)]
        form = {"label": current["label"], "description": current["description"], "permissions": permissions}
    comparison = None
    if tab == "compare":
        other = request.args.get("compare_with") or next((r["key"] for r in all_roles if r["key"] != current["key"]), "")
        comparison = roles.compare(all_roles, current["key"], other)
    return {"tabs": tabs, "tab": tab, "form": form, "usage": roles.usage(get_db(), current["key"]),
            "locked": _locked(current), "comparison": comparison, "all_roles": all_roles}


def _page(key: str, form: dict | None = None, error: Exception | None = None):
    """La página de un rol: todos a la izquierda y su ficha; con ``error``, lo que impidió guardarla (400, con lo
    escrito en ``form`` y en su pestaña)."""
    cfg = settings()
    all_roles = _filtered(roles.all_roles(get_db(), cfg), {"q": "", "kind": ""})
    current = next((r for r in all_roles if r["key"] == key), None)
    if current is None:
        abort(404)
    part = "permissions" if key == USER else request.form.get("part") or "general"
    record = _record(cfg, all_roles, current, form, part if error else None)
    return render_template("admin/roles/record.html", current=current, error=error, **record,
                           view=last_view("roles_view"),
                           tab_url=lambda name: url_for("roles.edit", key=key, tab=name),
                           **_common(cfg, all_roles, {"q": "", "kind": ""})), 400 if error else 200


def _new_page(form: dict, error: Exception | None = None):
    """El alta de un rol, con todos a la izquierda; con ``error``, lo que impidió crearlo (400, con lo escrito)."""
    cfg = settings()
    all_roles = _filtered(roles.all_roles(get_db(), cfg), {"q": "", "kind": ""})
    return render_template("admin/roles/form.html", form=form, error=error, current=None, all_roles=all_roles,
                           view=last_view("roles_view"),
                           **_common(cfg, all_roles, {"q": "", "kind": ""})), 400 if error else 200


@bp.route("/<key>/default", methods=["POST"])
@admin_required
def make_default(key: str):
    """La estrella: ``permissions.default_role`` = este rol (cualquiera, también Administrador: la página lo confirma
    antes y *Estado de la seguridad* lo avisa)."""
    from .settings.common import save_partial  # noqa: PLC0415
    if not roles.exists(get_db(), key):
        abort(404)
    _draft, error = save_partial(lambda: {"permissions": {"default_role": key}}, strict=True)
    if error:
        flash(error.message, "error")
    else:
        audit_event("settings_updated", None, detail_of(section="roles"))
        flash(_("New accounts will get the role «%(name)s».", name=role_label(settings(), key)), "ok")
    return back(_list_url())


def _edit_user():
    """La ficha del rol de serie Usuario: solo sus permisos (``permissions.user``); los bloqueados por config.json o
    el entorno no se pueden cambiar (el navegador no envía los desactivados y ``save`` los descarta)."""
    from .settings.common import save_partial  # noqa: PLC0415
    if request.method == "POST":
        wanted = set(_form()["permissions"])
        _draft, error = save_partial(lambda: {"permissions": {"user": {p: p in wanted for p in PERMISSIONS}}})
        if error:
            return _page(USER, {"permissions": sorted(wanted, key=PERMISSIONS.index)}, error)
        now = settings()["permissions"]["user"]
        audit_event("role_updated", USER, detail_of(permissions=[p for p in PERMISSIONS if now.get(p)]))
        flash(_("Changes saved."), "ok")
        return back(_list_url(role=USER))
    return _page(USER)


def _form(base: dict | None = None) -> dict:
    """Lo enviado. Las pestañas de Paneles envían solo su parte (``part`` = ``general`` o ``permissions``): lo demás
    se queda como está en ``base``."""
    f = request.form
    out = {"label": f.get("label", "").strip(), "description": f.get("description", "").strip(),
           "permissions": [p for p in f.getlist("permissions") if p in PERMISSIONS]}
    part = f.get("part")
    if base and part == "general":
        out["permissions"] = list(base["permissions"])
    elif base and part == "permissions":
        out["label"], out["description"] = base["label"], base["description"] or ""
    return out


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    """Nuevo rol. Con ``?copy=<clave>`` (*Clonar*) sale relleno con lo de ese rol y el nombre «X (copia)»."""
    form = {"label": "", "description": "", "permissions": ["download"]}
    if request.method == "GET" and request.args.get("copy"):
        form = roles.copy_of(get_db(), settings(), request.args["copy"])
        if form is None:
            abort(404)
    if request.method == "POST":
        form = _form()
        try:
            key = roles.create(get_db(), form["label"], form["description"], form["permissions"],
                               username=g.user["username"])
        except roles.RoleError as exc:
            return _new_page(form, exc)
        audit_event("role_created", key, detail_of(permissions=list(form["permissions"])))
        flash(_("Role «%(name)s» created. Give it to people in their record or to a group.", name=form["label"]), "ok")
        return redirect(_list_url(role=key))       # a la lista, en la vista en la que estaba (en Paneles, ya elegido)
    return _new_page(form)


@bp.route("/<key>", methods=["GET", "POST"])
@admin_required
def edit(key: str):
    """La página de un rol: su ficha (``?tab=``) con todos a la izquierda, y guardar lo cambiado. Administrador y Sin
    permisos se ven, pero no se cambian."""
    if key == USER:
        return _edit_user()
    if request.method == "GET":
        return _page(key)
    role = roles.get(get_db(), key)
    if role is None:
        abort(404)
    form = _form(role)
    try:
        roles.update(get_db(), key, form["label"], form["description"], form["permissions"],
                     username=g.user["username"])
    except roles.RoleError as exc:
        return _page(key, form, exc)
    audit_event("role_updated", key, detail_of(permissions=list(form["permissions"])))
    flash(_("Changes saved."), "ok")
    return back(_list_url(role=key))


@bp.route("/<key>/delete", methods=["POST"])
@admin_required
def delete(key: str):
    role = roles.get(get_db(), key)
    if role is None:
        abort(404)
    moved = roles.delete(get_db(), key, username=g.user["username"])
    audit_event("role_deleted", key, detail_of(user_count=moved["user_count"], group_count=moved["group_count"]))
    flash(_("Role «%(name)s» deleted.", name=role["label"]) + (
        " " + ngettext("%(num)s person now has no permissions.", "%(num)s people now have no permissions.",
                       moved["user_count"]) if moved["user_count"] else ""), "ok")
    return redirect(_list_url())
