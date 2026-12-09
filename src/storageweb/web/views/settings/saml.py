"""Seguridad → Inicio de sesión: los proveedores SAML 2.0 (``providers/saml``). Se dan de alta desde la misma pestaña
que los OAuth2 / OIDC («Añadir SSO», eligiendo SAML: :func:`add_provider`, que llama ``oidc.oidc_add``), con
sus metadatos (por dirección o subidos); después, en su pestaña: releer o subir los metadatos (:func:`saml_metadata`),
quitarlo y sus campos (``auth_forms.family_parser("saml")``). La lista (``auth.saml.providers``) se guarda entera, con
la clave de StorageWeb de cada uno cifrada; si está fijada en config.json o el entorno, no se cambia desde aquí.

Lo de un SAML de Entra ID (registrar, renovar, reparar y probar su aplicación en Entra ID) está en
``entraid_saml.py``."""
from __future__ import annotations


from flask import redirect, request, url_for

from .... import providers, uids
from ....clock import now_iso
from ....core import groups as group_core
from ....core import people
from ....i18n import _, format_date, ngettext
from ....providers.entraid import register as entra_register
from ....providers.oidc import presets
from ....providers.saml import metadata as saml_metadata_mod
from ....providers.saml import method as saml
from ....providers.saml import protocol

from ...context import external_url, get_db, runtime, settings
from ...guards import admin_required, audit_event
from . import auth_forms, bp
from .common import action_done, checked, save_partial, split_list, to_section

PATH = "auth.saml.providers"
TEXT_FIELDS = ("label", "metadata_url", "username_attribute", "email_attribute", "name_attribute", "groups_attribute",
               "roles_attribute", "name_id_format", "button_label", "entra_tenant_id", "entra_app_id")
NUMBERS = ("cert_months", "cert_warn_days")        # los valida el cargador (fuera de rango: el error, junto al campo)
FLAGS = ("enabled", "strip_domain", "auto_provision", "sync_role_on_login", "auto_login", "sign_requests",
         "force_authn", "desktop_sign_in", "diagnostics")


def _items(cfg: dict) -> list[dict]:
    return [dict(i) for i in cfg["auth"]["saml"]["providers"]]


def _locked() -> bool:
    """La lista entera, fijada en config.json o el entorno (con algo que no es una lista: no valdría). Lo normal es
    que se fije campo a campo de cada proveedor (settings/items.py): eso lo dice :func:`_item_locked`."""
    return PATH in runtime().locked()


def _item_locked(pid: str) -> str | None:
    """Por qué no se puede quitar el proveedor ``pid`` (algún campo suyo, fijado fuera de la web), o ``None``."""
    path = f"{PATH}.{pid}"
    return runtime().lock_message(path) if runtime().lock_of(path) else None


@auth_forms.family_parser("saml")
def parse(cfg: dict) -> dict:
    """La lista entera, cada proveedor con los campos de su pestaña (``saml-<uid>_<campo>``); uno cuya pestaña no se
    envió (fijada fuera de la web) queda como estaba, y también cada campo que su pestaña no tiene (con Entra ID, la
    dirección de los metadatos: sale de su tenant y su aplicación). Los metadatos no se tocan aquí (los cambia
    :func:`saml_metadata`)."""
    f = request.form
    out = []
    for item in _items(cfg):
        key = saml.PREFIX + item["uid"]
        if f"{key}_tab" not in f:            # su pestaña no vino (la lista fijada fuera): como estaba
            out.append(item)
            continue
        for name in TEXT_FIELDS:
            if f"{key}_{name}" in f:
                item[name] = f.get(f"{key}_{name}", "").strip()[:500]
        if item.get("preset") == "entraid" and item.get("entra_tenant_id") and item.get("entra_app_id"):
            item["metadata_url"] = entra_register.saml_metadata_url(item["entra_tenant_id"], item["entra_app_id"])
        for name in NUMBERS:
            if f"{key}_{name}" in f:
                item[name] = f.get(f"{key}_{name}", "").strip()[:6]
        for name in FLAGS:
            item[name] = checked(f"{key}_{name}")
        item["label"] = item["label"][:60] or item["uid"]
        item["allowed_groups"] = split_list(f.get(f"{key}_allowed_groups", ""))
        item["role_mappings"] = auth_forms.role_mappings_from_form(key, f"{PATH}.{item['uid']}.role_mappings")
        role = f.get(f"{key}_default_role", "").strip()
        item["default_role"] = auth_forms.existing_role(role, f"{PATH}.{item['uid']}.default_role") if role else ""
        out.append(item)
    return {"providers": out}


MARKED = ("username_attribute", "email_attribute", "name_attribute", "groups_attribute", "roles_attribute",
          "name_id_format", "button_label", "strip_domain", "auto_provision", "sync_role_on_login", "auto_login",
          "sign_requests", "force_authn", "desktop_sign_in", "cert_months", "cert_warn_days",
          "diagnostics")


def base_of(section: dict) -> dict:
    """Todos sus valores de serie: los de un proveedor SAML con los atributos de su plantilla."""
    hints = presets.get(section["preset"]).saml or presets.SamlPreset()
    return saml.new_item(username_attribute=hints.username_attribute, email_attribute=hints.email_attribute,
                         name_attribute=hints.name_attribute, groups_attribute=hints.groups_attribute,
                         roles_attribute=hints.roles_attribute)


def _defaults(section: dict) -> dict:
    """Los valores de serie de su pestaña (los de :func:`base_of` que se marcan)."""
    return auth_forms.item_defaults(base_of(section), MARKED, presets.get(section["preset"]))


@auth_forms.page_context("saml")
def context(cfg: dict) -> dict:
    """Para la pestaña de cada uno: su plantilla, lo de StorageWeb (Entity ID, dirección de vuelta), lo que dicen sus
    metadatos (sin conectar: los guardados), sus certificados, lo que mandó en la última entrada; y los patrones de
    las direcciones para la pestaña de dar de alta."""
    from . import entraid_saml  # noqa: PLC0415 (importa este módulo)
    found = {}
    for m in providers.methods():
        if m.family != "saml":
            continue
        section = m.section(cfg)
        seen = auth_forms.last_seen(m.key)
        found[m.key] = {
            "preset": presets.get(section["preset"]),
            "entity_id": external_url("auth.sso_metadata", method=m.key),
            "acs": external_url("auth.sso_callback", method=m.key),
            "idp": saml_metadata_mod.idp_of(section["metadata_xml"]),
            "sp_days": protocol.certificate_days(section["sp_cert"]) if section["sp_cert"] else None,
            "seen": seen,
            "defaults": _defaults(section),
            **entraid_saml.card(cfg, m.key, section),
            "uses": m.seen_uses(section, (seen or {}).get("values") or {})}
    acs = external_url("auth.sso_callback", method=saml.PREFIX + "ID")
    entity = external_url("auth.sso_metadata", method=saml.PREFIX + "ID")
    return {"saml": found, "saml_locked": _locked(),
            "saml_acs_pattern": acs.replace(saml.PREFIX + "ID", saml.PREFIX + "{id}"),
            "saml_entity_pattern": entity.replace(saml.PREFIX + "ID", saml.PREFIX + "{id}")}


def _read_metadata(url: str, upload) -> str:
    """Los metadatos subidos (si hay fichero) o los de ``url``. :class:`saml_metadata_mod.MetadataError` si no valen."""
    if upload is not None and upload.filename:
        data = upload.read(saml_metadata_mod.MAX_BYTES + 1)
        if len(data) > saml_metadata_mod.MAX_BYTES:
            raise saml_metadata_mod.MetadataError(_("The metadata file is too large."))
        text = data.decode("utf-8", errors="replace")
        saml_metadata_mod.parse(text)
        return text
    if not url:
        raise saml_metadata_mod.MetadataError(_("Write the address of its metadata or upload them."))
    return saml_metadata_mod.fetch(url)


def add_provider(f, files, preset, label: str, *, register: bool = False):
    """Da de alta un proveedor SAML (apagado) con lo de su plantilla, sus metadatos (de la dirección o subidos) y una
    clave nueva de StorageWeb para él. Vuelve a su pestaña; si no vale, a la de dar de alta con el motivo.
    ``register`` (Entra ID, «Regístrala por mí»): sin metadatos todavía, y al asistente que crea su aplicación. Con
    Entra ID y «Ya la tengo», su tenant y su aplicación (``saml_tenant_id``, ``saml_app_id``): sus metadatos salen de
    ahí."""
    if _locked():
        return action_done("auth", "p-oidc-new", runtime().lock_message(PATH), ok=False)
    if protocol.available() is not None:
        return action_done("auth", "p-oidc-new", _("SAML needs the «saml» extra (signxml), which is not installed."),
                           ok=False)
    url = (f.get("metadata_url") or "").strip()
    xml = ""
    entra = {}
    tenant, app_id = (f.get("saml_tenant_id") or "").strip()[:64], (f.get("saml_app_id") or "").strip()[:64]
    if preset.kind == "entraid" and not register and (tenant or app_id):
        if not (tenant and app_id):
            return action_done("auth", "p-oidc-new", _("Write its Tenant ID and its Application ID."), ok=False)
        url = entra_register.saml_metadata_url(tenant, app_id)
        entra = {"entra_tenant_id": tenant, "entra_app_id": app_id}
        files = {}          # de ahí, no de un fichero
    if register:            # los metadatos llegarán de la aplicación que cree el asistente
        url = ""
    else:
        try:
            xml = _read_metadata(url, files.get("metadata_file"))
        except saml_metadata_mod.MetadataError as exc:
            return action_done("auth", "p-oidc-new", exc.message, ok=False)
    cfg = settings()
    items = _items(cfg)
    pid = uids.new()                     # su uid: la clave saml-<uid>, sus direcciones, sus cuentas
    sp_key, sp_cert = protocol.new_sp_keypair(label)
    hints = preset.saml or presets.SamlPreset()
    uploaded = bool(files.get("metadata_file") and files["metadata_file"].filename)
    item = saml.new_item(uid=pid, label=label, preset=preset.key, metadata_url="" if uploaded else url,
                         metadata_xml=xml, metadata_at=now_iso() if xml else "",
                         username_attribute=hints.username_attribute, email_attribute=hints.email_attribute,
                         name_attribute=hints.name_attribute, groups_attribute=hints.groups_attribute,
                         roles_attribute=hints.roles_attribute, sp_key=sp_key, sp_cert=sp_cert, **entra)
    _draft, error = save_partial(lambda: {"auth": {"saml": {"providers": [*items, item]}}})
    if error is not None:
        return action_done("auth", "p-oidc-new", str(error), ok=False)
    audit_event("saml_provider_added", None, f"{saml.PREFIX}{pid}:{preset.key}")
    if register:
        return redirect(url_for("settings.saml_entra_register", pid=pid))
    return to_section("auth", f"p-{saml.PREFIX}{pid}")


@bp.post("/auth/saml/<pid>/metadata")
@admin_required
def saml_metadata(pid: str):
    """*Releer los metadatos* (de su dirección) o *Subir los metadatos* (un fichero): los guarda si valen (un
    certificado nuevo del proveedor llega así). Sin recargar la página (``data-quiet``)."""
    key = saml.PREFIX + pid
    items = _items(settings())
    item = next((i for i in items if i["uid"] == pid), None)
    if item is None:
        return action_done("auth", "", _("That provider no longer exists."), ok=False)
    fixed = next((f"{PATH}.{pid}.{name}" for name in ("metadata_xml", "metadata_at")
                  if runtime().lock_of(f"{PATH}.{pid}.{name}")), None)
    if _locked() or fixed:                       # sus metadatos los pone config.json o el entorno
        return action_done("auth", f"p-{key}", runtime().lock_message(fixed or PATH), ok=False)
    upload = request.files.get("metadata_file")
    try:
        xml = _read_metadata(item["metadata_url"], upload)
    except saml_metadata_mod.MetadataError as exc:
        return action_done("auth", f"p-{key}", exc.message, ok=False)
    before = saml_metadata_mod.idp_of(item.get("metadata_xml") or "")
    item.update(metadata_xml=xml, metadata_at=now_iso(), **({"metadata_url": ""} if upload and upload.filename else {}))
    _draft, error = save_partial(lambda: {"auth": {"saml": {"providers": items}}})
    if error is not None:
        return action_done("auth", f"p-{key}", str(error), ok=False)
    audit_event("saml_metadata_read", None, key)
    return action_done("auth", f"p-{key}", metadata_news(before, saml_metadata_mod.parse(xml),
                                                         uploaded=bool(upload and upload.filename)))


def metadata_news(before, after, uploaded: bool = False) -> str:
    """Qué cambió al releer (o subir) los metadatos de un proveedor SAML, para el aviso: un certificado de firma nuevo,
    uno que ya no está, otra dirección de entrada u otro Entity ID; o que todo sigue igual y hasta cuándo vale su
    certificado. ``before``: los de antes (``None`` si no había)."""
    newest = max(after.certificates, key=lambda c: c.not_after)
    until = format_date(newest.not_after.isoformat())
    lead = _("Metadata uploaded.") if uploaded else _("Metadata read again.")
    if before is None:
        return f"{lead} {_('Its signing certificate is valid until %(date)s.', date=until)}"
    old = {c.fingerprint for c in before.certificates}
    new = {c.fingerprint for c in after.certificates}
    changes = []
    added = [c for c in after.certificates if c.fingerprint not in old]
    if added:
        changes.append(_("a new signing certificate (until %(date)s)",
                         date=format_date(max(added, key=lambda c: c.not_after).not_after.isoformat())))
    gone = len(old - new)
    if gone:
        changes.append(ngettext("%(num)s certificate is no longer there", "%(num)s certificates are no longer there",
                                gone))
    if (before.sso_redirect, before.slo) != (after.sso_redirect, after.slo):
        changes.append(_("where to sign in or out changed"))
    if before.entity_id != after.entity_id:
        changes.append(_("its identifier (Entity ID) changed"))
    if not changes:
        return f"{lead} {_('Nothing changed: its signing certificate is valid until %(date)s.', date=until)}"
    return f"{lead} {_('Changes: %(list)s.', list='; '.join(changes))}"


@bp.post("/auth/saml/<pid>/remove")
@admin_required
def saml_remove(pid: str):
    """Quita un proveedor SAML; no si hay cuentas o grupos suyos (se apaga, en su lugar)."""
    key = saml.PREFIX + pid
    items = _items(settings())
    if not any(i["uid"] == pid for i in items):
        return action_done("auth", "", _("That provider no longer exists."), ok=False)
    if _locked() or _item_locked(pid):
        return action_done("auth", f"p-{key}", _item_locked(pid) or runtime().lock_message(PATH), ok=False)
    accounts_n = people.count_by_source(get_db()).get(key, 0)
    groups_n = len(group_core.list_all(get_db(), source=key))
    if accounts_n or groups_n:
        return action_done("auth", f"p-{key}", _("It cannot be removed while it has accounts (%(accounts)s) or groups "
                                                 "(%(groups)s): delete them or turn it off instead.",
                                                 accounts=accounts_n, groups=groups_n), ok=False)
    _draft, error = save_partial(lambda: {"auth": {"saml": {"providers": [i for i in items if i["uid"] != pid]}}})
    if error is not None:
        return action_done("auth", f"p-{key}", str(error), ok=False)
    audit_event("saml_provider_removed", None, key)
    return to_section("auth", "ways-title")
