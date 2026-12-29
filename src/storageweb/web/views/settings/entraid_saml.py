"""Seguridad → Inicio de sesión: un proveedor SAML con la plantilla de Entra ID. StorageWeb puede registrar él mismo su
aplicación SAML («Regístrala por mí»: :func:`saml_entraid_register`, con el mismo inicio de sesión por código de
dispositivo que el de OpenID Connect, ``device_flow``), renovar su certificado (:func:`saml_entraid_rotate`) y repararla,
leyendo al terminar los metadatos de la aplicación; *Probar conexión* (:func:`saml_entraid_test`) y lo de su pestaña
(:func:`card`). El resto de un proveedor SAML (darlo de alta, sus metadatos, quitarlo) es ``saml.py``."""
from __future__ import annotations

import time
from urllib.parse import urlsplit

from flask import abort, current_app, render_template, request, session, url_for

from ....clock import now_iso
from ....core.audit.details import detail_of
from ....core.network import LOOPBACK
from ....i18n import _, _l
from ....providers.entraid import check as entraid_check
from ....providers.entraid import register as entraid_register
from ....providers.oidc import presets
from ....providers.saml import metadata as saml_metadata_mod
from ....providers.saml import method as saml
from ...context import external_url, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from . import bp, device_flow
from .common import action_done, checked, save_partial
from .saml import PATH, _items, _locked


def card(cfg: dict, key: str, section: dict) -> dict:
    """Lo de Entra ID de la pestaña de un proveedor SAML (nada si no es de Entra ID): su aplicación en el portal, la
    tabla de grupos y App Roles y la última *Probar conexión*."""
    if section["preset"] != "entraid":
        return {"entraid_portal": "", "group_picker": None, **_check_context(key)}
    return {"entraid_portal": entraid_register.portal_url(section["entraid_client_id"]) if section["entraid_client_id"] else "",
            "group_picker": _group_picker(cfg), **_check_context(key)}


def _group_picker(cfg: dict) -> dict:
    """La tabla de grupos y App Roles de un SAML de Entra ID, como la del de OIDC (admin/group-picker.js, no ``plain``):
    sin poder leer la aplicación ni el directorio (no tiene secreto), con los App Roles de StorageWeb y lo que da cada
    uno; los grupos, por su Object ID."""
    name = cfg.get("app_name") or "StorageWeb"
    return {"search_url": "", "roles_url": "", "directory": False, "known_groups": {},
            "suggest": [{"value": value, "description": entraid_register.role_description(role, name)}
                        for value, _label, role in entraid_register.APP_ROLES]}


def _check_key(key: str) -> str:
    return f"saml_entraid_check:{key}"


def _check_context(key: str) -> dict:
    """La última *Probar conexión* de su aplicación de Entra ID (en la sesión, como la de OIDC): sus resultados, si fue
    bien (``check_ok``) y si *Reparar* arregla lo que falló (``repairable``)."""
    check = session.get(_check_key(key))
    if not check:
        return {"check": None, "check_ok": None, "repairable": None}
    return {"check": check, "check_ok": entraid_check.summary(check["results"]),
            "repairable": entraid_check.repairs(check["results"])}


def _run_check(provider_uid: str) -> dict:
    result = {"at": now_iso(), "results": entraid_check.check_saml(_entraid_item(provider_uid))}
    session[_check_key(saml.PREFIX + provider_uid)] = result
    return result


def _swap(provider_uid: str) -> str:
    """Las partes de su pestaña que se renuevan sin recargar: su estado y el detalle de la prueba."""
    key = saml.PREFIX + provider_uid
    return f"#saml-state-{key}, #saml-check-dialog-{key}"

FLOW_OWNER = "saml_entraid"
FLOW_TITLES = {"register": _l("Register the SAML application in Entra ID"),
               "rotate": _l("Renew the signing certificate in Entra ID"),
               "repair": _l("Repair the application in Entra ID")}
FLOW_WHO = _l("Sign in with an account that can register applications (Application Administrator or Global "
              "Administrator), and accept.")
device_flow.LOOKS[FLOW_OWNER] = device_flow.Look(FLOW_TITLES, "settings.saml_entraid_poll",
                                                 "settings.saml_entraid_cancel", FLOW_WHO)
METADATA_TRIES, METADATA_WAIT_SECONDS = 4, 3    # los metadatos de una aplicación (o un certificado) recién creada tardan


def _entraid_item(provider_uid: str) -> dict:
    """El proveedor SAML ``provider_uid`` con la plantilla de Entra ID; 404 si no lo es."""
    item = next((i for i in _items(settings()) if i["uid"] == provider_uid), None)
    if item is None or item.get("preset") != "entraid":
        abort(404)
    return item


def _addresses(provider_uid: str) -> tuple[str, str, bool]:
    """Su Entity ID, su dirección de vuelta y si Entra ID las aceptará (HTTPS, o localhost)."""
    entity_id = external_url("auth.sso_metadata", method=saml.PREFIX + provider_uid)
    acs_url = external_url("auth.sso_callback", method=saml.PREFIX + provider_uid)
    parts = urlsplit(acs_url)
    return entity_id, acs_url, parts.scheme == "https" or parts.hostname in LOOPBACK


def _back(provider_uid: str) -> str:
    return url_for("settings.page", page_key="auth") + f"#p-{saml.PREFIX}{provider_uid}"


def _start(kind: str, options: dict, provider_uid: str):
    back = _back(provider_uid)
    if _locked():
        return device_flow.refused(runtime().lock_message(PATH), back)
    return device_flow.begin(FLOW_OWNER, kind, {**options, "provider_uid": provider_uid}, back, section="saml",
                             target=options.get("client_id"))


@bp.route("/auth/entraid/saml/<provider_uid>/register", methods=["GET", "POST"])
@admin_required
def saml_entraid_register(provider_uid: str):
    """El asistente: cómo será la aplicación (su nombre, App Roles, grupos, asignación) y, al enviarlo, el inicio de
    sesión con Microsoft (el modal de ``device_flow``)."""
    item = _entraid_item(provider_uid)
    entity_id, acs_url, https_ok = _addresses(provider_uid)
    if request.method == "POST":
        if not https_ok:
            return device_flow.refused(_("Entra ID only accepts HTTPS return addresses: set the public address in "
                                         "Network and HTTPS."), url_for("settings.saml_entraid_register", provider_uid=provider_uid))
        return _start("register", {
            "name": request.form.get("app_name", "").strip()[:120] or item["label"], "entity_id": entity_id,
            "acs_url": acs_url, "app_roles": checked("app_roles"), "group_claims": checked("group_claims"),
            "require_assignment": checked("require_assignment"),
            "cert_months": entraid_register.cert_months(request.form.get("cert_months") or item["cert_months"])}, provider_uid)
    return render_template("admin/settings/auth/entraid_register.html", label=item["label"], entity_id=entity_id, acs_url=acs_url,
                           https_ok=https_ok, registered_app_name=f"{settings()['app_name']} · {item['label']}"[:120],
                           cert_months=item["cert_months"], cert_months_max=entraid_register.SAML_CERT_MONTHS,
                           method_key=saml.PREFIX + provider_uid)


@bp.post("/auth/entraid/saml/<provider_uid>/rotate")
@admin_required
def saml_entraid_rotate(provider_uid: str):
    """*Renovar el certificado en Entra ID*: uno nuevo, el activo, y los metadatos releídos enseguida."""
    item = _entraid_item(provider_uid)
    if not item.get("entraid_client_id"):
        return device_flow.refused(_("StorageWeb did not register its application in Entra ID."), _back(provider_uid))
    return _start("rotate", {"client_id": item["entraid_client_id"], "months": item["cert_months"]}, provider_uid)


@bp.post("/auth/entraid/saml/cancel")
@admin_required
def saml_entraid_cancel():
    key, flow = device_flow.current(FLOW_OWNER)
    device_flow.drop(key)
    if flow:
        audit_event("entraid_flow_cancelled", (flow.get("options") or {}).get("client_id"), detail_of(section="saml", kind=flow.get("kind")))
    provider_uid = ((flow or {}).get("options") or {}).get("provider_uid")
    return device_flow.cancelled(_back(provider_uid) if provider_uid else url_for("settings.page", page_key="auth"))


def _fetch_metadata(url: str) -> tuple[str, str]:
    """Los metadatos de la aplicación, con unos reintentos (los de una recién creada tardan unos segundos en estar).
    ``(xml, "")`` o ``("", el motivo)``."""
    error = ""
    for attempt in range(METADATA_TRIES):
        try:
            xml = saml_metadata_mod.fetch(url)
            if saml_metadata_mod.parse(xml).certificates:
                return xml, ""
            error = _("they have no signing certificate yet")
        except saml_metadata_mod.MetadataError as exc:
            error = exc.message
        if attempt < METADATA_TRIES - 1:
            time.sleep(METADATA_WAIT_SECONDS)
    return "", error


def _save_item(provider_uid: str, fields: dict):
    """Guarda ``fields`` en el proveedor ``provider_uid`` (la lista entera, como cambio hecho por código). El error o ``None``."""
    def partial() -> dict:
        items = _items(settings())
        for item in items:
            if item["uid"] == provider_uid:
                item.update(fields)
        return {"auth": {"saml": {"providers": items}}}
    _draft, error = save_partial(partial, strict=True)
    return error


@bp.post("/auth/entraid/saml/poll")
@admin_required
def saml_entraid_poll():
    """Si ya se inició sesión con Microsoft: registra la aplicación (o renueva su certificado), guarda lo que hace
    falta y lee sus metadatos. Como ``entraid_register_poll``: JSON para el modal, o una redirección sin JavaScript."""
    as_json = wants_json()
    auth_page = url_for("settings.page", page_key="auth")
    key, flow = device_flow.current(FLOW_OWNER)
    if not flow:
        return device_flow.answer(as_json, "expired", device_flow.missing_message(), auth_page)
    options = dict(flow["options"])
    provider_uid, kind = options.pop("provider_uid", ""), flow["kind"]
    item = next((i for i in _items(settings()) if i["uid"] == provider_uid), None)
    if item is None:
        device_flow.drop(key)
        return device_flow.answer(as_json, "error", _("That provider no longer exists."), auth_page)
    back = _back(provider_uid)
    swap = _swap(provider_uid) if kind in ("rotate", "repair") else None

    def answer(state: str, message: str = "", steps: list[dict] | None = None, interval: int | None = None):
        return device_flow.answer(as_json, state, message, back, interval, steps, None, swap)

    got = device_flow.poll(key, flow)
    if (waiting := device_flow.unfinished(got, flow, as_json, answer, f"saml-{kind}:")) is not None:
        return waiting
    token = got["body"]["access_token"]
    try:
        if kind == "rotate":
            result = entraid_register.rotate_saml_certificate(token, options["client_id"], months=options["months"])
            steps = [{"key": "cert", "ok": True, "message": _("Signing certificate created")}]
        elif kind == "repair":
            result = entraid_register.repair_saml_app(token, options["client_id"], entity_id=options["entity_id"],
                                                    acs_url=options["acs_url"], cert_months=item["cert_months"])
            steps = list(result.get("steps") or [])
        else:
            result = entraid_register.register_saml_app(token, **options)
            steps = list(result.get("steps") or [])
    except entraid_register.RegisterError as exc:
        audit_event("entraid_app_failed", options.get("client_id"),
                    detail_of(section="saml", kind=kind, error=exc.message[:200]))
        return answer("error", {"rotate": _("The certificate could not be renewed: %(error)s", error=exc.message),
                                "repair": _("The application could not be repaired: %(error)s", error=exc.message)}.get(
            kind, _("The application could not be registered: %(error)s", error=exc.message)))
    except Exception as exc:
        current_app.logger.exception("SAML registration in Entra ID failed")
        audit_event("entraid_app_failed", options.get("client_id"), detail_of(section="saml", kind=kind, error=repr(exc)[:200]))
        return answer("error", _("The application could not be registered: %(error)s", error=exc))

    fields = {"metadata_url": result["metadata_url"]}
    if result.get("cert_thumbprint"):           # el certificado en uso: la tarjeta lo distingue de los demás
        fields["entraid_cert_thumbprint"] = result["cert_thumbprint"]
    if kind == "register":
        mappings = dict(item.get("role_mappings") or {})
        have = {k.lower() for k in mappings}
        for app_role, role in result.get("role_mappings", {}).items():
            if app_role.lower() not in have:
                mappings[app_role] = role
        hints = presets.get("entraid").saml
        fields.update(entraid_tenant_id=result["tenant_id"], entraid_client_id=result["client_id"], role_mappings=mappings,
                      roles_attribute=item.get("roles_attribute") or hints.roles_attribute,
                      cert_months=options.get("cert_months") or item["cert_months"])
    xml, error = _fetch_metadata(result["metadata_url"])
    if xml:
        fields.update(metadata_xml=xml, metadata_at=now_iso())
        steps.append({"key": "metadata", "ok": True, "message": _("Its metadata read")})
    else:
        steps.append({"key": "metadata", "ok": False, "message": _(
            "Its metadata could not be read yet (%(error)s): use «Read the metadata again» in a minute.", error=error)})
    save_error = _save_item(provider_uid, fields)
    if save_error:
        return answer("error", _("Entra ID did it (%(client)s) but the settings could not be saved: %(error)s",
                                 client=result.get("client_id") or options.get("client_id"), error=save_error),
                      steps)
    steps.append(device_flow.saved_step())
    session.pop(_check_key(saml.PREFIX + provider_uid), None)        # la prueba de antes ya no vale
    if kind == "repair":
        audit_event("entraid_app_repaired", options["client_id"], detail_of(method=f"{saml.PREFIX}{provider_uid}", fixed="; ".join(result["fixed"])[:200]))
        message = (_("Repaired: %(list)s.", list="; ".join(result["fixed"])) if result["fixed"]
                   else _("Nothing to repair: the application was already correct."))
        if result["warnings"]:
            message += " " + _("Could not repair: %(list)s.", list="; ".join(result["warnings"]))
        return answer("done", message, steps)
    if kind == "rotate":
        audit_event("entraid_cert_rotated", options["client_id"],
                    detail_of(method=f"{saml.PREFIX}{provider_uid}", expires_at=result["cert_expires_at"]))
        return answer("done", _("New signing certificate created in Entra ID and active from now on."), steps)
    audit_event("entraid_app_registered", result["client_id"], detail_of(method=f"{saml.PREFIX}{provider_uid}", tenant_id=result["tenant_id"]))
    message = _("SAML application registered in Entra ID and saved. Turn it on in its tab and sign in with it to "
                "try it.")
    if result["warnings"]:
        message += " " + " ".join(result["warnings"])
    return answer("done", message, steps)


@bp.post("/auth/entraid/saml/<provider_uid>/test")
@admin_required
def saml_entraid_test(provider_uid: str):
    """*Probar conexión*: sin iniciar sesión (``entraid_check.check_saml``). Sin recargar la página (``data-quiet``)."""
    result = _run_check(provider_uid)
    ok = entraid_check.summary(result["results"])
    audit_event("entraid_tested", _entraid_item(provider_uid).get("entraid_client_id") or None,
                detail_of(method=f"{saml.PREFIX}{provider_uid}", result="ok" if ok else "failed"))
    return action_done("auth", f"p-{saml.PREFIX}{provider_uid}",
                       _("Connection with Entra ID checked: everything is correct.") if ok else
                       _("Connection with Entra ID checked: there are problems, see the details."), bool(ok))


@bp.post("/auth/entraid/saml/<provider_uid>/test/hide")
@admin_required
def saml_entraid_test_hide(provider_uid: str):
    """La X del resultado de la prueba: lo oculta."""
    _entraid_item(provider_uid)
    key = _check_key(saml.PREFIX + provider_uid)
    if session.get(key):
        session[key] = {**session[key], "hidden": True}
    return action_done("auth", f"p-{saml.PREFIX}{provider_uid}")


@bp.post("/auth/entraid/saml/<provider_uid>/repair")
@admin_required
def saml_entraid_repair(provider_uid: str):
    """*Reparar la aplicación*: tras iniciar sesión con Microsoft, pone lo que le falte (``repair_saml_app``) y relee
    sus metadatos."""
    item = _entraid_item(provider_uid)
    if not item.get("entraid_client_id"):
        return device_flow.refused(_("Write its tenant ID and its client ID."), _back(provider_uid))
    entity_id, acs_url, _https = _addresses(provider_uid)
    return _start("repair", {"client_id": item["entraid_client_id"], "entity_id": entity_id, "acs_url": acs_url}, provider_uid)

