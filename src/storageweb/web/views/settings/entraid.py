"""Entra ID: probar la conexión, asistente y registro de la aplicación con código de dispositivo.

Cada Entra ID es un proveedor de la lista OAuth2 / OIDC con la plantilla «Microsoft Entra ID» (un elemento de
``auth.oidc.providers``, su pestaña ``auth/oidc_entraid.html``): cada ruta trabaja con un :class:`Target`, que sale del
campo ``provider`` (el id del proveedor) y sabe leer, guardar y nombrar lo suyo."""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from flask import abort, current_app, g, redirect, render_template, request, session, url_for

from .... import providers
from ....core.accounts import login_state
from ....core.network import LOOPBACK
from ....core.permissions import role_label
from ....i18n import _, _l
from ....providers.entraid import check as entraid_check
from ....providers.entraid import common as entraid_common
from ....providers.entraid import register as entraid_register
from ....providers.oidc import method as oidc_method
from ....providers.oidc import presets
from ...context import external_url, get_db, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from ... import search
from . import bp
from ....providers.entraid import method as entraid_method
from ....providers.entraid import msal
from ....providers.entraid.sso import SSO_LIBRARIES
from ....settings import ConfigError, credentials
from ..auth import redirect_uri as sso_redirect_uri
from . import auth_forms, device_flow
from .common import action_done, checked, form_int, save_partial
from ....clock import now_iso
from ....core.audit.details import detail_of


# --------------------------------------------------------------------------- qué Entra ID

@dataclass(frozen=True)
class Target:
    """Un Entra ID de la lista de proveedores: ``provider_uid``, su id en ``auth.oidc.providers``; ``key``, su clave
    (``oidc-<uid>``)."""
    key: str
    provider_uid: str

    @property
    def anchor(self) -> str:
        return f"p-{self.key}"

    @property
    def suffix(self) -> str:
        """Lo que se añade a los id de la página para distinguir sus partes de las de otro Entra ID."""
        return f"-{self.key}"

    def section(self, cfg: dict | None = None) -> dict:
        """Su elemento listo para usarlo (con el secreto de su credencial guardada, si elige una; para probar,
        registrar, reparar…). Lo que se guarda lo cambia :meth:`save`, sobre la lista tal cual."""
        cfg = cfg if cfg is not None else settings()
        found = oidc_method.find(cfg, self.key)
        if found is None:
            abort(404)
        return credentials.with_secret(cfg, found, "client_credential", "client_secret")

    def path(self, name: str) -> str:
        return f"auth.oidc.providers.{self.provider_uid}.{name}"

    def form(self, name: str) -> str:
        """El nombre de su campo en el formulario de la página (``oidc-<uid>_tenant_id``)."""
        return f"{self.key}_{name}"

    def lock(self, name: str) -> str | None:
        """Por qué no se puede cambiar el campo ``name`` (fijado en config.json o el entorno, él o la lista entera), o
        ``None``."""
        field = self.path(name)
        return runtime().lock_message(field) if runtime().lock_of(field) else None

    def partial(self, fields: dict) -> dict:
        """Lo que se guarda para cambiar ``fields`` (con ``save_partial``): la lista entera con el suyo cambiado (los
        secretos de los demás, como estaban)."""
        items = [dict(i) for i in settings()["auth"]["oidc"]["providers"]]
        for item in items:
            if item["uid"] == self.provider_uid:
                item.update(fields)
        return {"auth": {"oidc": {"providers": items}}}

    def save(self, fields: dict):
        """Guarda ``fields`` (como un cambio hecho por código: ``strict``). Un secreto nuevo de una aplicación que usa
        una credencial guardada va a la credencial (core/credentials.put_secret). El error, o ``None``."""
        from ....core import credentials as saved_credentials  # noqa: PLC0415
        cfg = settings()
        stored = oidc_method.find(cfg, self.key) or {}
        fields, extra = saved_credentials.put_secret(
            cfg, stored.get("client_credential", ""), fields, secret_key="client_secret", expires_key="secret_expires_at",
            client_key="client_id", link_key="client_credential", by=g.user["username"] if getattr(g, "user", None) else "system")
        _draft, error = save_partial(lambda: {**self.partial(fields), **extra}, strict=True)
        return error

    def session_key(self, name: str) -> str:
        return f"{name}:{self.key}"

    def back(self) -> str:
        return url_for("settings.page", page_key="auth") + f"#{self.anchor}"

    def swap(self) -> str:
        """Las partes de su pestaña que se renuevan sin recargar al probar, reparar o renovar."""
        return f"#entraid-state{self.suffix}, #entraid-check-dialog{self.suffix}"


def target_of(provider_uid: str | None) -> Target | None:
    """El Entra ID de ``provider_uid`` (el id de un proveedor de la lista con la plantilla de Entra ID), o ``None``."""
    provider_uid = (provider_uid or "").strip()
    found = oidc_method.find(settings(), oidc_method.PREFIX + provider_uid) if provider_uid else None
    if found is None or found.get("preset") != "entraid":
        return None
    return Target(oidc_method.PREFIX + provider_uid, provider_uid)


def _target() -> Target:
    """El Entra ID del campo ``provider`` de la petición; 404 si no es uno."""
    found = target_of(request.values.get("provider_uid"))
    if found is None:
        abort(404)
    return found


def targets(cfg: dict) -> list[Target]:
    """Los Entra ID dados de alta como proveedores OAuth2 / OIDC."""
    return [Target(oidc_method.PREFIX + i["uid"], i["uid"]) for i in cfg["auth"]["oidc"]["providers"]
            if i.get("preset") == "entraid"]


def redirect_uri(t: Target) -> str:
    """La dirección de vuelta: se calcula siempre (``auth.redirect_uri``), nunca se guarda."""
    return sso_redirect_uri(t.key)


def entraid_connection(t: Target) -> dict:
    f = request.form
    data = {"tenant_id": f.get(t.form("tenant_id"), "").strip(), "client_id": f.get(t.form("client_id"), "").strip()}
    # El secreto: una credencial guardada de aplicación (Seguridad → Credenciales) o lo escrito aquí
    if f.get(t.form("client_mode")) == "saved":
        data["client_credential"] = f.get(t.form("client_credential"), "").strip().lower()
    elif f.get(t.form("client_mode")) == "here":
        data["client_credential"] = ""
    if f.get(t.form("client_secret"), "").strip():  # vacío = conservar el actual
        data["client_secret"] = f[t.form("client_secret")].strip()
        mark_new_secret(t)
    return data


def mark_new_secret(t: Target) -> None:
    device_flow.mark_new_secret(t.key)


def secret_is_new(t: Target) -> bool:
    return device_flow.secret_is_new(t.key)


# --------------------------------------------------------------------------- tarjeta de la página «Inicio de sesión»

_existing_role = auth_forms.existing_role     # (común a los métodos con grupos y roles: auth_forms)


def _add_role_mappings(result: dict, t: Target) -> None:
    """Tras reparar la aplicación: las asociaciones de sus App Roles de StorageWeb (``storageweb.admin`` → Administrador…)
    que falten en su ``role_mappings``; las que ya hay, aunque apunten a otro rol, no se tocan. Lo hecho va a
    ``result["fixed"]`` y, si no se puede guardar (fijado en config.json), a ``result["warnings"]``."""
    current = t.section()["role_mappings"]
    have = {k.lower() for k in current}       # «storageweb.user» ya es StorageWeb.User
    missing = {k: v for k, v in (result.get("role_mappings") or {}).items() if k.lower() not in have}
    if not missing:
        return
    error = t.save({"role_mappings": {**current, **missing}})
    if error is not None:
        result["warnings"].append(_("Role mapping: %(error)s", error=error))
        return
    result["fixed"].append(_("Role mapping added: %(list)s", list=", ".join(
        f"{app_role} → {role_label(settings(), role)}" for app_role, role in missing.items())))


def _access(t: Target) -> dict:
    """Quién entra y con qué rol (lo común: ``auth_forms.access_fields``). Los roles por grupo pueden llegar también
    como texto, «grupo = rol» por línea, en ``<clave>_role_mappings``."""
    found = auth_forms.access_fields(t.key, f"auth.oidc.providers.{t.provider_uid}")
    f = request.form
    if t.form("role_mappings") in f:
        mappings = {}
        for n, line in enumerate(f.get(t.form("role_mappings"), "").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, role = line.rpartition("=")
            if not sep or not key.strip():
                raise ConfigError(_("Role mapping, line %(line)s: use the format «group = role»", line=n),
                                  t.path("role_mappings"))
            mappings[key.strip()] = _existing_role(role.strip(), t.path("role_mappings"))
        found["role_mappings"] = mappings
    return found


def _secret_months(t: Target) -> int:
    """Cuántos meses vale un secreto que crea StorageWeb (su ``secret_months``)."""
    return t.section()["secret_months"]


def form_fields(t: Target) -> dict:
    """Los campos de su pestaña (``<clave>_<campo>``), como los guarda: el secreto solo si se escribió uno."""
    f = request.form
    return {
        **entraid_connection(t),
        "enabled": checked(t.form("enabled")),
        "sso_library": f.get(t.form("sso_library"), "oauth2"),
        "scopes": f.get(t.form("scopes"), "").split(),
        "button_label": f.get(t.form("button_label"), "").strip(),
        "username_claim": f.get(t.form("username_claim"), "").strip() or "preferred_username",
        "strip_domain": checked(t.form("strip_domain")),
        **_access(t),                                       # grupos permitidos, rol de las nuevas y por grupo
        "auto_provision": checked(t.form("auto_provision")),
        "sync_role_on_login": checked(t.form("sync_role_on_login")),
        "single_logout": checked(t.form("single_logout")),
        "auto_login": checked(t.form("auto_login")),
        "desktop_login": checked(t.form("desktop_login")),
        "diagnostics": checked(t.form("diagnostics")),
        "authorize_url": f.get(t.form("authorize_url"), "").strip(),
        "token_url": f.get(t.form("token_url"), "").strip(),
        "issuer": f.get(t.form("issuer"), "").strip(),
        "logout_url": f.get(t.form("logout_url"), "").strip(),
        "timeout_seconds": form_int(t.form("timeout_seconds"), t.path("timeout_seconds"), _("Timeout")),
        # La caducidad no se escribe: la dan Registrar, Renovar y Reparar (que la lee de Entra ID). Con otro secreto
        # pegado a mano, desconocida hasta entonces
        **({"secret_expires_at": ""} if f.get(t.form("client_secret"), "").strip() else {}),
        "secret_months": form_int(t.form("secret_months"), t.path("secret_months"), _("New secrets last (months)")),
        "secret_warn_days": form_int(t.form("secret_warn_days"), t.path("secret_warn_days"),
                                     _("Warn before the secret expires (days)")),
    }


@auth_forms.item_parser("oidc_entraid")
def item_form(item: dict) -> dict:
    """Un Entra ID de la lista de proveedores con lo de su pestaña (lo llama ``oidc.parse``): su nombre y sus campos;
    el secreto, el guardado si no se escribe otro."""
    t = Target(oidc_method.PREFIX + item["uid"], item["uid"])
    label = request.form.get(t.form("label"), "").strip()
    fields = form_fields(t)
    # Lo que su pestaña no tiene se queda como está: los endpoints propios (los de otro proveedor OIDC: ahora cada uno
    # tiene su plantilla), el claim del nombre de usuario y los permisos de más (con Entra ID, siempre los de serie:
    # si hiciera falta otro, en config.json o el entorno, campo a campo)
    for name in NOT_IN_TAB:
        if t.form(name) not in request.form:
            fields.pop(name, None)
    return {**item, **fields, "label": label[:60] or item["label"]}


CUSTOM_ENDPOINTS = ("authorize_url", "token_url", "issuer", "logout_url")
NOT_IN_TAB = (*CUSTOM_ENDPOINTS, "username_claim", "scopes")




def group_lookup(t: Target) -> dict:
    """Lo que necesita la tabla de grupos de la tarjeta (admin/group-picker.js): ``group_picker`` = las URL de la
    búsqueda por nombre, de los nombres de los grupos ya puestos y de los App Roles ("" si la aplicación no puede leer
    el directorio) y los App Roles que crea el registro (se ofrecen aunque no se puedan leer). Abrir la página nunca
    pregunta a Microsoft: los nombres los pide el navegador después de pintarla (``groups.directory_details``); sin
    JavaScript se ven los Object IDs."""
    from ....core import groups as group_core  # noqa: PLC0415
    readable = any(d.configured() for _m, d in group_core.directories(settings(), t.key))
    route = (lambda name: url_for(name, method=t.key)) if readable else (lambda name: "")
    return {"group_picker": {"search_url": route("groups.directory_search"), "details_url": route("groups.directory_details"),
                             "roles_url": route("groups.directory_roles"),
                             "suggest": list(entraid_common.APP_ROLE_MAPPINGS), "directory": readable, "known_groups": {}}}


# Los campos de su pestaña con marca de «cambiado» (su valor de serie: el de entraid.method.DEFAULTS)
MARKED = ("sso_library", "scopes", "button_label", "username_claim", "strip_domain", "auto_provision",
          "sync_role_on_login", "single_logout", "auto_login", "desktop_login", "timeout_seconds", "secret_warn_days",
          "secret_months", "diagnostics")


def card(t: Target, cfg: dict) -> dict:
    """Lo que pinta su pestaña: la última prueba, el secreto, el portal, la dirección de vuelta y sus grupos."""
    section = t.section(cfg)
    check = session.get(t.session_key("entraid_check"))
    return {"sso_libraries": list(SSO_LIBRARIES), "msal_available": msal.available(),
            "secret_set": bool(section.get("client_secret")),
            # Si la última prueba espera a algo recién creado (un secreto, un permiso)
            "entraid_check_pending": bool(check) and any(r.get("pending") for r in check["results"]),
            "secret_days": entraid_method.secret_days(section) if section.get("secret_expires_at") else None,
            "entraid_check": check, "entraid_check_ok": entraid_check.summary(check["results"]) if check else None,
            "entraid_repairable": entraid_check.repairs(check["results"]) if check else None,
            "entraid_portal": entraid_register.portal_url(section["client_id"])
            if section.get("client_id") and not any(section.get(k) for k in ("authorize_url", "token_url", "issuer")) else "",
            "redirect_default": redirect_uri(t), "entraid_register_https_ok": _register_target(t)[1],
            "frontchannel": frontchannel_logout_url(t),
            "defaults": auth_forms.item_defaults(entraid_method.DEFAULTS, MARKED,
                                                 presets.get(section.get("preset") or "entraid")),
            # Lo que mandó Entra ID en el último inicio de sesión (Diagnóstico): para qué se usa cada cosa, como al entrar
            **auth_forms.seen_context(t.key, providers.get(t.key).claim_uses(section)),
            **group_lookup(t)}


@auth_forms.page_context("oidc_entraid")
def _card(cfg: dict) -> dict:
    """Lo de la pestaña de cada Entra ID de la lista de proveedores, en ``entraid_items`` (por su clave)."""
    return {"entraid_items": {t.key: {**card(t, cfg), "uid": t.provider_uid} for t in targets(cfg)}}


# --------------------------------------------------------------------------- Entra ID: prueba

def _run_check(t: Target) -> dict:
    section = t.section()
    result = {"at": now_iso(),
              "results": entraid_check.check(section, redirect_uri(t), secret_is_new=secret_is_new(t),
                                           last_login=login_state.last_login_scopes(get_db(), t.key))}
    session[t.session_key("entraid_check")] = result
    return result


@bp.route("/auth/entraid/test", methods=["POST"])
@admin_required
def entraid_test():
    t = _target()
    result = _run_check(t)
    ok = entraid_check.summary(result["results"])
    audit_event("entraid_tested", t.section().get("client_id") or None, detail_of(method=t.key, result="ok" if ok else "failed"))
    return action_done("auth", "", _("Connection with Entra ID checked: everything is correct.") if ok else
                       _("Connection with Entra ID checked: there are problems, see the details."), ok,
                       checks=result["results"])


@bp.route("/auth/entraid/test/hide", methods=["POST"])
@admin_required
def entraid_test_hide():
    """La X del detalle de la prueba: lo oculta (sigue en la sesión, y con él el estado de la cabecera)."""
    t = _target()
    check = session.get(t.session_key("entraid_check"))
    if check:
        session[t.session_key("entraid_check")] = {**check, "hidden": True}
    return action_done("auth", t.anchor)


# --------------------------------------------------------------------------- Entra ID: registro automático

# Los inicios de sesión con código de dispositivo, con los del correo de las notificaciones: device_flow.py (y su modal)
FLOW_TITLES = {"register": _l("Register StorageWeb in Entra ID"), "rotate": _l("Renew the client secret"),
               "repair": _l("Repair the application in Entra ID"), "grant_groups": _l("Allow reading group names")}
device_flow.LOOKS["entraid"] = device_flow.Look(FLOW_TITLES, "settings.entraid_register_poll",
                                                "settings.entraid_register_cancel")


def _register_flow() -> tuple[str | None, dict | None]:
    return device_flow.current("entraid")


def _register_target(t: Target) -> tuple[str, bool]:
    """Redirect URI que se registrará y si Entra ID la aceptará (HTTPS o localhost)."""
    uri = redirect_uri(t)
    parts = urlsplit(uri)
    return uri, parts.scheme == "https" or parts.hostname in LOOPBACK


def frontchannel_logout_url(t: Target) -> str:
    """URL de cierre de sesión de canal frontal que se registra en Entra ID (Autenticación → Web)."""
    return external_url("auth.sso_frontchannel_logout", method=t.key)


def _flow_months(t: Target) -> tuple[int, bool]:
    """:func:`device_flow.form_months` de este Entra ID."""
    return device_flow.form_months(int(t.section().get("secret_months") or 24), bool(t.lock("secret_months")))


@bp.route("/auth/entraid/register", methods=["GET", "POST"])
@admin_required
def entraid_register_page():
    """El asistente que registra la aplicación en Entra ID: el formulario y, al enviarlo, el código de dispositivo
    con el que entra quien la administra. Hace falta una dirección pública con HTTPS."""
    found = target_of(request.values.get("provider_uid"))
    if found is None:       # sin un Entra ID: se da de alta uno (y su pestaña tiene «Registrar en Entra ID»)
        return redirect(url_for("settings.page", page_key="auth") + "#p-oidc-new")
    t = found
    redirect_uri_, https_ok = _register_target(t)
    if request.method == "POST":
        if not https_ok:
            return device_flow.refused(_("Entra ID only accepts HTTPS return addresses: set the public address in "
                                         "Network and HTTPS."), url_for("settings.entraid_register_page",
                                                                        provider_uid=t.provider_uid))
        options = {"name": request.form.get("app_name", "").strip() or settings()["app_name"],
                   "redirect_uri": redirect_uri_, "frontchannel_logout_url": frontchannel_logout_url(t),
                   "app_roles": checked("app_roles"), "group_claims": checked("group_claims"),
                   "require_assignment": checked("require_assignment"), "group_read": checked("group_read")}
        options["secret_months"], options["keep_months"] = _flow_months(t)
        return _start_flow("register", options, t)
    return render_template("admin/settings/auth/entraid_register.html", redirect_uri=redirect_uri_,
                           https_ok=https_ok, registered_app_name=settings()["app_name"], secret_months=_secret_months(t),
                           provider_uid=t.provider_uid, method_key=t.key, label=t.section()["label"],
                           secret_months_locked=bool(t.lock("secret_months")),
                           is_locked=lambda field: bool(runtime().lock_of(field)))


FLOW_WRITES = {"register": ("tenant_id", "client_id", "client_secret", "secret_expires_at"),
               "rotate": ("client_secret", "secret_expires_at"),
               "repair": ("client_secret", "secret_expires_at")}  # solo si crea secreto


def _start_flow(kind: str, options: dict, t: Target):
    """Pide un código de dispositivo (``register``, ``rotate``, ``grant_groups`` o ``repair``): el modal sale en la
    página a la que se vuelve. El Entra ID al que va lo recuerda el flujo (``options["provider_uid"]``)."""
    back = t.back()
    # No se empieza si el resultado no se va a poder guardar (campos fijados en config.json o el entorno)
    writes = () if kind == "repair" and not options.get("new_secret") else FLOW_WRITES.get(kind, ())
    for name in writes:
        if message := t.lock(name):
            return device_flow.refused(message, back)
    return device_flow.begin("entraid", kind, {**options, "provider_uid": t.provider_uid}, back,
                             target=options.get("client_id"))


def _existing_client_id(t: Target) -> str:
    client_id = t.section().get("client_id", "")
    if not client_id:
        abort(400, description=_("There is no client ID configured."))
    return client_id


@bp.route("/auth/entraid/rotate", methods=["POST"])
@admin_required
def entraid_rotate():
    t = _target()
    return _start_flow("rotate", {"client_id": _existing_client_id(t)}, t)


@bp.route("/auth/entraid/repair", methods=["POST"])
@admin_required
def entraid_repair():
    """«Reparar automáticamente»: tras iniciar sesión con Microsoft, arregla lo que la comprobación encontró mal
    (Redirect URI, permisos y consentimiento, lectura de grupos y, si hace falta, un secreto nuevo)."""
    t = _target()
    check = session.get(t.session_key("entraid_check"))
    needs = entraid_check.repairs(check["results"]) if check else None
    return _start_flow("repair", {"client_id": _existing_client_id(t), "redirect_uri": redirect_uri(t),
                                  "frontchannel_logout_url": frontchannel_logout_url(t),
                                  "new_secret": bool(needs and needs["new_secret"])}, t)


@bp.route("/auth/entraid/grant-groups", methods=["POST"])
@admin_required
def entraid_grant_groups():
    t = _target()
    return _start_flow("grant_groups", {"client_id": _existing_client_id(t)}, t)


def _flow_target(flow: dict | None) -> Target | None:
    """El Entra ID de un inicio de sesión en marcha (el que lo empezó), o ``None`` si ya no existe."""
    return target_of(((flow or {}).get("options") or {}).get("provider_uid"))


def _auth_page() -> str:
    return url_for("settings.page", page_key="auth")


@bp.route("/auth/entraid/register/cancel", methods=["POST"])
@admin_required
def entraid_register_cancel():
    key, flow = _register_flow()
    device_flow.drop(key)
    if flow:
        audit_event("entraid_flow_cancelled", (flow.get("options") or {}).get("client_id"), detail_of(kind=flow.get("kind")))
    t = _flow_target(flow)
    return device_flow.cancelled(t.back() if t is not None else _auth_page())


@bp.route("/auth/entraid/register/poll", methods=["POST"])
@admin_required
def entraid_register_poll():
    """Comprueba si el administrador ya inició sesión; si es así, registra la aplicación.

    Con ``Accept: application/json`` (el JavaScript de la página) devuelve el estado; sin él (el
    botón «Ya he iniciado sesión») redirige.
    """
    as_json = wants_json()
    key, flow = _register_flow()
    if not flow:
        return device_flow.answer(as_json, "expired", device_flow.missing_message(), _auth_page())
    t = _flow_target(flow)
    if t is None:           # lo quitaron mientras tanto
        device_flow.drop(key)
        return device_flow.answer(as_json, "error", _("That provider no longer exists."), _auth_page())
    back = done = t.back()

    def answer(state: str, message: str = "", url: str | None = None, interval: int | None = None,
               steps: list[dict] | None = None):
        checks = _run_check(t)["results"] if steps else None      # la comprobación de después, también en el modal
        # Renovar, reparar o dar permisos: al cerrar, solo la cabecera de la tarjeta y la prueba (registrar viene del
        # asistente, otra página)
        swap = None if flow["kind"] == "register" else t.swap()
        return device_flow.answer(as_json, state, message, url or back, interval, steps, checks, swap,
                                  url_for("settings.entraid_test", provider_uid=t.provider_uid))

    got = device_flow.poll(key, flow)
    if (waiting := device_flow.unfinished(got, flow, as_json, answer)) is not None:
        return waiting

    options, kind = dict(flow["options"]), flow["kind"]
    options.pop("provider_uid", None)
    token = got["body"]["access_token"]
    if kind == "rotate":
        try:
            result = entraid_register.rotate_secret(token, options["client_id"], secret_months=_secret_months(t))
        except entraid_register.RegisterError as exc:
            audit_event("entraid_app_failed", options["client_id"], detail_of(kind="rotate", error=exc.message[:200]))
            return answer("error", _("The secret could not be renewed: %(error)s", error=exc.message))
        save_error = device_flow.save_secret(t.key, t.save, result)
        if save_error:
            return answer("error", str(save_error))
        audit_event("entraid_secret_rotated", options["client_id"], detail_of(method=t.key, expires_at=result["secret_expires_at"]))
        return answer("done", _("New client secret created and saved. The previous one keeps working until it "
                                    "expires."), done,
                      steps=[{"key": "secret", "ok": True, "message": _("New client secret created")},
                             device_flow.saved_step()])
    if kind == "repair":
        try:
            result = entraid_register.repair_app(token, options["client_id"], redirect_uri=options["redirect_uri"],
                                               new_secret=options["new_secret"],
                                               frontchannel_logout_url=options.get("frontchannel_logout_url", ""),
                                               current_secret=t.section().get("client_secret", ""),
                                               secret_months=_secret_months(t))
        except entraid_register.RegisterError as exc:
            audit_event("entraid_app_failed", options["client_id"], detail_of(kind="repair", error=exc.message[:200]))
            return answer("error", _("The application could not be repaired: %(error)s", error=exc.message))
        steps = list(result.get("steps") or [])
        if result.get("client_secret"):
            save_error = device_flow.save_secret(t.key, t.save, result)
            if save_error:
                return answer("error", str(save_error))
            steps.append(device_flow.saved_step())
        elif result.get("secret_expires_at"):
            steps += device_flow.save_expiry(t.save, result["secret_expires_at"])
        if result.get("login_consent"):
            login_state.record_login_scopes(get_db(), t.key, result["login_consent"], source="consent")
        _add_role_mappings(result, t)
        mark_new_secret(t)         # lo concedido tarda unos minutos en llegar a los tokens: «activándose»
        audit_event("entraid_app_repaired", options["client_id"], detail_of(method=t.key, fixed="; ".join(result["fixed"])[:200]))
        message = (_("Repaired: %(list)s.", list="; ".join(result["fixed"])) if result["fixed"]
                   else _("Nothing to repair: the application was already correct."))
        if result["warnings"]:
            message += " " + _("Could not repair: %(list)s.", list="; ".join(result["warnings"]))
        # La comprobación de después (answer), ya con lo arreglado: un secreto nuevo sale como «activándose»
        return answer("done", message, done, steps=steps)
    if kind == "grant_groups":
        try:
            entraid_register.grant_group_read(token, options["client_id"])
        except entraid_register.RegisterError as exc:
            audit_event("entraid_app_failed", options["client_id"], detail_of(kind="groups", error=exc.message[:200]))
            return answer("error", _("Reading groups could not be granted: %(error)s", error=exc.message))
        mark_new_secret(t)         # el permiso tarda unos minutos en llegar a los tokens: «activándose»
        audit_event("entraid_groups_granted", options["client_id"])
        return answer("done", _("The application can now read group names (it may take a minute)."), done,
                      steps=[{"key": "groups", "ok": True, "message": _("Application permission %(perm)s granted",
                                                                        perm="Group.Read.All")}])

    try:
        months, keep_months = options.pop("secret_months", None), options.pop("keep_months", False)
        result = entraid_register.register_app(token, **options, secret_months=months or _secret_months(t))
    except entraid_register.RegisterError as exc:
        audit_event("entraid_app_failed", None, detail_of(kind="register", error=exc.message[:200]))
        return answer("error", _("The application could not be registered: %(error)s", error=exc.message))
    except Exception as exc:
        current_app.logger.exception("Entra ID registration failed")
        audit_event("entraid_app_failed", None, detail_of(kind="register", error=repr(exc)[:200]))
        return answer("error", _("The application could not be registered: %(error)s", error=exc))

    mappings = dict(t.section()["role_mappings"])
    have = {k.lower() for k in mappings}
    for app_role, role in result.get("role_mappings", {}).items():   # los App Roles de StorageWeb
        if app_role.lower() not in have:                              # uno que ya estaba, aunque con otras mayúsculas
            mappings[app_role] = role
    # La dirección de vuelta no se guarda: se calcula siempre de la dirección pública
    save_error = t.save({"tenant_id": result["tenant_id"], "client_id": result["client_id"],
                         "client_secret": result["client_secret"], "secret_expires_at": result["secret_expires_at"],
                         "role_mappings": mappings, **({"secret_months": months} if keep_months and months else {})})
    if save_error:
        return answer("error", _("The application was created in Entra ID (%(client)s) but the settings could not "
                                 "be saved: %(error)s", client=result["client_id"], error=save_error))
    mark_new_secret(t)
    if result.get("login_consent"):
        login_state.record_login_scopes(get_db(), t.key, result["login_consent"], source="consent")
    audit_event("entraid_app_registered", result["client_id"], detail_of(method=t.key, tenant_id=result["tenant_id"]))
    # Lo creado se ve en el estado de la tarjeta (prueba, secreto, «Abrir en Entra ID»); en el modal, lo hecho, los
    # avisos y lo siguiente
    message = _("Application registered in Entra ID and saved. When the check is right, tick Enabled and save so "
                "people can sign in with Microsoft.")
    if result["warnings"]:
        message += " " + " ".join(result["warnings"])
    return answer("done", message, done, steps=[*(result.get("steps") or []), device_flow.saved_step()])


search.action("globe", _l("Add a Microsoft Entra ID"), "settings.page", {"page_key":"auth"}, "p-oidc-new",
              "entra registrar app microsoft azure tenant", order=70)
