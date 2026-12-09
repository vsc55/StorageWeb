"""Seguridad → Inicio de sesión: los directorios LDAP y Active Directory (``providers/ldap``). Cada uno tiene su pestaña
(auth/ldap.html) y se da de alta en la suya, «LDAP / AD» (auth/ldap_add.html). Aquí: leer la pestaña de cada uno al
guardar la página (``auth_forms.family_parser("ldap")``), darlo de alta, quitarlo y *Probar conexión* (con lo guardado,
o con lo escrito al darlo de alta, sin guardar). La lista (``auth.ldap.providers``) se guarda entera, con su contraseña
de la cuenta de servicio cifrada; se fija campo a campo en config.json o el entorno (settings/items.py)."""
from __future__ import annotations

from flask import jsonify, render_template, request, session

from .... import providers, uids
from ....clock import now_iso
from ....core import groups as group_core
from ....core import people
from ....i18n import _
from ....providers.ldap import client
from ....providers.ldap import method as ldap
from ....providers.ldap import presets
from ...context import get_db, runtime, settings
from ...guards import admin_required, audit_event
from . import auth_forms, bp
from .common import action_done, checked, save_partial, split_list, to_section

PATH = "auth.ldap.providers"
NUMBERS = ("port", "timeout")           # los valida el cargador (fuera de rango: el error, junto al campo)


def _items(cfg: dict) -> list[dict]:
    return [dict(i) for i in cfg["auth"]["ldap"]["providers"]]


def _locked() -> bool:
    """La lista entera, fijada en config.json o el entorno (con algo que no es una lista). Lo normal es que se fije
    campo a campo (settings/items.py): :func:`_item_locked`."""
    return PATH in runtime().locked()


def _item_locked(pid: str) -> str | None:
    path = f"{PATH}.{pid}"
    return runtime().lock_message(path) if runtime().lock_of(path) else None


@auth_forms.family_parser("ldap")
def parse(cfg: dict) -> dict:
    """La lista entera, cada directorio con los campos de su pestaña (``ldap-<uid>_<campo>``); uno cuya pestaña no se
    envió queda como estaba. La contraseña de la cuenta de servicio vacía = se queda la guardada (o se borra con
    su papelera)."""
    f = request.form
    out = []
    for item in _items(cfg):
        key = ldap.PREFIX + item["uid"]
        if f"{key}_tab" not in f:
            out.append(item)
            continue
        for name in ("label", *ldap.TEXTS, "security", "groups"):
            if f"{key}_{name}" in f:
                item[name] = f.get(f"{key}_{name}", "").strip()[:4000 if name == "ca_cert" else 500]
        for name in NUMBERS:
            if f"{key}_{name}" in f:
                item[name] = f.get(f"{key}_{name}", "").strip()[:6]
        for name in ldap.FLAGS:
            item[name] = checked(f"{key}_{name}")
        secret = f.get(f"{key}_bind_password", "")
        if secret:
            item["bind_password"] = secret
        elif checked(f"{key}_bind_password_clear"):
            item["bind_password"] = ""
        item["label"] = (item.get("label") or "")[:60] or item["uid"]
        item["allowed_groups"] = split_list(f.get(f"{key}_allowed_groups", ""))
        item["role_mappings"] = auth_forms.role_mappings_from_form(key, f"{PATH}.{item['uid']}.role_mappings")
        role = f.get(f"{key}_default_role", "").strip()
        item["default_role"] = auth_forms.existing_role(role, f"{PATH}.{item['uid']}.default_role") if role else ""
        out.append(item)
    return {"providers": out}


# Los campos que marcan «cambiado» respecto a lo de serie de su plantilla (auth/_item_marks.html)
MARKED = ("security", "port", "verify_cert", "timeout", "user_bind", "user_filter", "username_attribute",
          "name_attribute", "email_attribute", "id_attribute", "strip_domain", "groups", "group_base_dn",
          "group_filter", "group_name_attribute", "nested_groups", "auto_provision", "sync_role_on_login",
          "diagnostics")


def _check_key(key: str) -> str:
    return f"ldap_check:{key}"


@auth_forms.page_context("ldap")
def context(cfg: dict) -> dict:
    """Para la pestaña de cada directorio: su plantilla, lo de serie (sus marcas), la última *Probar conexión* (en la
    sesión: nunca se conecta al abrir la página) y lo que mandó en la última entrada (Diagnóstico); y las plantillas
    para la de dar de alta."""
    found = {}
    for m in providers.methods():
        if m.family != "ldap":
            continue
        section = m.section(cfg)
        seen = auth_forms.last_seen(m.key)
        found[m.key] = {"preset": presets.get(section["preset"]),
                        "defaults": auth_forms.item_defaults(ldap.new_item(preset=section["preset"]), MARKED,
                                                             presets.get(section["preset"])),
                        "check": session.get(_check_key(m.key)),
                        "seen": seen, "uses": m.seen_uses(section, (seen or {}).get("values") or {})}
    return {"ldap": found, "ldap_presets": list(presets.PRESETS.values()), "ldap_locked": _locked(),
            "ldap_unavailable": client.available() is not None}


@bp.post("/auth/ldap/add")
@admin_required
def ldap_add():
    """Da de alta un directorio (apagado: se enciende en su pestaña tras probarlo) con lo de su plantilla y lo
    escrito. Vuelve a su pestaña; si no vale, a la de dar de alta con el motivo."""
    if _locked():
        return action_done("auth", "p-ldap-new", runtime().lock_message(PATH), ok=False)
    f = request.form
    preset = presets.get(f.get("preset", "generic"))
    pid = uids.new()
    item = ldap.new_item(uid=pid, label=(f.get("label") or "").strip()[:60] or str(preset.label), preset=preset.key,
                         **_typed(f))
    items = _items(settings())
    _draft, error = save_partial(lambda: {"auth": {"ldap": {"providers": [*items, item]}}})
    if error is not None:
        return action_done("auth", "p-ldap-new", str(error), ok=False)
    audit_event("ldap_provider_added", None, f"{ldap.PREFIX}{pid}:{preset.key}")
    return to_section("auth", f"p-{ldap.PREFIX}{pid}")


def _typed(f) -> dict:
    """Lo escrito en la pestaña de dar de alta (lo que no esté, de su plantilla)."""
    out = {}
    for name in ("server", "base_dn", "bind_dn"):
        if (f.get(name) or "").strip():
            out[name] = f.get(name).strip()[:500]
    if f.get("security") in ldap.SECURITY:
        out["security"] = f.get("security")
    if f.get("bind_password"):
        out["bind_password"] = f.get("bind_password")
    return out


@bp.post("/auth/ldap/<pid>/remove")
@admin_required
def ldap_remove(pid: str):
    """Quita un directorio; no si hay cuentas o grupos suyos (se apaga, en su lugar)."""
    key = ldap.PREFIX + pid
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
    _draft, error = save_partial(lambda: {"auth": {"ldap": {"providers": [i for i in items if i["uid"] != pid]}}})
    if error is not None:
        return action_done("auth", f"p-{key}", str(error), ok=False)
    audit_event("ldap_provider_removed", None, key)
    session.pop(_check_key(key), None)
    return to_section("auth", "ways-title")


def _run_check(section: dict) -> list[dict]:
    if client.available() is not None:
        return [{"key": "connect", "ok": False, "message": _("It needs the «ldap» extra (ldap3).")}]
    try:
        return client.check(section)
    except (client.LDAPUnavailable, ValueError) as exc:
        return [{"key": "connect", "ok": False, "message": str(exc)[:300]}]


@bp.post("/auth/ldap/<pid>/check")
@admin_required
def ldap_check(pid: str):
    """*Probar conexión* de un directorio con lo guardado: llegar, enlazar con la cuenta de servicio y buscar personas y
    grupos (sin que nadie entre). Sin recargar la página (``data-quiet``): el resultado queda en su pestaña."""
    key = ldap.PREFIX + pid
    section = ldap.find(settings(), key)
    if section is None:
        return action_done("auth", "", _("That provider no longer exists."), ok=False)
    results = _run_check(section)
    ok = all(r["ok"] for r in results)
    session[_check_key(key)] = {"at": now_iso(), "results": results, "ok": ok}
    audit_event("ldap_tested", None, f"{key}:{'ok' if ok else 'problems'}")
    return action_done("auth", f"p-{key}", _("Connection with the directory checked: everything is correct.") if ok
                       else _("Connection with the directory checked: there are problems, see the details."), ok)


@bp.post("/auth/ldap/check")
@admin_required
def ldap_check_draft():
    """*Probar conexión* al darlo de alta: con lo escrito y lo de su plantilla, sin guardar. JSON ``{"ok", "html"}``
    con el resultado pintado (auth/_ldap_check.html)."""
    f = request.get_json(silent=True) or request.form
    preset = presets.get(str(f.get("preset") or "generic"))
    section = ldap.new_item(uid="00000000-0000-4000-8000-000000000000", preset=preset.key, **_typed(f))
    if not section.get("server") or not section.get("base_dn"):
        return jsonify(ok=False, message=_("Write the server and the base DN first."))
    results = _run_check(section)
    ok = all(r["ok"] for r in results)
    audit_event("ldap_tested", None, f"draft:{'ok' if ok else 'problems'}")
    return jsonify(ok=ok, html=render_template("admin/settings/auth/_ldap_check.html", results=results, at=None))
