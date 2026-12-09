"""Seguridad → Inicio de sesión: los proveedores OAuth2 / OIDC (``providers/oidc``). Dar de alta uno (la pestaña
«Añadir SSO», con una plantilla), quitarlo (solo sin cuentas ni grupos suyos), probar su descubrimiento (sin
guardar: con lo escrito) y leer los campos de la pestaña de cada uno al guardar la página (``auth_forms.family_parser``).

Los proveedores son una lista (``auth.oidc.providers``): se guarda entera, con el secreto de cada uno cifrado
(``secretbox``). Si está fijada en config.json o el entorno, no se añade ni se quita nada desde aquí."""
from __future__ import annotations

from flask import jsonify, redirect, render_template, request, url_for

from .... import providers, uids
from ....core import groups as group_core
from ....core import people
from ....i18n import _
from ....providers.oidc import client, presets
from ....providers.oidc import method as oidc
from ....settings.errors import ConfigError
from ...context import external_url, get_db, runtime, settings
from ...guards import admin_required, audit_event
from . import auth_forms, bp
from .common import action_done, checked, save_partial, split_list, to_section

PATH = "auth.oidc.providers"
TEXT_FIELDS = ("label", "issuer", "client_id", "button_label", "username_claim", "email_claim", "name_claim",
               "groups_claim", "prompt", *oidc.URL_FIELDS)
FLAGS = ("enabled", "strip_domain", "auto_provision", "sync_role_on_login", "auto_login", "single_logout",
         "diagnostics")


def _items(cfg: dict) -> list[dict]:
    """Los proveedores de los ajustes efectivos (los secretos, descifrados)."""
    return [dict(i) for i in cfg["auth"]["oidc"]["providers"]]


def _locked() -> bool:
    """La lista entera, fijada en config.json o el entorno (con algo que no es una lista: no valdría). Lo normal es
    que se fije campo a campo de cada proveedor (settings/items.py): eso lo dice :func:`_item_locked`."""
    return PATH in runtime().locked()


def _item_locked(pid: str) -> str | None:
    """Por qué no se puede quitar el proveedor ``pid`` (algún campo suyo, fijado fuera de la web), o ``None``."""
    path = f"{PATH}.{pid}"
    return runtime().lock_message(path) if runtime().lock_of(path) else None


@auth_forms.family_parser("oidc")
def parse(cfg: dict) -> dict:
    """La lista entera, cada proveedor con los campos de su pestaña (``oidc-<uid>_<campo>``). Uno cuya pestaña no se
    envió (fijada fuera de la web: campos desactivados) queda como estaba; un secreto vacío, el guardado."""
    f = request.form
    out = []
    for item in _items(cfg):
        key = oidc.PREFIX + item["uid"]
        if f"{key}_tab" not in f:            # su pestaña no vino (la lista fijada fuera): como estaba
            out.append(item)
            continue
        method = providers.get(key)
        own = auth_forms.item_parser_for(method.template) if method is not None else None
        if own is not None:              # uno con su pestaña propia (Entra ID): lo lee su módulo
            out.append(own(item))
            continue
        for name in TEXT_FIELDS:
            item[name] = f.get(f"{key}_{name}", "").strip()
        for name in FLAGS:
            item[name] = checked(f"{key}_{name}")
        secret = f.get(f"{key}_client_secret", "").strip()
        if secret:
            item["client_secret"] = secret
        elif checked(f"{key}_client_secret_clear"):
            item["client_secret"] = ""
        item["scopes"] = split_list(f.get(f"{key}_scopes", "").replace(" ", ","))
        item["allowed_groups"] = split_list(f.get(f"{key}_allowed_groups", ""))
        item["role_mappings"] = auth_forms.role_mappings_from_form(key, f"{PATH}.{item['uid']}.role_mappings")
        role = f.get(f"{key}_default_role", "").strip()
        item["default_role"] = auth_forms.existing_role(role, f"{PATH}.{item['uid']}.default_role") if role else ""
        try:
            item["timeout_seconds"] = int(f.get(f"{key}_timeout_seconds") or 15)
        except ValueError as exc:
            raise ConfigError(_("%(field)s must be a whole number", field=_("Timeout (seconds)")),
                              f"{PATH}.{item['uid']}.timeout_seconds") from exc
        out.append(item)
    return {"providers": out}


MARKED = ("prompt", "scopes", "timeout_seconds", "auto_login", "single_logout", "username_claim", "email_claim",
          "name_claim", "groups_claim", "strip_domain", "auto_provision", "sync_role_on_login", "button_label",
          "diagnostics")


def base_of(section: dict) -> dict:
    """Todos sus valores de serie: los de un proveedor OIDC con lo que pone su plantilla (uno de Entra ID, los suyos)."""
    preset = presets.get(section["preset"])
    if preset.kind == "entraid":
        from ....providers.entraid import method as entra_method  # noqa: PLC0415
        return {**oidc.new_item(), **entra_method.DEFAULTS}
    return oidc.new_item(username_claim=preset.username_claim, groups_claim=preset.groups_claim,
                         scopes=list(preset.scopes))


def _defaults(section: dict) -> dict:
    """Los valores de serie de su pestaña (los de :func:`base_of` que se marcan)."""
    return auth_forms.item_defaults(base_of(section), MARKED, presets.get(section["preset"]))


@auth_forms.page_context("oidc")
def context(cfg: dict) -> dict:
    """Para la pestaña de cada proveedor y la de dar de alta: su plantilla, sus direcciones de vuelta y de cierre de
    sesión, lo último que se supo de su descubrimiento (sin conectar), y las plantillas."""
    found = {}
    for m in providers.methods():
        # Los de su plantilla: un Entra ID (otra clase de la familia, oidc_entraid) tiene la suya (entraid.py)
        if m.family != "oidc" or m.template != "oidc":
            continue
        section = m.section(cfg)
        found[m.key] = {"preset": presets.get(section["preset"]),
                        "callback": external_url("auth.sso_callback", method=m.key),
                        "frontchannel": external_url("auth.sso_frontchannel_logout", method=m.key),
                        "check": client.last_check(section["issuer"]),
                        "defaults": _defaults(section),
                        **auth_forms.seen_context(m.key, m.claim_uses(section))}
    sample = external_url("auth.sso_callback", method=oidc.PREFIX + "ID")
    return {"oidc": found, "oidc_presets": list(presets.PRESETS.values()), "oidc_locked": _locked(),
            "oidc_callback_pattern": sample.replace(oidc.PREFIX + "ID", oidc.PREFIX + "{id}"),
            "oidc_prompts": [("", _("As the provider decides")), ("select_account", _("Choose the account")),
                             ("login", _("Always ask for the password")), ("consent", _("Ask for consent"))]}


def new_uid() -> str:
    """El uid de un proveedor nuevo: un UUID al azar (su clave, oidc-<uid> o saml-<uid>; nunca su nombre)."""
    return uids.new()


@bp.post("/auth/oidc/add")
@admin_required
def oidc_add():
    """Da de alta un proveedor (apagado: se enciende en su pestaña tras probarlo) con lo de su plantilla y lo escrito.
    Vuelve a su pestaña; si no vale, a la de dar de alta con el motivo."""
    f = request.form
    preset = presets.get(f.get("preset", "generic"))
    label = (f.get("label") or "").strip()[:60] or str(preset.label)
    # Entra ID, «Regístrala por mí» (entra_way, la marcada en la página): con OIDC o SAML, el asistente crea su
    # aplicación y rellena lo que falta, así que lo que quedara escrito en los campos de «Ya la tengo» no cuenta. Sin
    # ella, «Ya la tengo»
    register = preset.kind == "entraid" and f.get("entra_way") == "register"
    if f.get("protocol") == "saml" and "saml" in preset.protocols:      # con SAML: otra familia (providers/saml)
        from . import saml as saml_views  # noqa: PLC0415
        return saml_views.add_provider(f, request.files, preset, label, register=register)
    if _locked():
        return action_done("auth", "p-oidc-new", runtime().lock_message(PATH), ok=False)
    cfg = settings()
    items = _items(cfg)
    pid = new_uid()
    typed = {"client_id": (f.get("client_id") or "").strip(), "client_secret": (f.get("client_secret") or "").strip()}
    if preset.kind:      # una clase propia (Entra ID): su tenant, y lo demás de serie de esa clase
        item = oidc.new_item(uid=pid, label=label, preset=preset.key) if register else \
            oidc.new_item(uid=pid, label=label, preset=preset.key, tenant_id=(f.get("tenant_id") or "").strip(), **typed)
    else:
        item = oidc.new_item(uid=pid, label=label, preset=preset.key,
                             issuer=(f.get("issuer") or "").strip() or preset.issuer, **typed,
                             username_claim=preset.username_claim, groups_claim=preset.groups_claim,
                             scopes=list(preset.scopes), openid=preset.openid, **dict(preset.endpoints))
    _draft, error = save_partial(lambda: {"auth": {"oidc": {"providers": [*items, item]}}})
    if error is not None:
        return action_done("auth", "p-oidc-new", str(error), ok=False)
    audit_event("oidc_provider_added", None, f"{oidc.PREFIX}{pid}:{preset.key}")
    if register:     # «Añadir y registrar en Entra ID»: a su asistente (inicia sesión con Microsoft y la crea)
        return redirect(url_for("settings.entra_register_page", provider=pid))
    return to_section("auth", f"p-{oidc.PREFIX}{pid}")


@bp.post("/auth/oidc/<pid>/remove")
@admin_required
def oidc_remove(pid: str):
    """Quita un proveedor. No si hay cuentas o grupos suyos (se quedarían sin forma de entrar ni nombre): primero se
    borran o se pasan a otra forma de entrar, o se apaga."""
    key = oidc.PREFIX + pid
    cfg = settings()
    items = _items(cfg)
    if not any(i["uid"] == pid for i in items):
        return action_done("auth", "", _("That provider no longer exists."), ok=False)
    if _locked() or _item_locked(pid):
        return action_done("auth", f"p-{key}", _item_locked(pid) or runtime().lock_message(PATH), ok=False)
    accounts = people.count_by_source(get_db()).get(key, 0)
    groups = len(group_core.list_all(get_db(), source=key))
    if accounts or groups:
        return action_done("auth", f"p-{key}", _("It cannot be removed while it has accounts (%(accounts)s) or groups "
                                                 "(%(groups)s): delete them or turn it off instead.",
                                                 accounts=accounts, groups=groups), ok=False)
    _draft, error = save_partial(lambda: {"auth": {"oidc": {"providers": [i for i in items if i["uid"] != pid]}}})
    if error is not None:
        return action_done("auth", f"p-{key}", str(error), ok=False)
    audit_event("oidc_provider_removed", None, key)
    return to_section("auth", "ways-title")


@bp.post("/auth/oidc/check")
@admin_required
def oidc_check():
    """*Probar el descubrimiento* (dar de alta) y *Probar la conexión* (la pestaña de uno): con lo escrito, sin
    guardar. JSON ``{"ok", "html"}`` con el resultado pintado (auth/_oidc_check.html)."""
    body = request.get_json(silent=True) or request.form
    section = oidc.new_item(issuer=str(body.get("issuer") or "").strip()[:500],
                            groups_claim=str(body.get("groups_claim") or "").strip()[:100],
                            scopes=split_list(str(body.get("scopes") or "").replace(" ", ","))[:20],
                            jwks_url=str(body.get("jwks_url") or "").strip()[:500])
    if not section["issuer"]:
        return jsonify(ok=False, message=_("Write the issuer first.")), 400
    try:
        section["issuer"] = oidc._url(section["issuer"], "issuer")
    except ConfigError as exc:
        return jsonify(ok=False, message=str(exc)), 400
    found = oidc.check(section)
    return jsonify(ok=found["ok"], html=render_template("admin/settings/auth/_oidc_check.html", check=found,
                                                        issuer=section["issuer"]))
