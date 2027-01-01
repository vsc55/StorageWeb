"""Usuarios: lista y paneles, ficha, acciones en bloque y edición."""
from __future__ import annotations


from flask import abort, flash, g, jsonify, make_response, redirect, render_template, request, url_for

from ....core import accounts, favorites, mfa, roles
from ....core.accounts import directory
from ....core.permissions import default_role
from ....core import groups as group_core
from ....core.permissions import PERMISSION_LABELS, permissions_for, role_label
from ....core import people as people_core
from ....core import quota, storage
from ....providers import local
from ....core.storage import available_roots, explain_access, home_quota_mb, home_root, homes_enabled
from ....core import audit
from ....core import token_offers, tokens
from ....core import sessions
from ....core.audit.details import detail_of
from ....core.audit.sentences import sentence
from ....i18n import _, _l, format_size, ngettext
from ....settings import PERMISSIONS, ROLES
from ...context import get_db, settings
from ...forms import (around, back, checked, choice, flash_outcome, keep_search, last_view, page_of, pick, posted_search, split_list,
                      use_view, yes_no)
from ...guards import admin_required, audit_event, safe_next, user_or_404, wants_json
from ... import search
from . import bp
from ....text import fold, initials


# --------------------------------------------------------------------------- usuarios

USER_SORTS = ("user", "source", "role", "enabled", "mfa", "last_login_at")   # la lista va por páginas: ordena el servidor
USER_VIEWS = ("list", "panel")
PAGE_SIZE = 25
BULK_ACTIONS = ("disable", "enable", "add_group")


@bp.app_template_filter("initials")
def _initials(user) -> str:
    """Iniciales para el avatar: de su nombre visible o, si no tiene, de su usuario."""
    return initials(people_core.shown_name(user).split("@")[0])


def _user_filters() -> dict:
    a = request.args
    return {"q": a.get("q", "").strip(),
            "enabled": yes_no("enabled"),
            "sort": choice("sort", USER_SORTS, "user"), "order": choice("order", ("asc", "desc"), "asc"),
            "source": choice("source", accounts.sources(), ""),
            "role": choice("role", (*ROLES, *(settings().get("roles") or {})), ""),
            "group_uid": a.get("group_uid", "")}  # identificador público del grupo


def _filtered_users(f: dict) -> list:
    group = group_core.get_by_uid(get_db(), f["group_uid"]) if f["group_uid"] else None
    return people_core.list_all(get_db(), query=f["q"], enabled=f["enabled"],
                          source=f["source"] or None, role=f["role"] or None,
                          group_id=group["id"] if group else (-1 if f["group_uid"] else None))


def _group_names(user_rows) -> dict:
    """Los grupos de cada usuario para la lista: ``[{"label", "enabled"}]`` (los desactivados no le dan nada)."""
    every = group_core.memberships_of(get_db(), user_rows)      # dos consultas para toda la lista, no una por persona
    return {uid: [{"label": group_core.label(m), "enabled": bool(m["enabled"])} for m in rows]
            for uid, rows in every.items()}


@bp.route("/users/")
@admin_required
def users_index():
    return redirect(url_for("admin.users_panel" if last_view("users_view") == "panel" else "admin.users_list"))


@bp.route("/users/list")
@admin_required
def users_list():
    use_view("users_view", "list")
    f = _user_filters()
    mfa_users = mfa.enrolled_ids(get_db())
    rows = _sorted_users(_filtered_users(f), f, mfa_users)
    page, pages = page_of(len(rows), PAGE_SIZE)
    shown = rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
    return render_template("admin/users/list.html", users=shown, total=len(rows), page=page, pages=pages,
                           session_count=len(sessions.list_all(get_db())),
                           filters=f, search=f["q"], counts=people_core.counts(get_db()),
                           all_groups=group_core.list_all(get_db()), group_names=_group_names(shown),
                           page_size=PAGE_SIZE, mfa_users=mfa_users, importers=_importers())


def _sorted_users(rows, f: dict, mfa_users) -> list:
    """La lista ordenada por la columna pulsada (``?sort=``/``?order=``, ver tables.js), antes de partirla en
    páginas. Lo vacío (nunca entró…) va al final en los dos sentidos; a igualdad, por nombre."""
    keys = {
        "user": lambda u: fold(people_core.shown_name(u)),
        "source": lambda u: fold(str(accounts.source_labels().get(u["source"], u["source"]))),
        "role": lambda u: fold(str(role_label(settings(), u["role"]))),
        "enabled": lambda u: 0 if u["enabled"] else 1,
        "mfa": lambda u: 0 if u["id"] in mfa_users else 1,
        "last_login_at": lambda u: u["last_login_at"] or "",
    }
    key = keys[f["sort"]]
    by_name = sorted(rows, key=keys["user"])
    present = [u for u in by_name if key(u) != ""]
    missing = [u for u in by_name if key(u) == ""]
    return sorted(present, key=key, reverse=f["order"] == "desc") + missing


@bp.route("/users/bulk", methods=["POST"])
@admin_required
def users_bulk():
    """Acción sobre varios usuarios. Se aplica a cada uno con sus protecciones; los errores se listan."""
    action = request.form.get("action", "")
    ids = [row["id"] for row in (people_core.get_by_uid(get_db(), x) for x in request.form.getlist("user_uids")) if row]
    # «role:<clave>»: cualquier rol, los de serie y los propios
    if action.startswith("role:") and action[5:] in dict(roles.choices(settings())):
        action, wanted_role = "role", action[5:]

    if (action not in BULK_ACTIONS and action != "role") or not ids:
        flash(_("Select some users and an action."), "error")
        return back(url_for("admin.users_list"))
    group = None
    if action == "add_group":
        group = group_core.get_by_uid(get_db(), request.form.get("group_uid", ""))
        if group is None:
            flash(_("Choose the group."), "error")
            return back(url_for("admin.users_list"))
    done, errors = 0, []
    for uid in ids:
        user = people_core.get_by_id(get_db(), uid)
        if user is None:
            continue
        try:
            if action in ("disable", "enable"):
                accounts.set_enabled(get_db(), user, g.user, action == "enable")
                audit_event("user_enabled" if action == "enable" else "user_disabled", user["username"], detail_of(source=user["source"]))
            elif action == "role":
                accounts.set_role(get_db(), user, g.user, wanted_role)
                audit_event("user_updated", user["username"], detail_of(role=wanted_role))
            else:
                group_core.add_member(get_db(), group, user)
                audit_event("group_member_added", group_core.label(group), detail_of(member=user["username"]))
        except (accounts.AccountError, group_core.GroupError) as exc:
            errors.append(f"{user['username']}: {exc.message}")
        else:
            done += 1
    flash_outcome(ngettext("Done for %(num)s user.", "Done for %(num)s users.", done) if done else None, errors)
    return back(url_for("admin.users_list"))


def _activity(user) -> list[dict]:
    """Lo último que hizo o que le pasó, en frases, con quién lo hizo por su nombre de ahora."""
    rows = audit.for_user(get_db(), user["uid"], 8)
    found = people_core.of_rows(get_db(), rows, uid_column="user_uid")
    return [sentence(r, found.get(r["username"], uid=r["user_uid"])) for r in rows]


def _user_detail(user) -> dict:
    """Lo común de la ficha (A), los paneles (B) y la edición rápida (C)."""
    cfg = settings()
    labels = {}
    for grp in group_core.list_all(get_db()):
        labels[grp["uid"]] = group_core.label(grp)
        if grp["external_id"]:
            labels[grp["external_id"]] = group_core.label(grp)
    perms = permissions_for(user, cfg)
    home = home_root(user, cfg)
    used, size_complete = quota.usage(home)
    return {**_user_groups_context(user),
            "homes_enabled": homes_enabled(cfg),
            "home_usage": {"used": format_size(used), "size_complete": size_complete}, "home_quota": quota.status(home),
            # La que tendría sin una propia: la de sus grupos o la de por defecto
            "default_quota_mb": home_quota_mb({**dict(user), "home_quota_mb": None}, cfg),
            "user_sessions": sessions.list_all(get_db(), user["id"]),
            "user_tokens": [t for t in tokens.list_for_user(get_db(), user["id"]) if tokens.valid(t, cfg["security"]["api_token_max_days"])],
            "user_offers": token_offers.waiting(get_db(), user), "tokens_enabled": cfg["security"]["api_tokens_enabled"],
            "access": explain_access(user, cfg, labels) if user["enabled"] else [],
            "activity": _activity(user),
            "favorites": favorites.for_admin(get_db(), user, cfg),
            "favorite_roots": [(r["key"], r["label"]) for r in available_roots(user, cfg)],
            "mfa": mfa.status(get_db(), user), "mfa_applies": mfa.applies(user),
            "mfa_required": mfa.required(cfg, user),
            "role_permissions": [PERMISSION_LABELS[p] for p in PERMISSIONS if p in perms]}


@bp.route("/users/panel")
@admin_required
def users_panel():
    use_view("users_view", "panel")
    f = _user_filters()
    rows = _filtered_users(f)
    current = pick(rows, request.args.get("user_uid"))
    ctx = {}
    if current is not None:
        ctx = {**_user_detail(current), "form": {**dict(current), "enabled": bool(current["enabled"])}}
    return render_template("admin/users/panel.html", users=rows, user=current, filters=f, importers=_importers(),
                           counts=people_core.counts(get_db()), **ctx)


@bp.route("/users/<user_uid>/status", methods=["POST"])
@admin_required
def user_set_enabled(user_uid: str):
    """Activa o desactiva una cuenta (también de Entra ID o PAM: desactivar bloquea el acceso)."""
    user = user_or_404(user_uid)
    enabled = request.form.get("enabled") == "1"
    try:
        accounts.set_enabled(get_db(), user, g.user, enabled)
    except accounts.AccountError as exc:
        flash(exc.message, "error")
    else:
        audit_event("user_enabled" if enabled else "user_disabled", user["username"], detail_of(source=user["source"]))
        message = _("User «%(name)s» enabled.", name=user["username"]) if enabled else \
            _("User «%(name)s» disabled: they can no longer sign in.", name=user["username"])
        flash(message, "ok")
    return back(url_for("admin.user_edit", user_uid=user_uid))


@bp.route("/users/<user_uid>/mfa/reset", methods=["POST"])
@admin_required
def user_mfa_reset(user_uid: str):
    """Quita la verificación en dos pasos de otra cuenta: el camino de vuelta para quien perdió el móvil y los códigos.
    No existe lo contrario: nadie puede activar la de otro (solo el dueño da de alta la aplicación que tiene en la
    mano). La propia se quita desde Mi perfil, con un código."""
    user = user_or_404(user_uid)
    if user["id"] == g.user["id"]:
        flash(_("Turn off your own two-step verification in My profile."), "error")
    elif mfa.disable(get_db(), user):
        audit_event("mfa_reset_by_admin", user["username"])
        flash(_("Two-step verification removed from «%(name)s». On their next sign-in they will only need their "
                "password, or will set it up again if it is required.", name=user["username"]), "ok")
    return back(url_for("admin.user_edit", user_uid=user_uid))


def _user_form_data() -> dict:
    f = request.form
    return {
        "display_name": f.get("display_name", "").strip(),
        "email": f.get("email", "").strip(),
        "role": f.get("role", "user"),
        "home_path": f.get("home_path", "").strip(),
        "enabled": checked("enabled"),
        **_quota_field(f),
    }


def _quota_field(f) -> dict:
    """La cuota del formulario, solo si viene (vacía = la de por defecto; un valor no válido lo rechaza
    ``accounts.update_account``)."""
    if "home_quota_mb" not in f:
        return {}
    raw = f.get("home_quota_mb", "").strip()
    if not raw:
        return {"home_quota_mb": None}
    return {"home_quota_mb": int(raw) if raw.isdigit() else -1}


MAX_SEARCH_RESULTS = 25      # al buscar: lo que empieza por lo escrito
PAGE_SIZE_ALL = 50     # «Mostrar todos»: personas por página (las siguientes, al bajar)
MAX_IMPORT = 200       # «Importar seleccionados»: personas por envío


def _importers() -> list[tuple[str, str]]:
    """``(nombre, dirección)`` de los métodos de los que se pueden importar personas ahora (el botón «Importar»)."""
    return [(m.label, url_for("admin.user_import", method=m.key)) for m in directory.import_methods(settings())]


@bp.route("/users/import", methods=["GET", "POST"])
@admin_required
def user_import():
    """Buscar personas en el directorio de un método (Microsoft Entra ID) e importarlas antes de que entren: la misma
    cuenta que les daría su primer inicio de sesión. Al importar, la persona se vuelve a leer por su identificador."""
    cfg = settings()
    methods = directory.import_methods(cfg)
    if not methods:
        flash(_("No sign-in method can import people now (for Microsoft Entra ID: enabled, with the client secret "
                "and the User.Read.All permission)."), "error")
        return redirect(url_for("admin.users_index"))
    key = request.values.get("method") or methods[0].key
    method = next((m for m in methods if m.key == key), methods[0])
    query, searching = posted_search("user_import_q")
    show_all = request.values.get("all") == "1" and not query
    if request.method == "POST" and not searching:
        # Una (el botón de su fila) o varias (las casillas: «Importar seleccionados»)
        single = request.form.get("external_id", "")
        wanted = [single] if single else list(dict.fromkeys(request.form.getlist("external_ids")))[:MAX_IMPORT]
        imported = 0
        for external_id in wanted:
            try:
                user, how, warning = directory.import_account(get_db(), cfg, method.key, external_id)
            except accounts.AccountError as exc:
                flash(exc.message, "error")
                continue
            imported += 1
            audit_event("user_imported", user["username"], detail_of(method=method.key, role=user["role"], kind=how))
            if len(wanted) == 1:
                flash(_("«%(name)s» imported: they can sign in with %(method)s.", name=user["username"],
                        method=method.label) if how == "created" else
                      _("«%(name)s» already existed and is now linked to %(method)s.", name=user["username"],
                        method=method.label), "ok")
            if warning:
                flash(f"{user['username']}: {warning}", "warn")
        if len(wanted) > 1 and imported:
            flash(ngettext("%(num)s person imported.", "%(num)s people imported.", imported), "ok")
        if not wanted:
            flash(_("Select at least one person."), "error")
        keep_search("user_import_q", query)
        return redirect(url_for("admin.user_import", method=method.key,
                                all="1" if request.form.get("all") == "1" else None))
    people, failed, following = [], False, ""
    found = None
    if show_all:
        page = method.list_people(method.section(cfg), request.args.get("cursor", "")[:4096], PAGE_SIZE_ALL)
        found, following = page if page is not None else (None, "")
        failed = page is None
    elif len(query) >= 2:
        found = method.search_people(method.section(cfg), query, MAX_SEARCH_RESULTS)
        failed = found is None
    if found is not None:
        for person in found:
            existing = people_core.get_by_external(get_db(), method.key, person.external_id)
            same_name = people_core.get_by_username(get_db(), person.username)
            people.append({"person": person, "imported": existing,
                           "conflict": same_name if same_name is not None and existing is None
                           and (same_name["source"] != method.key or same_name["external_id"]) else None})
    next_url = url_for("admin.user_import", method=method.key, all="1", cursor=following, fragment="rows") if following else ""
    context = {"methods": methods, "method": method, "query": query, "people": people, "failed": failed,
               "show_all": show_all, "limit": MAX_SEARCH_RESULTS, "next_url": next_url,
               "notice": method.import_notice(method.section(cfg)) if people and not request.args.get("cursor") else ""}
    if request.args.get("fragment") == "rows":
        # Solo las filas de la página siguiente (al bajar); la dirección de la otra, en X-StorageWeb-Next
        resp = make_response(render_template("admin/users/_import_rows.html", **context))
        resp.headers["X-StorageWeb-Next"] = next_url
        return resp
    if request.values.get("fragment") == "results":
        # Solo los resultados: la búsqueda mientras se escribe (admin/directory-import.js)
        return render_template("admin/users/_import_results.html", **context)
    return render_template("admin/users/import.html", **context)


def _record_page(user=None) -> dict:
    """Lo de alrededor de la ficha de ``user`` o del alta (``None``): la cabecera y la lista de todos."""
    people = sorted(people_core.list_all(get_db()), key=lambda u: fold(people_core.shown_name(u)))
    return {"view": last_view("users_view"), "people": around(people, user), "importers": _importers(),
            "counts": people_core.counts(get_db())}


@bp.route("/users/new", methods=["GET", "POST"])
@admin_required
def user_new():
    """El alta de un usuario. Con un error se vuelve a enseñar lo escrito, menos la contraseña."""
    form = {"source": accounts.default_source(), "role": default_role(settings()), "enabled": True}
    error = None
    if request.method == "POST":
        form = {**_user_form_data(), "username": request.form.get("username", "").strip(),
                "password": request.form.get("password", ""),
                "source": request.form.get("source", accounts.default_source()), "groups": split_list(request.form.get("groups", ""))}
        try:
            form.pop("home_quota_mb", None)
            if form["password"] and form["password"] != request.form.get("repeat_password", form["password"]):
                raise accounts.AccountError(_("The new passwords do not match."), form_field="repeat_password")
            uid = accounts.create_account(get_db(),
                username=form["username"], source=form["source"], role=form["role"],
                password=form["password"], display_name=form["display_name"], email=form["email"],
                groups=form["groups"], home_path=form["home_path"], enabled=form["enabled"],
                password_rules=local.rules(settings()), cfg=settings())
        except accounts.AccountError as exc:
            error = exc
        else:
            audit_event("user_created", form["username"], detail_of(source=form["source"], role=form["role"]))
            flash(_("User «%(name)s» created.", name=form["username"]), "ok")
            return redirect(url_for("admin.user_edit", user_uid=people_core.get_by_id(get_db(), uid)["uid"]))
        form.pop("password", None)
    return render_template("admin/users/form.html", form=form, sources=accounts.sources(), **_record_page(),
                           error=error), 400 if error else 200


@bp.route("/users/<user_uid>", methods=["GET", "POST"])
@admin_required
def user_edit(user_uid: str):
    """La ficha de un usuario y guardar sus datos. Activar o desactivar la cuenta no va aquí: lo que diga el
    formulario de eso no se tiene en cuenta."""
    user = user_or_404(user_uid)
    form = {**dict(user), "enabled": bool(user["enabled"])}
    error = None
    if request.method == "POST":
        # Activar o desactivar no es «editar»: tiene su botón (admin.user_set_enabled), con su confirmación y sus
        # reglas. Aquí se conserva como está, venga lo que venga en el formulario
        data = {**_user_form_data(), "enabled": bool(user["enabled"])}
        try:
            accounts.update_account(get_db(), user, g.user, **data, cfg=settings())
        except accounts.AccountError as exc:
            error = exc
            form.update(data)
        else:
            detail = detail_of(role=data["role"], enabled=bool(data["enabled"]))
            audit_event("user_updated", user["username"], detail)
            flash(_("Changes saved."), "ok")
            return back(url_for("admin.user_edit", user_uid=user_uid))
    # Con un error, la ficha entera con lo escrito, aunque viniera de Paneles: ``next`` lleva de vuelta al guardarla
    return render_template("admin/users/record.html", user=user, form=form, error=error,
                           next_url=request.form.get("next", ""), **_record_page(user), **_user_detail(user)), 400 if error else 200


@bp.route("/users/<user_uid>/password", methods=["GET", "POST"])
@admin_required
def user_password(user_uid: str):
    """Poner una contraseña nueva a otra cuenta (la olvidó, o se sospecha que otro la sabe). La propia se cambia en Mi
    perfil, que pide la actual.

    Cierra sus sesiones, pero sus tokens de API siguen valiendo (la extensión de VS Code o la unidad de red no se
    desconectan por un olvido). Para cortarle el paso del todo está Desactivar, o revocar sus tokens en la ficha."""
    user = user_or_404(user_uid)
    done_url = back(url_for("admin.user_edit", user_uid=user_uid))
    # Se comprueba aquí (y otra vez en accounts.set_password), no se da por bueno que el botón estuviera
    # desactivado: un POST a mano sobre la propia cuenta o una de SSO es un 403 y queda en la auditoría
    if user["id"] == g.user["id"]:
        if request.method == "POST":
            abort(403, description=_("Change your own password in My profile, with the current one."))
        return redirect(url_for("profile.page", page_key="security") + "#password")
    if not accounts.stores_password(user["source"]):
        abort(403, description=_("Only local users have a password that can be changed."))
    error = None
    if request.method == "POST":
        # Desde el modal (admin/form-modal.js) se pide JSON: el error se enseña dentro, sin recargar
        as_json = wants_json()
        new = request.form.get("password", "")
        if new != request.form.get("repeat_password", ""):
            error = accounts.AccountError(_("The new passwords do not match."), form_field="repeat_password")
        else:
            try:
                closed = accounts.set_password(get_db(), user, g.user, new,
                                               password_rules=local.rules(settings()))
            except accounts.AccountError as exc:
                error = exc
            else:
                audit_event("password_reset_by_admin", user["username"], detail_of(sessions_closed=closed))
                done = _("New password for «%(name)s». Their open sessions have been closed.", name=user["username"])
                if as_json:
                    return jsonify(ok=True, message=done)
                flash(done, "ok")
                return done_url
        if as_json:
            return jsonify(error=error.message), 400
    # «Volver» y «Cancelar» llevan a ``next``: solo una ruta de este sitio (si no, un enlace con
    # ?next=https://otro.sitio sacaría al administrador de aquí). Uno que no lo es se ignora: vuelve a la ficha
    nxt = request.values.get("next") or ""
    context = {"user": user, "next_url": nxt if nxt and safe_next(nxt) == nxt else ""}
    if request.args.get("fragment") == "form":
        return render_template("admin/users/_password_form.html", modal=True, **context)
    return render_template("admin/users/password.html", error=error, **context), 400 if error else 200


def _user_groups_context(user) -> dict:
    """Grupos del usuario (con origen), grupos a los que se puede añadir y grupos del proveedor sin alta."""
    rows = group_core.memberships(get_db(), user)
    every = group_core.list_all(get_db())
    mine = {g["id"] for g in rows}
    unknown = sorted(group_core.split(user["external_groups"]) - group_core.refs(rows) - group_core.refs(every))
    unknown, app_roles = group_core.provider_roles(settings(), unknown, user["source"])     # los App Roles, aparte
    return {"memberships": rows, "unknown_groups": unknown, "app_roles": app_roles,
            "unknown_names": group_core.directory_names(settings(), unknown, user["source"]),
            "addable_groups": [g for g in every if g["id"] not in mine and not (g["builtin"] and people_core.is_service(user))]}


def _favorites_back(user_uid: str):
    """A donde se hizo (``next``: la ficha o la pestaña de los paneles), o a la tarjeta de la ficha."""
    return back(url_for("admin.user_edit", user_uid=user_uid) + "#sec-favorites")


@bp.route("/users/<user_uid>/favorites/add", methods=["POST"])
@admin_required
def user_favorite_add(user_uid: str):
    """Añade a la persona un favorito en una de sus carpetas (que exista)."""
    user = user_or_404(user_uid)
    try:
        added = favorites.add_for(get_db(), user, settings(), request.form.get("root_key", ""),
                                  request.form.get("path", ""))
    except favorites.FavoriteError as exc:
        flash(exc.message, "error")
    else:
        audit_event("favorite_added_by_admin", user["username"], detail_of(path=storage.target_of(settings(), added["root_key"], added["rel"])))
        flash(_("Favorite added."), "ok")
    return _favorites_back(user_uid)


@bp.route("/users/<user_uid>/favorites/remove", methods=["POST"])
@admin_required
def user_favorite_remove(user_uid: str):
    user = user_or_404(user_uid)
    root_key, rel = request.form.get("root_key", ""), request.form.get("path", "")
    favorites.remove(get_db(), user, root_key, rel)
    audit_event("favorite_removed_by_admin", user["username"], detail_of(path=storage.target_of(settings(), root_key, rel)))
    return _favorites_back(user_uid)


@bp.route("/users/<user_uid>/favorites/clear", methods=["POST"])
@admin_required
def user_favorites_clear(user_uid: str):
    user = user_or_404(user_uid)
    removed = favorites.clear(get_db(), user)
    audit_event("favorites_cleared_by_admin", user["username"], detail_of(count=removed))
    flash(ngettext("%(num)s favorite removed.", "%(num)s favorites removed.", removed), "ok")
    return _favorites_back(user_uid)


@bp.route("/users/<user_uid>/groups", methods=["POST"])
@admin_required
def user_group_add(user_uid: str):
    user = user_or_404(user_uid)
    group = group_core.get_by_uid(get_db(), request.form.get("group_uid", ""))
    if group is None:
        abort(404)
    try:
        group_core.add_member(get_db(), group, user)
    except group_core.GroupError as exc:            # una cuenta de servicio, en Administradores
        if wants_json():
            return jsonify(ok=False, message=exc.message)
        flash(exc.message, "error")
        return back(url_for("admin.user_edit", user_uid=user_uid))
    audit_event("group_member_added", group_core.label(group), detail_of(member=user["username"]))
    message = _("«%(user)s» added to the group «%(group)s».", user=people_core.shown_name(user),
                group=group_core.label(group))
    if wants_json():                    # desde la pestaña Grupos (data-quiet): sin recargar
        return jsonify(ok=True, message=message)
    flash(message, "ok")
    return back(url_for("admin.user_edit", user_uid=user_uid))


@bp.route("/users/<user_uid>/delete", methods=["POST"])
@admin_required
def user_delete(user_uid: str):
    user = user_or_404(user_uid)
    try:
        revoked = accounts.delete_account(get_db(), user, g.user)
    except accounts.AccountError as exc:
        flash(exc.message, "error")
        return redirect(url_for("admin.user_edit", user_uid=user_uid))
    for detail in revoked:
        audit_event("api_token_revoked", user["username"], detail, target_uid=user["uid"])
    audit_event("user_deleted", user["username"], target_uid=user["uid"])
    flash(_("User «%(name)s» deleted (their files have not been deleted).", name=user["username"]), "ok")
    return back(url_for("admin.users_list"))          # desde los paneles, a los paneles (``next``)


search.action("user", _l("New user"), "admin.user_new", words="alta crear usuario cuenta add create", order=10)


@search.provider("user", _l("Users"), order=10)
def _search_users(terms, conn, cfg):
    # Se filtra aquí y no en SQL para no distinguir tildes (LIKE sí las distingue)
    return [search.item("user", people_core.shown_name(row), f"{row['username']} · {row['source']}",
                        url_for("admin.user_edit", user_uid=row["uid"]), "" if row["enabled"] else _("Disabled"),
                        "user")
            for row in people_core.list_all(conn) if search.matches(terms, row["username"], row["display_name"],
                                                              row["email"])]
