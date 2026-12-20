"""Crear, cambiar y quitar credenciales; enlazar una ubicación a una y pasar a credencial lo escrito en una ubicación.

Cada función devuelve las listas nuevas (``security.credentials``, ``storage.locations``) que guarda quien llama
(la web, con ``save_partial``: las dos en la misma transacción). Un secreto vacío en el formulario conserva el
guardado. ``changed_at``/``changed_by`` dicen cuándo y quién cambió por última vez lo que la hace entrar (sus
campos), no su nombre.
"""
from __future__ import annotations

import copy
import uuid

from ...clock import now_iso
from ...i18n import _
from ...settings import credentials as kinds
from ...settings.errors import UserError
from .. import named
from .uses import find, fits, places, uses


class CredentialError(UserError):
    pass


def items(cfg: dict) -> list[dict]:
    """Copia de las credenciales tal cual se guardan (sin lo que añade la lectura)."""
    return [{k: copy.deepcopy(v) for k, v in c.items() if k != "origin"} for c in cfg["security"].get("credentials") or []]


def origin_of(locks: dict[str, str], uid: str) -> dict:
    """De dónde vienen sus campos: ``{"fields": {campo: "file" | "env"}, "origin": "env" | "file" | "web",
    "removable": bool}``. ``locks``: ``RuntimeSettings.locked()``."""
    prefix = f"{kinds.PATH}.{uid}."
    fields = {path[len(prefix):]: source for path, source in locks.items() if path.startswith(prefix)}
    whole = "env" if "env" in fields.values() else "file" if fields else "web"
    # Definida entera fuera de la web (su tipo viene de allí): no se cambia ni se quita desde aquí
    defined = "kind" in fields
    return {"fields": fields, "origin": whole if defined else "web", "secret_from": next(
        (fields[n] for n in kinds.SECRETS if n in fields), ""), "removable": not fields, "defined": defined}


def _clean_fields(kind_key: str, form: dict, current: dict | None) -> tuple[dict, bool]:
    """Los campos de su tipo según el formulario (un secreto vacío conserva el guardado, si es del mismo tipo) y si
    cambió alguno."""
    spec = kinds.kind(kind_key)
    if spec is None:
        raise CredentialError(_("Unknown credential type: %(type)s", type=kind_key))
    same_kind = bool(current) and current.get("kind") == kind_key
    out, changed = {}, not same_kind
    for field in spec.fields:
        raw = form.get(field.name)
        value = "" if raw is None else str(raw)
        if not field.multiline:
            value = value.strip()
        if field.secret and not value and same_kind:
            value = current.get(field.name, "")
        out[field.name] = value
        if same_kind and value != current.get(field.name, ""):
            changed = True
    return out, changed


def _details(form: dict, current: dict) -> dict:
    """Nombre, descripción y cuándo cambiarla (lo que no la hace entrar)."""
    out = {}
    if "label" in form:
        out["label"] = " ".join(str(form.get("label") or "").split())
    if "description" in form:
        out["description"] = " ".join(str(form.get("description") or "").split())
    if "rotate_by" in form:
        out["rotate_by"] = str(form.get("rotate_by") or "").strip()
    if "warn_days" in form:
        days = str(form.get("warn_days") or "").strip()
        out["warn_days"] = int(days) if days.isdigit() else (days or current.get("warn_days", kinds.WARN_DAYS))
    return out


def create(cfg: dict, form: dict, by: str) -> tuple[list[dict], dict]:
    """Una nueva con lo del formulario (``kind``, ``label``… y sus campos). Devuelve (credenciales, la nueva)."""
    kind_key = str(form.get("kind") or "").strip()
    fields, _changed = _clean_fields(kind_key, form, None)
    cred = {**kinds.blank(kind_key), **_details(form, {}), **fields, "uid": str(uuid.uuid4()),
            "changed_at": now_iso(), "changed_by": by}
    return [*items(cfg), cred], cred


def clone(cfg: dict, cred: dict) -> dict:
    """*Clonar*: una nueva como ``cred`` (su tipo y lo que no es secreto), con el nombre de copia."""
    spec = kinds.kind(cred["kind"])
    out = {**kinds.blank(cred["kind"]), **{n: cred.get(n, "") for n in spec.public},
           "description": cred.get("description", "")}
    out["label"] = named.copy_label(cred["label"], (c.get("label") or "" for c in cfg["security"]["credentials"]))
    return out


def update(cfg: dict, uid: str, form: dict, by: str) -> tuple[list[dict], dict, bool]:
    """Cambia nombre, descripción, cuándo cambiarla y, si llegan, sus campos. Devuelve (credenciales, la cambiada,
    si cambió lo que la hace entrar)."""
    current = find(cfg, uid)
    if current is None:
        raise CredentialError(_("The credential %(uid)s does not exist.", uid=uid))
    out = {k: copy.deepcopy(v) for k, v in current.items() if k != "origin"}
    out.update(_details(form, current))
    secret_changed = False
    if any(name in form for name in kinds.kind(current["kind"]).names):
        fields, secret_changed = _clean_fields(current["kind"], form, current)
        out.update(fields)
    if secret_changed:
        out["changed_at"], out["changed_by"] = now_iso(), by
    new = [out if c["uid"] == uid else c for c in items(cfg)]
    return new, out, secret_changed


def change(cfg: dict, uid: str, form: dict, by: str) -> tuple[list[dict], dict, bool]:
    """*Cambiar*: sus campos nuevos (y cuándo volver a cambiarla). Como :func:`update`."""
    return update(cfg, uid, form, by)


def remove(cfg: dict, uid: str, removable: bool = True) -> list[dict]:
    """Sin ella. :class:`CredentialError` si alguien la usa o algún campo viene de config.json o del entorno."""
    cred = find(cfg, uid)
    if cred is None:
        raise CredentialError(_("The credential %(uid)s does not exist.", uid=uid))
    used = uses(cfg, uid)
    if used:
        raise CredentialError(_("It is used by: %(names)s. Choose another one for them first.",
                                names=", ".join(u["label"] for u in used)))
    if not removable:
        raise CredentialError(_("It is set in config.json or the environment: remove it there."))
    return [c for c in items(cfg) if c["uid"] != uid]


def _locations(cfg: dict) -> list[dict]:
    return [{k: copy.deepcopy(v) for k, v in loc.items()} for loc in cfg["storage"].get("locations") or []]


def _ldap(cfg: dict) -> list[dict]:
    return [copy.deepcopy(i) for i in ((cfg.get("auth") or {}).get("ldap") or {}).get("providers") or []]


def _blank_fields(loc: dict) -> None:
    from ..locations import credential_options  # noqa: PLC0415 (locations no importa este paquete)
    for name in credential_options(loc["type"]):
        loc[name] = False if isinstance(loc.get(name), bool) else ""


def _place(cfg: dict, kind: str, uid: str) -> dict:
    found = next((p for p in places(cfg) if p["kind"] == kind and p["uid"] == uid), None)
    if found is None:
        raise CredentialError(_("That place no longer exists."))
    if found["origin"] != "web":
        raise CredentialError(_("«%(name)s» is set in config.json or the environment.", name=found["label"]))
    return found


def link(cfg: dict, kind: str, uid: str, cred_uid: str) -> dict:
    """El sitio ``kind``/``uid`` (una ubicación, un directorio LDAP, el correo SMTP) pasa a entrar con la credencial
    ``cred_uid``: lo escrito en él se borra. Devuelve lo que hay que guardar (``save_partial``)."""
    cred = find(cfg, cred_uid)
    place = _place(cfg, kind, uid)
    if cred is None:
        raise CredentialError(_("The credential %(uid)s does not exist.", uid=cred_uid))
    if cred["kind"] not in place["accepts"]:
        raise CredentialError(_("«%(name)s» cannot use this type of credential.", name=place["label"]))
    if not fits(place, cred):
        raise CredentialError(_("«%(name)s» is another application: its client ID is not the one of the credential.",
                                name=place["label"]))
    if kind == "location":
        locs = _locations(cfg)
        loc = next(x for x in locs if x["uid"] == uid)
        _blank_fields(loc)
        loc["credential"] = cred_uid
        return {"storage": {"locations": locs}}
    if kind == "ldap":
        items = _ldap(cfg)
        item = next(x for x in items if x["uid"] == uid)
        # El DN escrito se queda si no es el usuario de la credencial (el directorio puede quererlo de otra forma)
        if (item.get("bind_dn") or "").strip().lower() == (cred.get("username") or "").strip().lower():
            item["bind_dn"] = ""
        item["bind_password"], item["bind_credential"] = "", cred_uid
        return {"auth": {"ldap": {"providers": items}}}
    if kind == "oidc":
        items = [copy.deepcopy(i) for i in ((cfg.get("auth") or {}).get("oidc") or {}).get("providers") or []]
        item = next(x for x in items if x["uid"] == uid)
        item["client_credential"], item["client_secret"] = cred_uid, ""
        item["client_id"] = item.get("client_id") or cred["client_id"]
        return {"auth": {"oidc": {"providers": items}}}
    if kind == "m365":
        mail = (cfg.get("notifications") or {}).get("email") or {}
        return {"notifications": {"email": {"graph_credential": cred_uid, "graph_client_secret": "",
                                            "graph_client_id": mail.get("graph_client_id") or cred["client_id"]}}}
    return {"notifications": {"email": {"credential": cred_uid, "username": "", "password": ""}}}


def from_use(cfg: dict, kind: str, uid: str, by: str, label: str = "") -> tuple[dict, dict]:
    """*Guardarla como credencial*: una nueva con lo escrito en el sitio ``kind``/``uid``, que pasa a usarla.
    Devuelve (lo que hay que guardar, la nueva)."""
    place = _place(cfg, kind, uid)
    if place["credential"]:
        raise CredentialError(_("It already uses a saved credential."))
    for key in place["accepts"]:
        spec = kinds.kind(key)
        values = {n: str(place["values"].get(n) or "") for n in spec.names}
        if all(values[f.name] for f in spec.fields if f.required) and \
                (not spec.any_of or any(values[n] for n in spec.any_of)):
            break
    else:
        raise CredentialError(_("It has no user and secret written to save."))
    others = [c.get("label") or "" for c in (cfg.get("security") or {}).get("credentials") or []]
    name = label.strip() or _("Credential of %(name)s", name=place["label"])
    if name.lower() in {o.lower() for o in others}:
        name = named.copy_label(name, others)
    cred = {**kinds.blank(key), **values, "label": name, "uid": str(uuid.uuid4()), "changed_at": now_iso(),
            "changed_by": by}
    new_items = [*items(cfg), cred]
    # (en LDAP, el DN escrito pasa a ser el usuario de la credencial: link lo deja vacío)
    partial = link({**cfg, "security": {**cfg["security"], "credentials": new_items}}, kind, uid, cred["uid"])
    return {**partial, "security": {"credentials": new_items}}, cred


def place_secret(cfg: dict, cred_uid: str, fields: dict, *, secret_key: str, expires_key: str, client_key: str,
                 link_key: str, by: str) -> tuple[dict, dict]:
    """Dónde va un secreto que acaba de crear Entra ID (renovar, reparar, registrar) para un sitio que puede usar una
    credencial de aplicación (``cred_uid``, la que elige ahora): ``fields`` son los campos del sitio que se iban a
    guardar (``secret_key``, ``expires_key`` y, al registrar, ``client_key``). Devuelve ``(campos del sitio, lo demás
    que guardar)``:

    - sin credencial, o sin secreto en ``fields``: tal cual;
    - una aplicación nueva (otro ID de cliente): el sitio deja la credencial y guarda el suyo;
    - la misma aplicación: el secreto va a la credencial (con su caducidad como «cambiarla antes del») y, con él,
      a todos los que la usan; el sitio no guarda ninguno."""
    cred = find(cfg, cred_uid) if cred_uid else None
    if cred is None or secret_key not in fields:
        return fields, {}
    new_client = str(fields.get(client_key) or "").strip().lower()
    if new_client and new_client != cred["client_id"].strip().lower():
        return {**fields, link_key: ""}, {}
    out = []
    for c in items(cfg):
        if c["uid"] == cred["uid"]:
            c["client_secret"] = fields[secret_key]
            c["changed_at"], c["changed_by"] = now_iso(), by
            if fields.get(expires_key):
                c["rotate_by"] = str(fields[expires_key])[:10]
        out.append(c)
    return {**fields, secret_key: ""}, {"security": {"credentials": out}}
