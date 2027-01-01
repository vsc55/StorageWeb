"""Administración de grupos (solo rol admin), con dos vistas para elegir (Personas → Grupos):

* **Lista** (``/admin/groups/list``) + ficha de cada grupo (``/admin/groups/<id>``).
* **Paneles** (``/admin/groups/panel``): lista a la izquierda y detalle con pestañas.
La **matriz de accesos** (``/admin/access/shares/matrix``, en Acceso: acceso de cada grupo a cada carpeta compartida) está
en ``matrix.py``: no es una vista de grupos, así que ``/admin/groups/`` nunca lleva a ella.
carpeta compartida. No es una vista de grupos, así que ``/admin/groups/`` nunca lleva a ella.

Todas comparten las acciones (alta, clonar, edición, activar o desactivar, miembros, baja); ``next`` decide a dónde
volver. Y **Importar de…** (``/admin/groups/import``): buscar grupos en el directorio de un método (Entra ID) y darlos de
alta, como Personas → Importar.
"""
from __future__ import annotations

from flask import Blueprint, abort, flash, g, jsonify, make_response, redirect, render_template, request, url_for

from ...core import groups as group_core, named
from ... import providers
from ...core import accounts
from ...core import people
from ...core.audit.details import detail_of
from ...i18n import _, _l, ngettext
from ...settings import runtime_view
from ..context import get_db, runtime, settings
from ..forms import MAX_QUERY, around, back, choice, flash_outcome, keep_search, last_view, pick, posted_search, use_view, yes_no
from ..guards import admin_required, audit_event, user_or_404, wants_json
from .. import search
from .settings.common import save_partial
from ...settings.layers import CONFIG_ORIGINS
from ...text import initials

bp = Blueprint("groups", __name__, url_prefix="/admin/groups")

MAX_SEARCH_RESULTS = 25      # importar: al buscar, lo que empieza por lo escrito
PAGE_SIZE_ALL = 50     # importar: «Mostrar todos», grupos por página (los siguientes, al bajar)
MAX_IMPORT = 200       # importar: «Importar seleccionados», grupos por envío


_audit = audit_event


def _shares() -> list[dict]:
    return settings()["storage"]["shares"]


@bp.app_template_filter("group_label")
def _group_label(group) -> str:
    return group_core.label(group)


@bp.app_template_filter("group_description")
def _group_description(group) -> str:
    return group_core.description(group)


@bp.app_template_filter("group_initials")
def _group_initials(group) -> str:
    """Iniciales para el avatar cuadrado del grupo, de su nombre visible."""
    return initials(group_core.label(group))


@bp.route("/directory/<method>/search", methods=["POST"])
@admin_required
def directory_search(method: str):
    """Buscador de grupos por nombre en el directorio de un método (el alta de grupo, los grupos de los ajustes de
    Entra ID): JSON. Lo buscado llega en el cuerpo (``{"q": …}``), nunca en la URL."""
    text = str((request.get_json(silent=True) or {}).get("q") or "")[:MAX_QUERY]
    for _m, directory in group_core.directories(settings(), method):
        found = directory.search(text)
        # readable: si se pudo leer (sin permiso o sin red, None: el buscador de los ajustes lo dice)
        return jsonify(groups=found or [], available=directory.configured(), readable=found is not None)
    abort(404)


MAX_DETAILS = 200      # cuántos grupos se preguntan de una vez (los de la tabla de grupos y roles de un proveedor)


@bp.route("/directory/<method>/details", methods=["POST"])
@admin_required
def directory_details(method: str):
    """Lo que sabe el directorio de un método de los grupos dados (``{"external_ids": [Object IDs]}`` en el cuerpo, nunca en la
    URL): ``{"known_groups": {id en minúsculas: {label, kind}}}``. La tabla de grupos y roles de la pestaña del proveedor lo pide
    después de pintarse (admin/group-picker.js): abrir la página nunca espera al directorio."""
    ids = (request.get_json(silent=True) or {}).get("external_ids")
    wanted = sorted({str(i).strip().lower() for i in ids if isinstance(i, str) and i.strip()}
                    if isinstance(ids, list) else set())[:MAX_DETAILS]
    if not any(True for _m in group_core.directories(settings(), method)):
        abort(404)
    known = group_core.directory_details(settings(), wanted, only=method) if wanted else {}
    return jsonify(known_groups={str(k).lower(): {"label": v["label"], "kind": v.get("kind", "group")} for k, v in known.items()})


@bp.route("/directory/<method>/roles")
@admin_required
def directory_roles(method: str):
    """Los roles de la aplicación del método (Entra ID: sus App Roles), para el buscador de los ajustes (JSON).
    ``readable`` falso si no se pueden leer (falta Application.Read.All…)."""
    for _m, directory in group_core.directories(settings(), method):
        found = directory.roles()
        return jsonify(roles=found or [], readable=found is not None)
    abort(404)


def _importers() -> list:
    """Los métodos de los que se pueden importar grupos ahora (el botón «Importar»): con directorio de grupos que
    sepa listarlos (Entra ID con Group.Read.All)."""
    cfg = settings()
    return [m for m in providers.methods()
            if m.external_groups and m.enabled(cfg) and (d := m.directory(m.section(cfg))) is not None
            and d.configured()]


@bp.context_processor
def _labels():
    return {"group_source_labels": group_core.group_source_labels(), "source_labels": accounts.source_labels(),
            "group_sources": group_core.group_sources(),
            "group_import_options": lambda: [(m.label, url_for("groups.import_view", method=m.key)) for m in _importers()],
            # Lo de serie del grupo admins (la sugerencia de sus campos en Perfil)
            "builtin_label": str(group_core.BUILTIN_LABEL), "builtin_description": str(group_core.BUILTIN_DESCRIPTION)}


def _group_or_404(group_uid: str):
    """El grupo por su identificador público (el de las direcciones); 404 si no existe."""
    group = group_core.get_by_uid(get_db(), group_uid)
    if group is None:
        abort(404)
    return group


def _form_data(f=None) -> dict:
    """Los campos del grupo del formulario (o de ``f``: la URL, al venir de «Dar de alta» un grupo detectado)."""
    f = request.form if f is None else f
    return {"label": f.get("label", "").strip(), "description": f.get("description", "").strip(),
            "source": f.get("source", group_core.LOCAL), "external_id": f.get("external_id", "").strip()}


# --------------------------------------------------------------------------- entrada y vista A

@bp.route("/")
@admin_required
def index():
    return redirect(url_for(f"groups.{last_view('groups_view')}_view"))


def _filtered() -> tuple[dict, list]:
    """La búsqueda de Lista y Paneles (``?q=``, ``?source=``, ``?enabled=``) y los grupos que casan."""
    f = {"q": request.args.get("q", "").strip(), "source": choice("source", group_core.group_sources(), ""),
         "enabled": yes_no("enabled")}
    return f, group_core.list_all(get_db(), query=f["q"], source=f["source"] or None, enabled=f["enabled"])


def _detected() -> tuple[list, list]:
    """Los grupos sin dar de alta (los que llegan al iniciar sesión o usan las carpetas) y, aparte, los roles de la
    aplicación que el proveedor manda junto a ellos."""
    return group_core.split_detected(settings(), group_core.detected(get_db(), _shares()))


@bp.route("/list")
@admin_required
def list_view():
    use_view("groups_view", "list")
    filters, rows = _filtered()
    shares = _shares()
    return render_template("admin/groups/list.html", groups=rows, filters=filters, pending=len(_detected()[0]),
                           shares_by_group={r["id"]: group_core.shares_of(r, shares) for r in rows},
                           names=group_core.directory_names(settings(), [r["external_id"] for r in rows
                                                                         if r["external_id"]]))


@bp.route("/pending")
@admin_required
def pending_view():
    """La tercera vista de Grupos: los que no están dados de alta, con su nombre del directorio de su proveedor."""
    use_view("groups_view", "pending")
    detected, roles = _detected()
    return render_template("admin/groups/pending.html", detected=detected, detected_roles=roles, pending=len(detected),
                           names=group_core.directory_names(settings(), [d["external_id"] for d in detected]))


def _original():
    """El grupo que se clona (``?copy=<uid>``, también al enviar), o ``None``."""
    uid = request.values.get("copy", "")
    return group_core.get_by_uid(get_db(), uid) if uid else None


def _after_create(group):
    """A dónde ir tras crear un grupo: desde Paneles, a su ficha en Paneles; si no, a ``next`` o a su ficha."""
    if request.form.get("next", "").startswith(url_for("groups.panel_view")):
        return redirect(url_for("groups.panel_view", group_uid=group["uid"]))
    return back(url_for("groups.edit", group_uid=group["uid"]))


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    """Alta de un grupo; con ``copy``, **Clonar**: el alta rellena con lo del original (nombre «X (copia)», descripción,
    rol y cuota) y la opción de copiar sus miembros y su acceso a carpetas. El clon siempre es local."""
    original, error = _original(), None
    form = {**_form_data(request.args),
            "source": choice("source", group_core.group_sources(), group_core.LOCAL), "role": "", "home_quota_mb": ""}
    if original is not None:
        label = named.copy_label(group_core.label(original), [r["label"] for r in group_core.list_all(get_db())], 200)
        form.update(label=label, source=group_core.LOCAL,
                    description=group_core.description(original), external_id="",
                    role="" if original["builtin"] else original["role"] or "",
                    home_quota_mb=_shares_quota(original["uid"]))
    elif request.method == "GET":
        _fill_from_directory(form)
    if request.method == "POST":
        form = {**_form_data(), "role": request.form.get("role", ""), "home_quota_mb": request.form.get("home_quota_mb", "")}
        data = {k: form[k] for k in ("label", "description", "source", "external_id")}
        if original is None:
            _fill_from_directory(data)
        picked, missing = _picked_people()
        try:
            if missing:
                raise group_core.GroupError(_("These users do not exist: %(names)s", names=", ".join(missing)), "member_names")
            if original is not None:
                group_id = group_core.clone_group(get_db(), original, label=data["label"],
                                                  description=data["description"],
                                                  with_members=request.form.get("copy_members") == "1")
            else:
                group_id = group_core.create_group(get_db(), **data)
        except group_core.GroupError as exc:
            error = exc
        else:
            group = group_core.get_by_id(get_db(), group_id)
            _audit("group_created", group_core.label(group), detail_of(
                source=group["source"], external_id=group["external_id"],
                from_=group_core.label(original) if original is not None else None))
            for person in picked:
                group_core.add_member(get_db(), group, person)
                _audit("group_member_added", group_core.label(group), detail_of(member=person["username"]))
            _settings_of_new(group, original)
            flash(_("Group «%(name)s» created.", name=group_core.label(group)), "ok")
            return _after_create(group)
    picked = _picked_people()[0] if request.method == "POST" else []
    return render_template("admin/groups/form.html", group=None, form=form, next_url=request.values.get("next", ""),
                           from_directory=False, original=original, picked=[people.choice(u) for u in picked],
                           copy_counts=_copy_counts(original) if original is not None else None, **_record_page(),
                           error=error), 400 if error else 200


def _record_page(group=None) -> dict:
    """Lo de alrededor de la ficha de ``group`` o del alta (``None``): la cabecera y la lista de todos."""
    groups = group_core.list_all(get_db())
    return {"groups": around(groups, group), "group_count": len(groups), "view": last_view("groups_view"),
            "pending": len(_detected()[0])}


def _picked_people() -> tuple[list, list[str]]:
    """Las personas elegidas en el alta: las del buscador (``user_uids``) y, sin JavaScript, las escritas
    (``member_names``, usuarios separados por comas). Devuelve (personas sin repetir, usuarios que no existen)."""
    found, missing, seen = [], [], set()
    wanted = [people.get_by_uid(get_db(), uid) for uid in request.form.getlist("user_uids") if uid]
    for name in [n.strip() for n in request.form.get("member_names", "").split(",") if n.strip()]:
        person = people.get_by_username(get_db(), name)
        if person is None:
            missing.append(name)
        wanted.append(person)
    for person in wanted:
        if person is not None and person["id"] not in seen:
            seen.add(person["id"])
            found.append(person)
    return found, missing


def _copy_counts(original) -> dict:
    """Lo que se copiaría al clonar: cuántos miembros y a cuántas carpetas da acceso."""
    return {"member_count": len(group_core.members(get_db(), original)),
            "share_count": len(group_core.shares_of(original, _shares()))}


def _settings_of_new(group, original) -> None:
    """Rol, cuota y (al clonar) acceso a carpetas del grupo recién creado: son ajustes, se guardan aparte. Lo que no
    se puede (cuota fijada en config.json, carpeta de config.json…) se avisa sin deshacer el alta."""
    try:
        if request.form.get("role") and group_core.set_role(get_db(), group, request.form.get("role"),
                                                            g.user["username"]):
            _audit("group_role_changed", group_core.label(group), detail_of(role=request.form.get("role")))
        _save_group_quota(group["uid"], request.form.get("home_quota_mb"))
    except group_core.GroupError as exc:
        flash(exc.message, "error")
    if original is None or request.form.get("copy_access") != "1":
        return
    shares = runtime_view(settings())["storage"]["shares"]
    copied, skipped = [], []
    for share in group_core.shares_of(original, _shares()):
        if share.get("origin") in CONFIG_ORIGINS:
            skipped.append(share["label"])
            continue
        shares = group_core.apply_access(shares, group, share["uid"], share["access_level"])
        copied.append(f"{group_core.label(group)}@{share['address']}:{share['access_level']}")
    if copied:
        _draft, error = save_partial(lambda: {"storage": {"shares": shares}}, strict=True)
        if error:
            flash(_("The access to shared folders was not copied: %(error)s", error=error.message), "error")
        else:
            _audit("group_access_updated", None, detail_of(access=", ".join(copied)[:500]))
    if skipped:
        flash(_("Shared folders set in config.json are not changed from the web: give access to the new group "
                "there (%(shares)s).", shares=", ".join(skipped)), "warn")


def _fill_from_directory(form: dict) -> None:
    """Grupo externo: lo que falte (nombre y descripción) sale del directorio de su proveedor (Entra ID)."""
    if form["source"] == group_core.LOCAL or not form["external_id"]:
        return
    if not form["label"] or not form["description"]:
        info = group_core.directory_details(settings(), [form["external_id"]], form["source"]).get(
            form["external_id"].lower(), {})
        form["label"] = form["label"] or info.get("label", "")
        if not form["description"] and request.method == "GET":  # al guardar, vacía puede ser a propósito
            form["description"] = info.get("description", "")


@bp.route("/register-detected", methods=["POST"])
@admin_required
def register_detected():
    """Da de alta de una vez los grupos sin dar de alta que llegan de un proveedor, con el nombre y la
    descripción de su directorio (Entra ID)."""
    pending = [d for d in _detected()[0] if d["source"]]   # sin App Roles
    wanted = set(request.form.getlist("external_ids"))
    if wanted:
        pending = [d for d in pending if d["external_id"] in wanted]
    infos = {}
    for source in {d["source"] for d in pending}:
        infos.update(group_core.directory_details(settings(), [d["external_id"] for d in pending if d["source"] == source],
                                                  source))
    created, errors = [], []
    for d in pending:
        try:
            group_id = group_core.register_external(get_db(), source=d["source"], external_id=d["external_id"],
                                                    info=infos.get(d["external_id"]))
        except group_core.GroupError as exc:
            errors.append(f"{d['id']}: {exc.message}")
            continue
        group = group_core.get_by_id(get_db(), group_id)
        _audit("group_created", group_core.label(group), detail_of(source=group["source"], external_id=group["external_id"]))
        created.append(group_core.label(group))
    flash_outcome(ngettext("Group registered: %(names)s.", "%(num)s groups registered: %(names)s.", len(created),
                           names=", ".join(created)) if created else None, errors)
    if not created and not errors:
        flash(_("There were no groups to register."), "info")
    return back(url_for("groups.index"))


def _quota_lock(uid: str) -> str:
    """Si la cuota de ese grupo (por su uid) está fijada en config.json o en el entorno (las demás se guardan en el
    grupo)."""
    if uid in runtime().config_entities()["group_quotas"]:
        return _("The quota of this group is set in config.json or the environment and cannot be changed from the web.")
    return ""


def _shares_quota(uid: str):
    """Cuota de la carpeta personal de los miembros del grupo (MB, por su uid), o ``""`` si no tiene."""
    value = settings()["quotas"].get("group_quotas", {}).get(uid)
    return "" if value is None else value


def _save_group_quota(uid: str, raw: str | None) -> None:
    """Guarda la cuota del grupo (por su uid) en ``quotas.group_quotas`` (vacía = sin cuota de grupo).
    :class:`GroupError` si no es un número o si ese ajuste está fijado en config.json."""
    if raw is None:
        return
    raw = raw.strip()
    if raw and not raw.isdigit():
        raise group_core.GroupError(_("The quota must be a whole number of MB (0 = no quota; empty = none)."),
                                    "home_quota_mb")
    current = settings()["quotas"].get("group_quotas", {})
    wanted = int(raw) if raw else None
    if current.get(uid) == wanted:
        return
    quotas = dict(runtime_view(settings())["quotas"].get("group_quotas") or {})
    if wanted is None:
        quotas.pop(uid, None)
    else:
        quotas[uid] = wanted
    _draft, error = save_partial(lambda: {"quotas": {"group_quotas": quotas}}, strict=True)
    if error:
        raise group_core.GroupError(error.message, "home_quota_mb") from error


def _sync_from_directory(group):
    """Grupo de un proveedor que su directorio conoce: se le ponen su nombre y descripción de allí. Devuelve
    (grupo al día, si vienen del directorio)."""
    if group["builtin"] or not group["external_id"] or group["source"] == group_core.LOCAL:
        return group, False
    info = group_core.directory_details(settings(), [group["external_id"]], group["source"])
    if not info:
        return group, False
    group_core.refresh_details(get_db(), group["source"], info)
    return group_core.get_by_id(get_db(), group["id"]), True


@bp.route("/<group_uid>", methods=["GET", "POST"])
@admin_required
def edit(group_uid: str):
    """La ficha de un grupo y guardarla. Lo que no llega en el formulario se queda como está; del grupo de serie solo
    se cambian el nombre y la descripción, y de uno enlazado a un directorio esos dos los pone el directorio."""
    group, from_directory = _sync_from_directory(_group_or_404(group_uid))
    form, error = dict(group), None
    if request.method == "POST" and group["builtin"]:
        # Del de serie, solo el nombre visible y la descripción (vacíos: los de serie, traducidos)
        group_core.update_builtin(get_db(), group, label=request.form.get("label", ""),
                                  description=request.form.get("description", ""))
        _audit("group_updated", group_core.label(group), detail_of(fields=("label", "description")))
        flash(_("Changes saved."), "ok")
        return back(url_for("groups.edit", group_uid=group_uid))
    if request.method == "POST":
        data = _form_data()
        # Lo que no llega en el formulario se queda como está
        for key in ("label", "description", "source", "external_id"):
            if key not in request.form:
                data[key] = group[key] or ""
        if from_directory and data["source"] == group["source"] and data["external_id"].lower() == group["external_id"]:
            data.update(label=group["label"], description=group["description"])  # los pone el directorio
        try:
            group_core.update_group(get_db(), group, **data)
            _save_group_quota(group["uid"], request.form.get("home_quota_mb"))
            if "role" in request.form and group_core.set_role(get_db(), group, request.form.get("role"),
                                                              g.user["username"]):
                _audit("group_role_changed", group_core.label(group), detail_of(role=request.form.get("role") or "none"))
        except group_core.GroupError as exc:
            error = exc
            form.update(data)
            if "role" in request.form:
                form["role"] = request.form["role"]
        else:
            _audit("group_updated", group_core.label(group), detail_of(source=data["source"], external_id=data["external_id"]))
            flash(_("Changes saved."), "ok")
            return back(url_for("groups.edit", group_uid=group_uid))
    form["home_quota_mb"] = request.form.get("home_quota_mb", form.get("home_quota_mb")) if request.method == "POST"         else _shares_quota(group["uid"])
    return render_template("admin/groups/record.html", group=group, form=form, from_directory=from_directory,
                           **_record_page(group), quota_lock=_quota_lock(group["uid"]),
                           members=group_core.members(get_db(), group),
                           shares=group_core.shares_of(group, _shares()), error=error,
                           next_url=request.form.get("next", "")), 400 if error else 200


@bp.route("/<group_uid>/status", methods=["POST"])
@admin_required
def set_enabled(group_uid: str):
    """Activar o desactivar (``enabled`` = 1 o 0). Desactivado se conserva entero, pero no da nada a sus miembros."""
    group = _group_or_404(group_uid)
    enabled = request.form.get("enabled") == "1"
    try:
        changed = group_core.set_enabled(get_db(), group, enabled)
    except group_core.GroupError as exc:
        flash(exc.message, "error")
    else:
        if changed:
            _audit("group_enabled" if enabled else "group_disabled", group_core.label(group))
            flash(_("Group «%(name)s» enabled.", name=group_core.label(group)) if enabled else
                  _("Group «%(name)s» disabled: its members no longer get its shared folders, role or quota.",
                    name=group_core.label(group)), "ok")
    return back(url_for("groups.edit", group_uid=group_uid))


@bp.route("/<group_uid>/delete", methods=["POST"])
@admin_required
def delete(group_uid: str):
    group = _group_or_404(group_uid)
    try:
        group_core.delete_group(get_db(), group)
    except group_core.GroupError as exc:
        flash(exc.message, "error")
        return redirect(url_for("groups.edit", group_uid=group_uid))
    _audit("group_deleted", group_core.label(group))
    try:
        _save_group_quota(group["uid"], "")  # su cuota ya no aplica a nadie
    except group_core.GroupError:
        pass  # fijada en config.json: un grupo que no existe no da cuota a nadie
    flash(_("Group «%(name)s» deleted. Users and files have not been touched.", name=group["label"]), "ok")
    return redirect(url_for("groups.index"))


MEMBER_CHOICES = 20      # las personas que enseña el buscador de «Añadir» (escribiendo más, se acota)


def _member_done(group_uid: str, message: str, ok: bool = True):
    """Lo que contesta añadir o quitar un miembro: sin recargar (JSON a ``form[data-quiet]``, que renueva la lista y su
    número) o, sin JavaScript, el aviso y vuelta a la página."""
    if wants_json():
        return jsonify(ok=ok, message=message)
    flash(message, "ok" if ok else "error")
    return back(url_for("groups.edit", group_uid=group_uid))


@bp.route("/<group_uid>/members/candidates", methods=["POST"])
@admin_required
def member_candidates(group_uid: str):
    """El buscador de «Añadir» de los miembros (JSON; lo buscado en el cuerpo, nunca en la URL): personas por nombre,
    usuario o correo (core/people.search); las que ya son miembros, marcadas."""
    group = _group_or_404(group_uid)
    return _people_found({m["uid"] for m in group_core.members(get_db(), group)})


@bp.route("/members/search", methods=["POST"])
@admin_required
def member_search():
    """El mismo buscador para un grupo que aún no existe (el alta: las personas se eligen antes de crearlo)."""
    return _people_found(set())


def _people_found(inside: set[str]):
    """Personas por nombre, usuario o correo (core/people.search; lo buscado en el cuerpo, nunca en la URL), con las
    de ``inside`` (uid) marcadas como miembros."""
    text = str((request.get_json(silent=True) or {}).get("q") or "")[:MAX_QUERY].strip()
    found = people.search(get_db(), text)
    return jsonify(people=[{**people.choice(u), "member": u["uid"] in inside} for u in found[:MEMBER_CHOICES]],
                   more_count=max(0, len(found) - MEMBER_CHOICES))


@bp.route("/<group_uid>/members", methods=["POST"])
@admin_required
def member_add(group_uid: str):
    """Añade a una persona: la elegida en el buscador (``user_uid``) o, sin JavaScript, la escrita (``username``)."""
    group = _group_or_404(group_uid)
    uid = request.form.get("user_uid", "").strip()
    username = request.form.get("username", "").strip()
    user = people.get_by_uid(get_db(), uid) if uid else (people.get_by_username(get_db(), username) if username else None)
    if user is None:
        return _member_done(group_uid, _("The user %(name)s does not exist.", name=repr(username or uid)), ok=False)
    try:
        group_core.add_member(get_db(), group, user)
    except group_core.GroupError as exc:
        return _member_done(group_uid, exc.message, ok=False)
    _audit("group_member_added", group_core.label(group), detail_of(member=user["username"]))
    return _member_done(group_uid, _("«%(user)s» added to the group «%(group)s».", user=people.shown_name(user),
                                     group=group_core.label(group)))


@bp.route("/<group_uid>/members/<user_uid>/remove", methods=["POST"])
@admin_required
def member_remove(group_uid: str, user_uid: str):
    group = _group_or_404(group_uid)
    user = user_or_404(user_uid)
    try:
        group_core.remove_member(get_db(), group, user, g.user)
    except group_core.GroupError as exc:
        return _member_done(group_uid, exc.message, ok=False)
    _audit("group_member_removed", group_core.label(group), detail_of(member=user["username"]))
    return _member_done(group_uid, _("«%(user)s» removed from the group «%(group)s».", user=people.shown_name(user),
                                     group=group_core.label(group)))


# --------------------------------------------------------------------------- vista B

@bp.route("/panel")
@admin_required
def panel_view():
    use_view("groups_view", "panel")
    filters, rows = _filtered()
    current = pick(rows, request.args.get("group_uid"))
    ctx = {"from_directory": False}
    if current is not None:
        current, from_directory = _sync_from_directory(current)
        ctx = {"from_directory": from_directory, "members": group_core.members(get_db(), current),
               "shares": group_core.shares_of(current, _shares()),
               "form": {**dict(current), "home_quota_mb": _shares_quota(current["uid"])},
               "quota_lock": _quota_lock(current["uid"])}
    return render_template("admin/groups/panel.html", groups=rows, group=current, filters=filters,
                           pending=len(_detected()[0]), **ctx)


# --------------------------------------------------------------------------- importar de un directorio

@bp.route("/import", methods=["GET", "POST"])
@admin_required
def import_view():
    """Buscar grupos en el directorio de un método (Entra ID) y darlos de alta: el nombre y la descripción de allí y
    un identificador sacado del nombre, como «Dar de alta» un grupo detectado. Lo que manda el navegador es solo el
    identificador del grupo, que se vuelve a leer del directorio."""
    methods = _importers()
    if not methods:
        flash(_("No sign-in method can import groups now (for Microsoft Entra ID: enabled, with the client secret "
                "and the Group.Read.All permission)."), "error")
        return redirect(url_for("groups.index"))
    key = request.values.get("method") or methods[0].key
    method = next((m for m in methods if m.key == key), methods[0])
    directory = method.directory(method.section(settings()))
    query, searching = posted_search("group_import_q")
    show_all = request.values.get("all") == "1" and not query
    if request.method == "POST" and not searching:
        single = request.form.get("external_id", "")
        wanted = [single] if single else list(dict.fromkeys(request.form.getlist("external_ids")))[:MAX_IMPORT]
        infos = directory.details([w.lower() for w in wanted]) if wanted else {}
        created, errors = [], []
        for external_id in wanted:
            info = infos.get(external_id.lower())
            if info is None:
                errors.append(_("The group %(id)s is not in the directory.", id=external_id))
                continue
            try:
                group_id = group_core.register_external(get_db(), source=method.key, external_id=external_id, info=info)
            except group_core.GroupError as exc:
                errors.append(f"{info['label']}: {exc.message}")
                continue
            group = group_core.get_by_id(get_db(), group_id)
            _audit("group_created", group_core.label(group), detail_of(source=group["source"], external_id=group["external_id"], flow="import"))
            created.append(group_core.label(group))
        flash_outcome(ngettext("Group registered: %(names)s.", "%(num)s groups registered: %(names)s.", len(created),
                               names=", ".join(created)) if created else None, errors)
        if not wanted:
            flash(_("Select at least one group."), "error")
        keep_search("group_import_q", query)
        return redirect(url_for("groups.import_view", method=method.key,
                                all="1" if request.form.get("all") == "1" else None))
    found, following = None, ""
    if show_all:
        page = directory.list(request.args.get("cursor", "")[:4096], PAGE_SIZE_ALL)
        found, following = page if page is not None else (None, "")
    elif len(query) >= 2:
        found = directory.search(query, MAX_SEARCH_RESULTS)
    rows = [{"group": item, "imported": group_core.get_by_external(get_db(), method.key, item["external_id"])}
            for item in found or []]
    next_url = url_for("groups.import_view", method=method.key, all="1", cursor=following, fragment="rows") if following else ""
    context = {"methods": methods, "method": method, "query": query, "rows": rows, "show_all": show_all,
               "failed": (show_all or len(query) >= 2) and found is None, "limit": MAX_SEARCH_RESULTS, "next_url": next_url}
    if request.args.get("fragment") == "rows":
        # Solo las filas de la página siguiente (al bajar); la dirección de la otra, en X-StorageWeb-Next
        resp = make_response(render_template("admin/groups/_import_rows.html", **context))
        resp.headers["X-StorageWeb-Next"] = next_url
        return resp
    if request.values.get("fragment") == "results":
        # Solo los resultados: la búsqueda mientras se escribe (admin/directory-import.js)
        return render_template("admin/groups/_import_results.html", **context)
    return render_template("admin/groups/import.html", **context)


search.action("users", _l("New group"), "groups.new", words="crear grupo add create", order=20)


@search.provider("group", _l("Groups"), order=20)
def _search_groups(terms, conn, cfg):
    return [search.item("group", group_core.label(row), group_core.description(row) or "",
                        url_for("groups.edit", group_uid=row["uid"]), icon="users")
            for row in group_core.list_all(conn)
            if search.matches(terms, group_core.label(row), group_core.description(row), row["external_id"], row["uid"])]
