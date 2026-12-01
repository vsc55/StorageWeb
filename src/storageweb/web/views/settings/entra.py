"""Entra ID: probar la conexión, asistente y registro de la aplicación con código de dispositivo."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from flask import abort, current_app, flash, g, redirect, render_template, request, session, url_for

from ....core import accounts
from ....core.network import LOOPBACK
from ....core.permissions import role_label
from ....i18n import _, _l
from ....providers.entra import check as entra_check
from ....providers.entra import common as entra_common
from ....providers.entra import register as entra_register
from ...context import external_url, get_db, invalidate_settings, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from ... import search
from . import bp
from ....providers.entra import method as entra_method
from ....providers.entra.sso import SSO_PROVIDERS
from ....settings import ConfigError
from ..auth import redirect_uri as sso_redirect_uri
from . import auth_forms, device_flow
from .common import action_done, back, checked, form_int, save_partial, split_list, to_section
from ....clock import now_iso




def redirect_uri(_ecfg: dict | None = None) -> str:
    """La dirección de vuelta: se calcula siempre (``auth.redirect_uri``), nunca se guarda."""
    return sso_redirect_uri("entra")


def entra_connection() -> dict:
    f = request.form
    data = {"tenant_id": f.get("entra_tenant_id", "").strip(), "client_id": f.get("entra_client_id", "").strip()}
    if f.get("entra_client_secret", "").strip():  # vacío = conservar el actual
        data["client_secret"] = f["entra_client_secret"].strip()
        mark_new_secret()
    return data


def mark_new_secret() -> None:
    device_flow.mark_new_secret("entra")


def secret_is_new() -> bool:
    return device_flow.secret_is_new("entra")


# --------------------------------------------------------------------------- tarjeta de la página «Inicio de sesión»

def _existing_role(role: str, field: str) -> str:
    """Desde la web, solo roles que existen (los de serie o uno propio de Acceso → Roles). En config.json basta la
    forma de una clave: allí no se pueden mirar (si no existe, al entrar cuenta como Usuario)."""
    from ....core import roles  # noqa: PLC0415
    if not roles.exists(get_db(), role):
        raise ConfigError(_("Invalid role: %(role)s", role=role), field)
    return role


def _add_role_mappings(result: dict) -> None:
    """Tras reparar la aplicación: las asociaciones de sus App Roles de StorageWeb (``storageweb.admin`` → Administrador…)
    que falten en ``auth.entra.role_mappings``; las que ya hay, aunque apunten a otro rol, no se tocan. Lo hecho va
    a ``result["fixed"]`` y, si no se puede guardar (fijado en config.json), a ``result["warnings"]``."""
    current = settings()["auth"]["entra"]["role_mappings"]
    have = {k.lower() for k in current}       # «storageweb.user» ya es StorageWeb.User
    missing = {k: v for k, v in (result.get("role_mappings") or {}).items() if k.lower() not in have}
    if not missing:
        return
    _draft, error = save_partial(lambda: {"auth": {"entra": {"role_mappings": {**current, **missing}}}}, strict=True)
    if error is not None:
        result["warnings"].append(_("Role mapping: %(error)s", error=error))
        return
    result["fixed"].append(_("Role mapping added: %(list)s", list=", ".join(
        f"{app_role} → {role_label(settings(), role)}" for app_role, role in missing.items())))


def _role_mappings() -> dict:
    found = _read_role_mappings()
    return {group: _existing_role(role, "auth.entra.role_mappings") for group, role in found.items()}


def _read_role_mappings() -> dict:
    f = request.form
    if "entra_role_mappings" in f:  # formato de texto «grupo = rol», una línea por mapeo
        mappings = {}
        for n, line in enumerate(f.get("entra_role_mappings", "").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, role = line.rpartition("=")
            if not sep or not key.strip():
                raise ConfigError(_("Role mapping, line %(line)s: use the format «group = role»", line=n),
                                  "auth.entra.role_mappings")
            mappings[key.strip()] = role.strip()
        return mappings
    return {grp.strip(): role for grp, role in zip(f.getlist("mapping_group"), f.getlist("mapping_role"))
            if grp.strip()}


def _secret_months() -> int:
    """Cuántos meses vale un secreto que crea StorageWeb (``auth.entra.secret_months``)."""
    return settings()["auth"]["entra"]["secret_months"]


@auth_forms.form_parser("entra")
def _form(method) -> dict:
    f = request.form
    return {
        **entra_connection(),
        "enabled": checked("entra_enabled"),
        "provider": f.get("entra_provider", "oauth2"),
        "scopes": f.get("entra_scopes", "").split(),
        "button_label": f.get("entra_button_label", "").strip(),
        "username_claim": f.get("entra_username_claim", "").strip() or "preferred_username",
        "strip_domain": checked("entra_strip_domain"),
        "allowed_groups": split_list(f.get("entra_allowed_groups", "")),
        "auto_provision": checked("entra_auto_provision"),
        "default_role": _existing_role(f.get("entra_default_role", ""), "auth.entra.default_role")
        if f.get("entra_default_role") else "",
        "role_mappings": _role_mappings(),
        "sync_role_on_login": checked("entra_sync_role_on_login"),
        "single_logout": checked("entra_single_logout"),
        "auto_login": checked("entra_auto_login"),
        "desktop_sign_in": checked("entra_desktop_sign_in"),
        "authorize_url": f.get("entra_authorize_url", "").strip(),
        "token_url": f.get("entra_token_url", "").strip(),
        "issuer": f.get("entra_issuer", "").strip(),
        "logout_url": f.get("entra_logout_url", "").strip(),
        "timeout_seconds": form_int("entra_timeout_seconds", "auth.entra.timeout_seconds", _("Timeout")),
        # La caducidad no se escribe: la dan Registrar, Renovar y Reparar (que la lee de Entra ID). Con otro secreto
        # pegado a mano, desconocida hasta entonces
        **({"secret_expires": ""} if f.get("entra_client_secret", "").strip() else {}),
        "secret_months": form_int("entra_secret_months", "auth.entra.secret_months", _("New secrets last (months)")),
        "secret_warn_days": form_int("entra_secret_warn_days", "auth.entra.secret_warn_days",
                                     _("Warn before the secret expires (days)")),
    }


GUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


def group_lookup(*ids) -> dict:
    """Para los campos de grupos de Entra ID: los nombres de los Object IDs dados (``{id en minúsculas: nombre}``;
    los que no se sepan, no; para la página sin JS) y lo que necesita la tabla de grupos de la tarjeta
    (admin/group-picker.js): ``group_picker`` = las URL de la búsqueda por nombre y de los App Roles ("" si la
    aplicación no puede leer el directorio), los App Roles que crea el registro (se ofrecen aunque no se puedan leer)
    y lo que se sabe de los grupos dados (``{id: {name, kind}}``)."""
    from ..groups import _directories, directory_details  # noqa: PLC0415 (vista hermana; evita un import circular)
    readable = any(d.configured() for _m, d in _directories("entra"))
    search = url_for("groups.directory_search", method="entra") if readable else ""
    wanted = sorted({str(i).lower() for i in ids if i and GUID_RE.match(str(i))})
    known = directory_details(wanted, only="entra") if wanted and readable else {}
    return {"group_names": {k: v["name"] for k, v in known.items()},
            "group_picker": {"search": search,
                             "roles": url_for("groups.directory_roles", method="entra") if readable else "",
                             "suggest": list(entra_common.APP_ROLE_MAPPINGS), "directory": readable,
                             "known": {k: {"name": v["name"], "kind": v.get("kind", "group")}
                                       for k, v in known.items()}}}


@auth_forms.page_context("entra")
def _card(cfg: dict) -> dict:
    ecfg = cfg["auth"]["entra"]
    check = session.get("entra_check")
    return {"providers": list(SSO_PROVIDERS), "secret_set": bool(settings()["auth"]["entra"].get("client_secret")),
            # Si la última prueba espera a algo recién creado (un secreto, un permiso)
            "entra_check_pending": bool(check) and any(r.get("pending") for r in check["results"]),
            "secret_days": entra_method.secret_days(ecfg) if ecfg.get("secret_expires") else None,
            "entra_check": check, "entra_check_ok": entra_check.summary(check["results"]) if check else None,
            "entra_repairable": entra_check.repairs(check["results"]) if check else None,
            "entra_portal": entra_register.portal_url(ecfg["client_id"])
            if ecfg.get("client_id") and not any(ecfg.get(k) for k in ("authorize_url", "token_url", "issuer")) else "",
            "redirect_default": redirect_uri(), "entra_register_https_ok": _register_target()[1],
            **group_lookup(*ecfg.get("role_mappings", {}).keys(), *ecfg.get("allowed_groups", []))}


# --------------------------------------------------------------------------- Entra ID: prueba

def _run_check() -> dict:
    ecfg = settings()["auth"]["entra"]
    result = {"at": now_iso(),
              "results": entra_check.check(ecfg, redirect_uri(ecfg), secret_is_new=secret_is_new(),
                                           last_signin=accounts.last_signin_scopes(get_db(), "entra"))}
    session["entra_check"] = result
    return result


@bp.route("/entra/test", methods=["POST"])
@admin_required
def entra_test():
    result = _run_check()
    ok = entra_check.summary(result["results"])
    audit_event("entra_tested", settings()["auth"]["entra"].get("client_id") or None, "ok" if ok else "problems")
    return action_done("auth", "", _("Connection with Entra ID checked: everything is correct.") if ok else
                       _("Connection with Entra ID checked: there are problems, see the details."), ok,
                       checks=result["results"])


# Lo que «Desvincular la aplicación» borra: StorageWeb deja de usarla (y el inicio de sesión con Entra ID se desactiva:
# sin aplicación no puede funcionar). Los grupos, roles y demás ajustes se quedan
UNLINK_FIELDS = ("tenant_id", "client_id", "client_secret", "secret_expires")


@bp.route("/entra/unlink", methods=["POST"])
@admin_required
def entra_unlink():
    """Deja de usar la aplicación de Entra ID configurada: borra su tenant, su identificador y su secreto y desactiva el
    inicio de sesión con Entra ID. La aplicación sigue en Entra ID (se borra allí, si ya no se quiere)."""
    back = url_for("settings.section", name="auth") + "#p-entra"
    client = settings()["auth"]["entra"].get("client_id") or None
    for path in ("auth.entra.enabled", *(f"auth.entra.{k}" for k in UNLINK_FIELDS)):
        if runtime().lock_of(path):
            return action_done("auth", "p-entra", runtime().lock_message(path), False)
    _draft, error = save_partial(lambda: {"auth": {"entra": {"enabled": False, **{k: "" for k in UNLINK_FIELDS}}}},
                                 strict=True)
    if error:
        return action_done("auth", "p-entra", str(error), False)
    # Un secreto en blanco es «conservar»: se quita como su «Eliminar» (vuelve al de serie, vacío)
    runtime().reset_path(get_db(), "auth.entra.client_secret", g.user["username"])
    invalidate_settings()
    session.pop("entra_check", None)
    audit_event("entra_app_unlinked", client)
    flash(_("The application was unlinked: StorageWeb no longer uses it and sign-in with Entra ID is off. It is "
            "still in Entra ID: delete it there if you no longer need it."), "info")
    return redirect(back)


@bp.route("/entra/test/hide", methods=["POST"])
@admin_required
def entra_test_hide():
    """La X del detalle de la prueba: lo oculta (sigue en la sesión, y con él el estado de la cabecera)."""
    check = session.get("entra_check")
    if check:
        session["entra_check"] = {**check, "hidden": True}
    return action_done("auth", "p-entra")


# --------------------------------------------------------------------------- Entra ID: registro automático

# Los inicios de sesión con código de dispositivo, con los del correo de las notificaciones: device_flow.py (y su modal)
FLOW_TITLES = {"register": _l("Register StorageWeb in Entra ID"), "rotate": _l("Renew the client secret"),
               "repair": _l("Repair the application in Entra ID"), "grant_groups": _l("Allow reading group names")}
FLOW_WHO = _l("Sign in with an account that can register applications and grant admin consent (Application "
              "Administrator or Global Administrator), and accept.")


def _register_flow() -> tuple[str | None, dict | None]:
    return device_flow.current("entra")


def _register_target() -> tuple[str, bool]:
    """Redirect URI que se registrará y si Entra ID la aceptará (HTTPS o localhost)."""
    uri = redirect_uri()
    parts = urlsplit(uri)
    return uri, parts.scheme == "https" or parts.hostname in LOOPBACK


def frontchannel_logout_url() -> str:
    """URL de cierre de sesión de canal frontal que se registra en Entra ID (Autenticación → Web)."""
    return external_url("auth.sso_frontchannel_logout", method="entra")


@bp.route("/entra/register", methods=["GET", "POST"])
@admin_required
def entra_register_page():
    redirect_uri, https_ok = _register_target()
    if request.method == "POST":
        if not https_ok:
            return device_flow.refused(_("Entra ID only accepts HTTPS return addresses: set the public name in "
                                         "Network and HTTPS."), url_for("settings.entra_register_page"))
        options = {"name": request.form.get("app_name", "").strip() or settings()["app_name"],
                   "redirect_uri": redirect_uri, "logout_url": frontchannel_logout_url(),
                   "app_roles": checked("app_roles"), "group_claims": checked("group_claims"),
                   "require_assignment": checked("require_assignment"), "group_read": checked("group_read")}
        options["secret_months"], options["keep_months"] = device_flow.secret_months("auth.entra.secret_months")
        return _start_flow("register", options)
    return render_template("admin/settings/entra_register.html", redirect_uri=redirect_uri,
                           https_ok=https_ok, app_name=settings()["app_name"], secret_months=_secret_months(),
                           is_locked=lambda path: bool(runtime().lock_of(path)))


FLOW_WRITES = {"register": ("auth.entra.tenant_id", "auth.entra.client_id", "auth.entra.client_secret",
                            "auth.entra.secret_expires"),
               "rotate": ("auth.entra.client_secret", "auth.entra.secret_expires"),
               "repair": ("auth.entra.client_secret", "auth.entra.secret_expires")}  # solo si crea secreto


def _flow_back(kind: str):
    """Adónde vuelve un inicio de sesión del inicio de sesión de Entra ID: a su tarjeta (Inicio de sesión → Entra ID),
    también registrar, que empieza en su modal (o, sin JavaScript, en la página del asistente)."""
    return url_for("settings.section", name="auth") + "#p-entra"


def _start_flow(kind: str, options: dict):
    """Pide un código de dispositivo (``register``, ``rotate``, ``grant_groups`` o ``repair``): el modal sale en la
    página a la que se vuelve."""
    back = _flow_back(kind)
    # No se empieza si el resultado no se va a poder guardar (campos fijados en config.json o el entorno)
    writes = () if kind == "repair" and not options.get("new_secret") else FLOW_WRITES.get(kind, ())
    for path in writes:
        if runtime().lock_of(path):
            return device_flow.refused(runtime().lock_message(path), back)
    try:
        device_flow.start("entra", kind, options, title=FLOW_TITLES[kind], who=FLOW_WHO,
                          poll="settings.entra_register_poll", cancel="settings.entra_register_cancel")
    except entra_register.RegisterError as exc:
        audit_event("entra_app_register_failed", options.get("client_id"), f"{kind}:start:{exc}"[:200])
        return device_flow.refused(_("Could not start the sign-in with Microsoft: %(error)s", error=exc), back)
    audit_event("entra_flow_started", options.get("client_id"), kind)
    return device_flow.opened(back)


def _save_secret(result: dict):
    return device_flow.save_secret("entra", "auth.entra.client_secret", "auth.entra.secret_expires", result)


def _existing_client_id() -> str:
    client_id = settings()["auth"]["entra"].get("client_id", "")
    if not client_id:
        abort(400, description=_("There is no Client ID configured."))
    return client_id


@bp.route("/entra/rotate", methods=["POST"])
@admin_required
def entra_rotate():
    return _start_flow("rotate", {"client_id": _existing_client_id()})


@bp.route("/entra/repair", methods=["POST"])
@admin_required
def entra_repair():
    """«Reparar automáticamente»: tras iniciar sesión con Microsoft, arregla lo que la comprobación encontró mal
    (Redirect URI, permisos y consentimiento, lectura de grupos y, si hace falta, un secreto nuevo)."""
    check = session.get("entra_check")
    needs = entra_check.repairs(check["results"]) if check else None
    ecfg = settings()["auth"]["entra"]
    return _start_flow("repair", {"client_id": _existing_client_id(), "redirect_uri": redirect_uri(ecfg),
                                  "logout_url": frontchannel_logout_url(),
                                  "new_secret": bool(needs and needs["new_secret"]),
                                  "back": "auth"})


@bp.route("/entra/grant-groups", methods=["POST"])
@admin_required
def entra_grant_groups():
    return _start_flow("grant_groups", {"client_id": _existing_client_id()})


@bp.route("/entra/register/cancel", methods=["POST"])
@admin_required
def entra_register_cancel():
    key, flow = _register_flow()
    device_flow.drop(key)
    if flow:
        audit_event("entra_flow_cancelled", (flow.get("options") or {}).get("client_id"), flow.get("kind"))
    return device_flow.cancelled(_flow_back(flow["kind"] if flow else "register"))


@bp.route("/entra/register/poll", methods=["POST"])
@admin_required
def entra_register_poll():
    """Comprueba si el administrador ya inició sesión; si es así, registra la aplicación.

    Con ``Accept: application/json`` (el JavaScript de la página) devuelve el estado; sin él (el
    botón «Ya he iniciado sesión») redirige.
    """
    as_json = wants_json()
    key, flow = _register_flow()
    if not flow:
        return device_flow.answer(as_json, "expired", device_flow.missing_message(), _flow_back("register"))
    back = _flow_back(flow["kind"])

    def answer(status: str, message: str = "", target: str | None = None, interval: int | None = None,
               steps: list[dict] | None = None):
        checks = _run_check()["results"] if steps else None      # la comprobación de después, también en el modal
        # Renovar, reparar o dar permisos: al cerrar, solo la cabecera de la tarjeta y la prueba (registrar viene del
        # asistente, otra página)
        swap = None if flow["kind"] == "register" else "#entra-state, #entra-check-dialog"
        return device_flow.answer(as_json, status, message, target or back, interval, steps, checks, swap,
                                  url_for("settings.entra_test"))

    got = device_flow.poll(key, flow)
    if got["state"] == "pending":
        return answer("pending", got.get("message") or ("" if as_json else _("Microsoft has not confirmed the sign-in "
                                                                              "yet.")), interval=flow["interval"])
    if got["state"] == "error":
        audit_event("entra_app_register_failed", None, got["error"])
        return answer("error", _("Microsoft refused the sign-in: %(error)s", error=got["message"]))

    options, kind = flow["options"], flow["kind"]
    token = got["body"]["access_token"]
    if kind == "rotate":
        try:
            result = entra_register.rotate_secret(token, options["client_id"], secret_months=_secret_months())
        except entra_register.RegisterError as exc:
            audit_event("entra_app_register_failed", options["client_id"], f"rotate:{exc}"[:200])
            return answer("error", _("The secret could not be renewed: %(error)s", error=exc))
        save_error = _save_secret(result)
        if save_error:
            return answer("error", str(save_error))
        audit_event("entra_secret_rotated", options["client_id"], result["secret_expires"])
        return answer("complete", _("New client secret created and saved. The previous one keeps working until it "
                                    "expires."), url_for("settings.section", name="auth"),
                      steps=[{"key": "secret", "ok": True, "message": _("New client secret created")},
                             device_flow.saved_step()])
    if kind == "repair":
        try:
            result = entra_register.repair_app(token, options["client_id"], redirect_uri=options["redirect_uri"],
                                               new_secret=options["new_secret"],
                                               logout_url=options.get("logout_url", ""),
                                               current_secret=settings()["auth"]["entra"].get("client_secret", ""),
                                               secret_months=_secret_months())
        except entra_register.RegisterError as exc:
            audit_event("entra_app_register_failed", options["client_id"], f"repair:{exc}"[:200])
            return answer("error", _("The application could not be repaired: %(error)s", error=exc))
        steps = list(result.get("steps") or [])
        if result.get("client_secret"):
            save_error = _save_secret(result)
            if save_error:
                return answer("error", str(save_error))
            steps.append(device_flow.saved_step())
        elif result.get("secret_expires"):
            steps += device_flow.save_expiry("auth.entra.secret_expires", result["secret_expires"])
        if result.get("signin_consent"):
            accounts.record_signin_scopes(get_db(), "entra", result["signin_consent"], source="consent")
        _add_role_mappings(result)
        mark_new_secret()          # lo concedido tarda unos minutos en llegar a los tokens: «activándose»
        audit_event("entra_app_repaired", options["client_id"], "; ".join(result["fixed"])[:200] or "-")
        message = (_("Repaired: %(list)s.", list="; ".join(result["fixed"])) if result["fixed"]
                   else _("Nothing to repair: the application was already correct."))
        if result["warnings"]:
            message += " " + _("Could not repair: %(list)s.", list="; ".join(result["warnings"]))
        # La comprobación de después (answer), ya con lo arreglado: un secreto nuevo sale como «activándose»
        return answer("complete", message, url_for("settings.section", name="auth"), steps=steps)
    if kind == "grant_groups":
        try:
            entra_register.grant_group_read(token, options["client_id"])
        except entra_register.RegisterError as exc:
            audit_event("entra_app_register_failed", options["client_id"], f"groups:{exc}"[:200])
            return answer("error", _("Reading groups could not be granted: %(error)s", error=exc))
        mark_new_secret()          # el permiso tarda unos minutos en llegar a los tokens: «activándose»
        audit_event("entra_groups_granted", options["client_id"])
        return answer("complete", _("The application can now read group names (it may take a minute)."),
                      url_for("settings.section", name="auth"),
                      steps=[{"key": "groups", "ok": True, "message": _("Application permission %(perm)s granted",
                                                                        perm="Group.Read.All")}])

    try:
        months, keep_months = options.pop("secret_months", None), options.pop("keep_months", False)
        result = entra_register.register_app(token, **options, secret_months=months or _secret_months())
    except entra_register.RegisterError as exc:
        audit_event("entra_app_register_failed", None, str(exc)[:200])
        return answer("error", _("The application could not be registered: %(error)s", error=exc))
    except Exception as exc:  # noqa: BLE001 — nunca un 500 a mitad del registro: que se vea qué pasó
        current_app.logger.exception("Entra ID registration failed")
        audit_event("entra_app_register_failed", None, repr(exc)[:200])
        return answer("error", _("The application could not be registered: %(error)s", error=exc))

    def _entra_fields():
        mappings = dict(settings()["auth"]["entra"]["role_mappings"])
        have = {k.lower() for k in mappings}
        for app_role, role in result.get("role_mappings", {}).items():   # los App Roles de StorageWeb
            if app_role.lower() not in have:                              # uno que ya estaba, aunque con otras mayúsculas
                mappings[app_role] = role
        # La dirección de vuelta no se guarda: se calcula siempre de la dirección pública
        return {"auth": {"entra": {"tenant_id": result["tenant_id"], "client_id": result["client_id"],
                                   "client_secret": result["client_secret"], "secret_expires": result["secret_expires"],
                                   "role_mappings": mappings,
                                   **({"secret_months": months} if keep_months and months else {})}}}
    _draft, save_error = save_partial(_entra_fields, strict=True)
    if save_error:
        return answer("error", _("The application was created in Entra ID (%(client)s) but the settings could not "
                                 "be saved: %(error)s", client=result["client_id"], error=save_error))
    mark_new_secret()
    if result.get("signin_consent"):
        accounts.record_signin_scopes(get_db(), "entra", result["signin_consent"], source="consent")
    audit_event("entra_app_registered", result["client_id"], result["tenant_id"])
    # Lo creado se ve en el estado de la tarjeta (prueba, secreto, «Abrir en Entra ID»); en el modal, lo hecho, los
    # avisos y lo siguiente
    message = _("Application registered in Entra ID and saved. When the check is right, tick Enabled and save so "
                "people can sign in with Microsoft.")
    if result["warnings"]:
        message += " " + " ".join(result["warnings"])
    return answer("complete", message,
                  url_for("settings.section", name="auth"),
                  steps=[*(result.get("steps") or []), device_flow.saved_step()])


search.action("key", _l("Renew the Entra ID secret"), "settings.section", {"name": "auth"},
              "f-auth-entra-secret_expires", "secreto entra renovar rotar microsoft secret rotate", order=60)
search.action("globe", _l("Register the application in Entra ID"), "settings.entra_register_page",
              words="entra registrar app microsoft", order=70)
