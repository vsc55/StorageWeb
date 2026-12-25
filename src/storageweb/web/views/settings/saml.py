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
from ....core.audit.details import detail_of
from ....i18n import _, format_date, ngettext
from ....providers.entraid import register as entraid_register
from ....providers.oidc import presets
from ....providers.saml import metadata as saml_metadata_mod
from ....providers.saml import method as saml
from ....providers.saml import protocol

from ...context import external_url, runtime, settings
from ...guards import admin_required, audit_event
from . import auth_forms, bp
from .common import action_done, checked, save_partial, to_page

PATH = "auth.saml.providers"
TEXT_FIELDS = ("label", "metadata_url", "username_attribute", "email_attribute", "name_attribute", "groups_attribute",
               "roles_attribute", "name_id_format", "button_label", "entraid_tenant_id", "entraid_client_id")
NUMBERS = ("cert_months", "cert_warn_days")        # los valida el cargador (fuera de rango: el error, junto al campo)
FLAGS = ("enabled", "strip_domain", "auto_provision", "sync_role_on_login", "auto_login", "sign_requests",
         "force_authn", "desktop_login", "diagnostics")


def _items(cfg: dict) -> list[dict]:
    return auth_forms.family_items(cfg, "saml")


def _locked() -> bool:
    return auth_forms.family_locked("saml")


def _item_locked(provider_uid: str) -> str | None:
    return auth_forms.item_locked("saml", provider_uid)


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
        if item.get("preset") == "entraid" and item.get("entraid_tenant_id") and item.get("entraid_client_id"):
            item["metadata_url"] = entraid_register.saml_metadata_url(item["entraid_tenant_id"], item["entraid_client_id"])
        for name in NUMBERS:
            if f"{key}_{name}" in f:
                item[name] = f.get(f"{key}_{name}", "").strip()[:6]
        for name in FLAGS:
            item[name] = checked(f"{key}_{name}")
        item["label"] = item["label"][:60] or item["uid"]
        item.update(auth_forms.access_fields(key, f"{PATH}.{item['uid']}"))     # quién entra y con qué rol
        out.append(item)
    return {"providers": out}


MARKED = ("username_attribute", "email_attribute", "name_attribute", "groups_attribute", "roles_attribute",
          "name_id_format", "button_label", "strip_domain", "auto_provision", "sync_role_on_login", "auto_login",
          "sign_requests", "force_authn", "desktop_login", "cert_months", "cert_warn_days",
          "diagnostics")


def base_of(section: dict) -> dict:
    """Todos sus valores de serie: los de un proveedor SAML con los atributos de su plantilla."""
    hints = presets.get(section["preset"]).saml or presets.SAMLPreset()
    return saml.new_item(username_attribute=hints.username_attribute, email_attribute=hints.email_attribute,
                         name_attribute=hints.name_attribute, groups_attribute=hints.groups_attribute,
                         roles_attribute=hints.roles_attribute)


def _defaults(section: dict) -> dict:
    """Los valores de serie de su pestaña (los de :func:`base_of` que se marcan)."""
    return auth_forms.item_defaults(base_of(section), MARKED, presets.get(section["preset"]))


@auth_forms.page_context("saml")
def context(cfg: dict) -> dict:
    """Para la pestaña de cada uno: su plantilla, lo de StorageWeb (Entity ID, dirección de vuelta), lo que dicen sus
    metadatos (sin conectar: los guardados), sus certificados, lo que mandó en el último inicio de sesión; y los patrones de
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
            "acs_url": external_url("auth.sso_callback", method=m.key),
            "idp": saml_metadata_mod.idp_of(section["metadata_xml"]),
            "sp_days": protocol.certificate_days(section["sp_cert"]) if section["sp_cert"] else None,
            "seen": seen,
            "defaults": _defaults(section),
            **entraid_saml.card(cfg, m.key, section),
            "uses": m.seen_uses(section, (seen or {}).get("values") or {})}
    new = saml.PREFIX + auth_forms.pending_uid()      # el de «Añadir SSO»: lo que se registra antes de añadirlo
    return {"saml": found, "saml_locked": _locked(),
            "saml_new_acs": external_url("auth.sso_callback", method=new),
            "saml_new_entity": external_url("auth.sso_metadata", method=new)}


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
    if protocol.unavailable() is not None:
        return action_done("auth", "p-oidc-new", _("SAML needs the «saml» extra (signxml), which is not installed."),
                           ok=False)
    url = (f.get("metadata_url") or "").strip()
    xml = ""
    entraid = {}
    tenant, app_id = (f.get("saml_tenant_id") or "").strip()[:64], (f.get("saml_app_id") or "").strip()[:64]
    if preset.kind == "entraid" and not register and (tenant or app_id):
        if not (tenant and app_id):
            return action_done("auth", "p-oidc-new", _("Write its tenant ID and its client ID."), ok=False)
        url = entraid_register.saml_metadata_url(tenant, app_id)
        entraid = {"entraid_tenant_id": tenant, "entraid_client_id": app_id}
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
    provider_uid = auth_forms.pending_uid()       # el de las direcciones que enseña la página: la clave saml-<uid>, sus cuentas
    sp_key, sp_cert = protocol.new_sp_keypair(label)
    hints = preset.saml or presets.SAMLPreset()
    uploaded = bool(files.get("metadata_file") and files["metadata_file"].filename)
    item = saml.new_item(uid=provider_uid, label=label, preset=preset.key, metadata_url="" if uploaded else url,
                         metadata_xml=xml, metadata_at=now_iso() if xml else "",
                         username_attribute=hints.username_attribute, email_attribute=hints.email_attribute,
                         name_attribute=hints.name_attribute, groups_attribute=hints.groups_attribute,
                         roles_attribute=hints.roles_attribute, sp_key=sp_key, sp_cert=sp_cert, **entraid)
    _draft, error = save_partial(lambda: {"auth": {"saml": {"providers": [*items, item]}}})
    if error is not None:
        return action_done("auth", "p-oidc-new", error.message, ok=False)
    audit_event("provider_created", f"{saml.PREFIX}{provider_uid}", detail_of(preset=preset.key))
    if register:
        return redirect(url_for("settings.saml_entraid_register", provider_uid=provider_uid))
    return to_page("auth", f"p-{saml.PREFIX}{provider_uid}")


@bp.post("/auth/saml/<provider_uid>/metadata")
@admin_required
def saml_metadata(provider_uid: str):
    """*Releer los metadatos* (de su dirección) o *Subir los metadatos* (un fichero): los guarda si valen (un
    certificado nuevo del proveedor llega así). Sin recargar la página (``data-quiet``)."""
    key = saml.PREFIX + provider_uid
    items = _items(settings())
    item = next((i for i in items if i["uid"] == provider_uid), None)
    if item is None:
        return action_done("auth", "", _("That provider no longer exists."), ok=False)
    fixed = next((f"{PATH}.{provider_uid}.{name}" for name in ("metadata_xml", "metadata_at")
                  if runtime().lock_of(f"{PATH}.{provider_uid}.{name}")), None)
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
        return action_done("auth", f"p-{key}", error.message, ok=False)
    audit_event("saml_metadata_read", None, detail_of(method=key))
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


@bp.post("/auth/saml/<provider_uid>/delete")
@admin_required
def saml_delete(provider_uid: str):
    """Quita un proveedor SAML; no si hay cuentas o grupos suyos (se apaga, en su lugar)."""
    return auth_forms.delete_provider("saml", provider_uid)
