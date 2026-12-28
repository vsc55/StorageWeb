"""Seguridad → Credenciales (solo rol admin): usuarios, contraseñas, claves y secretos guardados una vez y usados en
varios sitios (hoy, las ubicaciones externas). core/credentials; qué es cada tipo, settings/credentials.py.

Una banda arriba y dos pestañas a la izquierda, como *Almacenamiento externo*: *Ahora* (``/``: si entran, cuándo toca
cambiarlas, lo escrito a mano que se repite, las que nadie usa, dónde viven y lo que ha pasado) y *Credenciales*
(``/<uid>``: todas colgando de ella y la ficha de la elegida, con sus pestañas Resumen, La usan, Cambiar e Historia).
Los secretos nunca vuelven a la página: dejarlos vacíos conserva los guardados.

Se guardan como el resto de ajustes (``security.credentials``: una lista por uid, campo a campo; lo fijado en
config.json o en el entorno no se cambia desde aquí).
"""
from __future__ import annotations

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from ...core import credentials as core
from ...core.audit.details import detail_of
from ...core.credentials import page as credential_page
from ...i18n import _, duration_since, ngettext
from ...settings import credentials as kinds
from ...settings.env import env_name
from ..context import get_db, maintenance_state, runtime, settings
from ..guards import admin_required, audit_event, wants_json
from .settings.common import save_partial

bp = Blueprint("credentials", __name__, url_prefix="/admin/credentials")

TABS = ("summary", "uses", "change", "history")


def _shell() -> dict:
    """Lo de toda la página: cada credencial con sus usos y si entra en ellos (sin conectar), las cifras y la banda."""
    cfg = settings()
    rows = credential_page.rows(cfg, maintenance_state(), runtime().locked())
    counts = credential_page.counts(cfg, rows)
    return {"rows": rows, "counts": counts, "band": credential_page.band(counts), "kinds": kinds.KINDS}


def _with_urls(found: list[dict]) -> list[dict]:
    """Cada sitio con la página donde se elige su credencial (``url``), su nombre y su icono."""
    for p in found:
        text, icon = credential_page.PLACES[p["kind"]]
        p.update(url=_use_url(p["kind"], p["uid"]), kind_text=str(text) % {"type": p["type"]}, icon=icon)
    return found


def _tested(failed: int, count: int, draft: bool = False) -> str:
    """El detalle de ``credential_tested``: ``result=`` ok|failed, en cuántos sitios de los que la usan (``count``)
    no entra (``failed_count``) y ``draft=yes`` si se probó lo escrito."""
    return detail_of(result="failed" if failed else "ok", failed_count=failed or None, count=count, draft=draft or None)


def _row(uid: str) -> dict:
    found = next((r for r in _shell()["rows"] if r["credential"]["uid"] == uid), None)
    if found is None:
        abort(404)
    return found


def _env_names(uid: str, names) -> dict[str, str]:
    """La variable de entorno de cada campo (``STORAGEWEB_SECURITY__CREDENTIALS__<UID>__<CAMPO>``)."""
    prefix = env_name(kinds.PATH) + "__" + uid.upper().replace("-", "_") + "__"
    return {name: prefix + name.upper() for name in names}


@bp.route("/")
@admin_required
def index():
    """*Ahora*: si entran, cuándo toca cambiarlas, lo escrito a mano que se repite, las que nadie usa, dónde viven y
    lo que ha pasado."""
    shell = _shell()
    cfg = settings()
    return render_template("admin/credentials/index.html", due=core.due_list(cfg),
                           story=credential_page.story(get_db(), cfg), story_icons=credential_page.ICONS,
                           story_tones=credential_page.TONES, where_labels=credential_page.ORIGIN_LABELS,
                           where_icons=credential_page.ORIGIN_ICONS, original_uid=None, **shell)


def _render(uid: str, status: int = 200, error: str | None = None, form: dict | None = None):
    shell = _shell()
    row = next((r for r in shell["rows"] if r["credential"]["uid"] == uid), None)
    if row is None:
        abort(404)
    cfg = settings()
    cred, spec = row["credential"], row["kind"]
    _with_urls(row["uses"])
    for use in row["uses"]:
        if use.get("test"):
            use["ago"] = duration_since(use["test"].get("at"))
    return render_template(
        "admin/credentials/edit.html", row=row, credential=cred, spec=spec, original_uid=uid, error=error, form=form or {},
        has_secret={name: bool(cred.get(name)) for name in spec.secrets},
        public={name: cred.get(name) for name in spec.public},
        linkable=_with_urls(core.can_link(cfg, cred)), env_names=_env_names(uid, ("kind", "label", *spec.names)),
        story=credential_page.story(get_db(), cfg, cred["label"]), story_icons=credential_page.ICONS,
        story_tones=credential_page.TONES, where_labels=credential_page.ORIGIN_LABELS, where_icons=credential_page.ORIGIN_ICONS,
        changed_ago=duration_since(cred["changed_at"]) if cred.get("changed_at") else "", **shell), status


KINDS_OF_PLACE = ("location", "ldap", "smtp", "oidc", "m365")


def _use_of(value: str) -> tuple[str, str] | None:
    """``kind:uid`` (``location:<uid>``, ``ldap:<uid>``, ``smtp:smtp``) → ``(kind, uid)``; ``None`` si no es uno."""
    kind, _sep, uid = str(value or "").strip().lower().partition(":")
    return (kind, uid) if kind in KINDS_OF_PLACE and uid else None


def _use_url(kind: str, uid: str) -> str:
    """La página donde se elige la credencial de un sitio (a la que se vuelve al crearla desde allí)."""
    if kind == "location":
        return url_for("locations.edit", uid=uid, tab="connection")
    if kind == "ldap":
        return url_for("settings.page", page_key="auth", _anchor=f"p-ldap-{uid}")
    if kind == "oidc":
        return url_for("settings.page", page_key="auth", _anchor=f"p-oidc-{uid}")
    if kind == "m365":
        return url_for("settings.page", page_key="notifications", _anchor="f-notifications-email-graph_credential")
    return url_for("settings.page", page_key="notifications", _anchor="f-notifications-email-credential")


def _use_label(cfg: dict, kind: str, uid: str) -> str:
    return next((p["label"] for p in core.all_uses(cfg) if p["kind"] == kind and p["uid"] == uid), uid)


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    """*Nueva credencial*: primero de qué tipo (una tarjeta por tipo, ``?kind=`` la elige) y sus datos. Con
    ``?use=<kind>:<uid>`` (desde donde se elige una: una ubicación, un directorio LDAP, el correo SMTP), al crearla
    ese sitio pasa a usarla y se vuelve a él."""
    use_key = request.values.get("use", "")
    if request.method == "POST":
        return _create(_use_of(use_key), use_key)
    copied = core.find(settings(), request.args.get("copy", "")) if request.args.get("copy") else None
    draft = core.clone(settings(), copied) if copied else kinds.blank(request.args.get("kind") or "password")
    if request.args.get("kind") and request.args["kind"] not in kinds.KINDS:
        abort(404)
    use = _use_of(use_key)
    if use and not copied:
        found = next((p for p in core.all_uses(settings()) if (p["kind"], p["uid"]) == use), None)
        if found and found.get("client_id") and draft["kind"] == "app_secret":
            draft["client_id"] = found["client_id"]          # de esa misma aplicación
    return render_template("admin/credentials/new.html", draft=draft, use=use_key if use else "",
                           back=_use_url(*use) if use else url_for("credentials.index"), error=None,
                           original_uid=None, **_shell())


def _create(use: tuple[str, str] | None, use_key: str):
    """Guarda una credencial nueva. ``use`` (tipo y nombre): se ha creado desde algo que la va a usar, así que se le
    pone en el mismo guardado y se vuelve allí. Con un error, el formulario otra vez."""
    cfg = settings()
    try:
        new_items, cred = core.create(cfg, request.form, g.user["username"])
        partial = {"security": {"credentials": new_items}}
        if use:
            partial.update(core.link({**cfg, "security": {**cfg["security"], "credentials": new_items}}, *use,
                                     cred["uid"]))
    except core.CredentialError as exc:
        return _new_again(use, use_key, exc)
    _draft, error = save_partial(lambda: partial)
    if error:
        return _new_again(use, use_key, error)
    audit_event("credential_created", cred["label"], detail_of(kind=cred["kind"]))
    if use:
        label = _use_label(settings(), *use)
        audit_event("credential_linked", cred["label"], detail_of(kind=use[0], location=label))
        flash(_("Credential «%(name)s» created: «%(location)s» uses it now.", name=cred["label"], location=label),
              "ok")
        return redirect(_use_url(*use))
    flash(_("Credential «%(name)s» created.", name=cred["label"]), "ok")
    return redirect(url_for("credentials.edit", uid=cred["uid"]))


def _new_again(use, use_key: str, error):
    draft = {**kinds.blank(request.form.get("kind") or "password"),
             **{k: v for k, v in request.form.items() if k not in kinds.SECRETS and not k.startswith("_")}}
    return render_template("admin/credentials/new.html", draft=draft, use=use_key if use else "",
                           back=_use_url(*use) if use else url_for("credentials.index"), error=error,
                           original_uid=None, **_shell()), 400


@bp.route("/<uid>", methods=["GET", "POST"])
@admin_required
def edit(uid: str):
    """La ficha. Al guardar, ``part`` dice qué: ``details`` (nombre, descripción, cuándo cambiarla: la ventana del
    lápiz y el Resumen) o ``change`` (sus campos nuevos: la pestaña Cambiar)."""
    if request.method == "GET":
        return _render(uid)
    row = _row(uid)
    if row["definition"]["defined"]:
        flash(_("It is set in config.json or the environment: change it there."), "error")
        return redirect(url_for("credentials.edit", uid=uid))
    part = request.form.get("part", "details")
    form = {k: v for k, v in request.form.items() if k not in ("_csrf", "part", "kind")}
    if part == "details":
        form = {k: v for k, v in form.items() if k in ("label", "description", "rotate_by", "warn_days")}
    try:
        new_items, cred, secret_changed = core.update(settings(), uid, form, g.user["username"])
    except core.CredentialError as exc:
        return _render(uid, 400, exc, form)
    _draft, error = save_partial(lambda: {"security": {"credentials": new_items}})
    if error:
        return _render(uid, 400, error, form)
    audit_event("credential_updated", cred["label"], detail_of(fields="secret" if secret_changed else part))
    if part == "change":
        flash(ngettext("«%(name)s» changed: the place that uses it has it now.",
                       "«%(name)s» changed: the %(num)s places that use it have it now.",
                       len(row["uses"]), name=cred["label"]) if row["uses"] else
              _("«%(name)s» changed.", name=cred["label"]), "ok")
    else:
        flash(_("«%(name)s» saved.", name=cred["label"]), "ok")
    return redirect(url_for("credentials.edit", uid=uid, tab="summary"))


@bp.route("/<uid>/test-draft", methods=["POST"])
@admin_required
def test_draft(uid: str):
    """*Cambiar* → *Probar*: lo escrito (sin guardar) y lo guardado en cada sitio que la usa; JSON con la tabla de
    resultados (``html``) y si la nueva entra en todos (``ok``)."""
    row = _row(uid)
    form = {k: v for k, v in request.form.items() if k in row["kind"].names}
    results = core.test_draft(settings(), uid, form)
    ok = all(r["new"]["ok"] is not False for r in results)
    audit_event("credential_tested", row["credential"]["label"],
                _tested(sum(1 for r in results if r["new"]["ok"] is False), len(results), draft=True))
    html = render_template("admin/credentials/_try.html", results=results)
    return jsonify(ok=ok, html=html, failing=[r["label"] for r in results if r["new"]["ok"] is False])


@bp.route("/<uid>/test", methods=["POST"])
@admin_required
def test(uid: str):
    """*Probar en todas*: cada sitio que la usa, con la guardada (se apunta como su última prueba). Sin recargar."""
    row = _row(uid)
    found = core.test_uses(get_db(), settings(), uid)
    bad = [u["label"] for u in row["uses"] if (found.get(u["key"]) or {}).get("ok") is False]
    audit_event("credential_tested", row["credential"]["label"],
                _tested(len(bad), len(found)))
    if not found:
        message, ok = _("Nothing uses it: there is nowhere to test it."), True
    elif bad:
        message, ok = _("It does not get in: %(names)s.", names=", ".join(bad)), False
    else:
        message, ok = ngettext("It gets in the place that uses it.", "It gets in the %(num)s places that use it.",
                               len(found)), True
    return _done(message, ok, uid)


@bp.route("/test-all", methods=["POST"])
@admin_required
def test_all():
    """«Probar todas» (la banda): cada sitio que usa alguna credencial."""
    cfg = settings()
    total, bad = 0, 0
    for cred in cfg["security"].get("credentials") or []:
        found = core.test_uses(get_db(), cfg, cred["uid"])
        failing = sum(1 for t in found.values() if t.get("ok") is False)
        total, bad = total + len(found), bad + failing
        if found:
            audit_event("credential_tested", cred["label"], _tested(failing, len(found)))
    message = (_("Nothing uses them yet.") if not total else
               ngettext("%(num)s place does not get in.", "%(num)s places do not get in.", bad) if bad else
               ngettext("They get in the %(num)s place.", "They get in all %(num)s places.", total))
    return _done(message, not bad, None)


def _done(message: str, ok: bool, uid: str | None):
    if wants_json():
        return jsonify(ok=ok, message=message)
    flash(message, "ok" if ok else "error")
    return redirect(url_for("credentials.edit", uid=uid) if uid else url_for("credentials.index"))


@bp.route("/<uid>/delete", methods=["POST"])
@admin_required
def delete(uid: str):
    row = _row(uid)
    try:
        new_items = core.remove(settings(), uid, removable=row["definition"]["removable"])
    except core.CredentialError as exc:
        flash(exc.message, "error")
        return redirect(url_for("credentials.edit", uid=uid))
    _draft, error = save_partial(lambda: {"security": {"credentials": new_items}})
    if error:
        flash(error.message, "error")
        return redirect(url_for("credentials.edit", uid=uid))
    audit_event("credential_deleted", row["credential"]["label"], detail_of(kind=row["credential"]["kind"]))
    flash(_("Credential «%(name)s» deleted.", name=row["credential"]["label"]), "ok")
    return redirect(url_for("credentials.index"))


@bp.route("/<uid>/link", methods=["POST"])
@admin_required
def link(uid: str):
    """Un sitio (``use`` = ``kind:uid``) pasa a usarla (lo escrito en él se borra): «Usar esta credencial», en *La
    usan* y en *Ahora*."""
    row = _row(uid)
    use = _use_of(request.form.get("use", ""))
    if use is None:
        abort(400)
    cfg = settings()
    try:
        partial = core.link(cfg, *use, uid)
    except core.CredentialError as exc:
        return _done(exc.message, False, uid)
    _draft, error = save_partial(lambda: partial)
    if error:
        return _done(error.message, False, uid)
    label = _use_label(cfg, *use)
    audit_event("credential_linked", row["credential"]["label"], detail_of(kind=use[0], location=label))
    return _done(_("«%(location)s» uses «%(name)s» now.", location=label, name=row["credential"]["label"]), True, uid)


@bp.route("/from/<use_kind>/<use_uid>", methods=["POST"])
@admin_required
def from_use(use_kind: str, use_uid: str):
    """*Guardarla como credencial* (donde se elige una, o *Ahora*): lo escrito en ese sitio pasa a una credencial
    nueva, que el sitio usa desde ya."""
    if use_kind not in KINDS_OF_PLACE:
        abort(404)
    cfg = settings()
    label = _use_label(cfg, use_kind, use_uid)
    try:
        partial, cred = core.from_use(cfg, use_kind, use_uid, g.user["username"], request.form.get("label", ""))
    except core.CredentialError as exc:
        flash(exc.message, "error")
        return redirect(_use_url(use_kind, use_uid))
    _draft, error = save_partial(lambda: partial)
    if error:
        flash(error.message, "error")
        return redirect(_use_url(use_kind, use_uid))
    audit_event("credential_created", cred["label"], detail_of(kind=cred["kind"], from_=label))
    audit_event("credential_linked", cred["label"], detail_of(kind=use_kind, location=label))
    flash(_("Credential «%(name)s» created with what «%(location)s» had; it uses it now.", name=cred["label"],
            location=label), "ok")
    return redirect(url_for("credentials.edit", uid=cred["uid"]))
