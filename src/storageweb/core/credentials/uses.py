"""Quién usa cada credencial y los secretos escritos a mano que se repiten: los que ya tiene una credencial (se pueden
enlazar) y los que están en varios sitios sin pasar por el almacén.

Cinco clases de sitio (``kind``): una ubicación externa (``location``, por su uid; acepta los tipos de credencial de
su esquema), la cuenta de servicio de un directorio LDAP (``ldap``, por el uid del directorio: usuario y contraseña), el
correo SMTP de las notificaciones (``smtp``, uno solo: usuario y contraseña), un proveedor OAuth2 / OIDC o Microsoft
Entra ID (``oidc``, por su uid: secreto de aplicación) y el correo por Microsoft 365 con su aplicación (``m365``, uno
solo: secreto de aplicación). De una credencial de aplicación solo se toma el secreto: el ID de cliente es el del
sitio, y tiene que ser el mismo. Cada sitio es un diccionario ``{kind,
uid, key, label, type, where, origin}`` (``key`` = ``kind:uid``, el de su última prueba)."""
from __future__ import annotations

from ...i18n import _
from ...settings import credentials as kinds
from ...settings import location_types
from .. import backends

SMTP = "smtp"                       # el uid del único sitio SMTP
M365 = "m365"                       # el del correo por Microsoft 365


def find(cfg: dict, uid: str) -> dict | None:
    """La credencial ``uid`` de los ajustes efectivos (con sus secretos en claro: nunca a una plantilla)."""
    return kinds.find((cfg.get("security") or {}).get("credentials"), uid)


def _schema(loc: dict):
    return location_types.get(loc.get("type", ""))


def _where(loc: dict) -> str:
    try:
        return backends.address(loc, "")
    except backends.BackendError:
        return ""


def _ldap_items(cfg: dict) -> list[dict]:
    return [i for i in ((cfg.get("auth") or {}).get("ldap") or {}).get("providers") or [] if isinstance(i, dict)]


def _mail(cfg: dict) -> dict:
    return ((cfg.get("notifications") or {}).get("email") or {})


def places(cfg: dict) -> list[dict]:
    """Todos los sitios que pueden usar una credencial, cada uno con la que usa (``credential``), los tipos que acepta
    (``accepts``) y lo escrito a mano en él (``values``: ``{campo de la credencial: valor}``)."""
    out = []
    for loc in cfg["storage"].get("locations") or []:
        schema = _schema(loc)
        if schema is None or not schema.credential_kinds:
            continue
        out.append({"kind": "location", "uid": loc["uid"], "key": f"location:{loc['uid']}",
                    "label": loc.get("label") or loc["uid"], "type": schema.short_label, "where": _where(loc),
                    "origin": loc.get("origin", "web"), "credential": loc.get("credential") or "",
                    "accepts": schema.credential_kinds, "values": loc})
    for item in _ldap_items(cfg):
        out.append({"kind": "ldap", "uid": item["uid"], "key": f"ldap:{item['uid']}",
                    "label": item.get("label") or item["uid"], "type": "LDAP", "where": item.get("server") or "",
                    "origin": "web", "credential": item.get("bind_credential") or "", "accepts": ("password",),
                    "values": {"username": item.get("bind_dn") or "", "password": item.get("bind_password") or ""}})
    for item in ((cfg.get("auth") or {}).get("oidc") or {}).get("providers") or []:
        if not isinstance(item, dict):
            continue
        out.append({"kind": "oidc", "uid": item["uid"], "key": f"oidc:{item['uid']}",
                    "label": item.get("label") or item["uid"],
                    "type": "Entra ID" if item.get("preset") == "entraid" else "OIDC",
                    "where": item.get("issuer") or item.get("tenant_id") or "", "origin": "web",
                    "credential": item.get("client_credential") or "", "accepts": ("app_secret",),
                    "client_id": item.get("client_id") or "",
                    "values": {"client_id": item.get("client_id") or "", "client_secret": item.get("client_secret") or ""}})
    mail = _mail(cfg)
    if mail.get("method") == "graph" and mail.get("graph_auth", "app") == "app" and mail.get("graph_client_id"):
        out.append({"kind": "m365", "uid": M365, "key": f"m365:{M365}", "label": str(_("Email by Microsoft 365")),
                    "type": "Microsoft 365", "where": mail.get("graph_tenant_id") or "", "origin": "web",
                    "credential": mail.get("graph_credential") or "", "accepts": ("app_secret",),
                    "client_id": mail.get("graph_client_id") or "",
                    "values": {"client_id": mail.get("graph_client_id") or "",
                               "client_secret": mail.get("graph_client_secret") or ""}})
    if mail.get("method", "smtp") == "smtp" and (mail.get("host") or mail.get("credential")):
        out.append({"kind": "smtp", "uid": SMTP, "key": f"smtp:{SMTP}", "label": str(_("Email of the notifications")),
                    "type": "SMTP", "where": f"{mail.get('host')}:{mail.get('port')}" if mail.get("host") else "",
                    "origin": "web", "credential": mail.get("credential") or "", "accepts": ("password",),
                    "values": {"username": mail.get("username") or "", "password": mail.get("password") or ""}})
    return out


def _public(place: dict) -> dict:
    return {k: v for k, v in place.items() if k != "values"}


def uses(cfg: dict, uid: str) -> list[dict]:
    """Los sitios que la usan."""
    return [_public(p) for p in places(cfg) if p["credential"] == uid]


def counts(cfg: dict) -> dict[str, int]:
    """Cuántos sitios usan cada credencial: ``{uid: n}``."""
    found: dict[str, int] = {}
    for p in places(cfg):
        if p["credential"]:
            found[p["credential"]] = found.get(p["credential"], 0) + 1
    return found


def fits(place: dict, cred: dict) -> bool:
    """Si el sitio puede usar la credencial: acepta su tipo y, en una de aplicación, es de esa aplicación."""
    if cred["kind"] not in place["accepts"]:
        return False
    if cred["kind"] == "app_secret" and place.get("client_id"):
        return place["client_id"].strip().lower() == (cred.get("client_id") or "").strip().lower()
    return True


def can_link(cfg: dict, cred: dict) -> list[dict]:
    """Los sitios (de la web) que podrían usarla y no la usan: aceptan su tipo (y son de su aplicación)."""
    return [_public(p) for p in places(cfg)
            if p["origin"] == "web" and p["credential"] != cred["uid"] and fits(p, cred)]


def _values(values: dict, kind) -> tuple | None:
    """Lo escrito en un sitio para los campos del tipo ``kind`` (``None`` si le falta alguno obligatorio)."""
    out = tuple(str(values.get(name) or "") for name in kind.names)
    for spec, value in zip(kind.fields, out):
        if spec.required and not value:
            return None
    if kind.any_of and not any(values.get(n) for n in kind.any_of):
        return None
    return out


def _same_user(written: str, saved: str) -> bool:
    """El mismo usuario: igual, o el DN de LDAP de esa cuenta (``CN=storageweb,…`` para ``DOMINIO\\storageweb``)."""
    written, saved = written.strip().lower(), saved.strip().lower()
    name = saved.rsplit("\\", 1)[-1].split("@", 1)[0]
    return written == saved or (bool(name) and written.startswith(("cn=" + name + ",", "uid=" + name + ",")))


def _matches(place: dict, cred: dict) -> bool:
    kind = kinds.kind(cred["kind"])
    values = _values(place["values"], kind)
    if values is None:
        return False
    if place["kind"] not in ("ldap", "smtp"):
        return values == tuple(str(cred.get(n) or "") for n in kind.names)
    return place["values"]["password"] == cred.get("password") and \
        _same_user(place["values"]["username"], cred.get("username") or "")


def hand_written(cfg: dict) -> list[dict]:
    """Sitios con lo mismo escrito a mano que una credencial guardada: ``{credential, place}`` (*Enlazar con la
    credencial*: así cambiarla la cambia también allí)."""
    out = []
    saved = (cfg.get("security") or {}).get("credentials") or []
    for place in places(cfg):
        if place["credential"] or place["origin"] != "web":
            continue
        for cred in saved:
            if cred["kind"] in place["accepts"] and _matches(place, cred):
                out.append({"credential": cred, "place": _public(place)})
                break
    return out


def _group_of(groups: dict, key: str, values: tuple) -> list | None:
    """El grupo de ``repeated`` con lo mismo: los mismos valores; en usuario y contraseña, la misma contraseña y el
    mismo usuario (o su DN de LDAP)."""
    for (kind, seen), group in groups.items():
        if kind != key:
            continue
        if seen == values:
            return group
        if key == "password" and seen[1] == values[1] and \
                (_same_user(values[0], seen[0]) or _same_user(seen[0], values[0])):
            return group
    return None


def repeated(cfg: dict) -> list[dict]:
    """Los mismos datos escritos a mano en varios sitios que ninguna credencial tiene todavía: ``{kind, public,
    places}`` (``public``: lo que se puede enseñar, como el usuario o el id de la clave)."""
    saved = (cfg.get("security") or {}).get("credentials") or []
    groups: dict[tuple, list[dict]] = {}
    for place in places(cfg):
        if place["credential"]:
            continue
        for key in place["accepts"]:
            kind = kinds.kind(key)
            values = _values(place["values"], kind)
            if values is None:
                continue
            if any(c["kind"] == key and _matches(place, c) for c in saved):
                break
            group = _group_of(groups, key, values)
            if group is None:
                groups[(key, values)] = group = []
            group.append(_public(place))
            break
    out = []
    for (key, values), found in groups.items():
        if len(found) < 2:
            continue
        kind = kinds.kind(key)
        public = [v for name, v in zip(kind.names, values) if name in kind.public and v]
        out.append({"kind": kind, "public": public[0] if public else "", "places": found})
    return out


def offered(cfg: dict, accepts, client_id: str = "") -> list[dict]:
    """Las credenciales que puede elegir un sitio que acepta los tipos ``accepts`` (y, con ``client_id``, las de
    aplicación de esa aplicación), sin secretos: ``{uid, label, public, kind_label}`` (la lista de «Una credencial
    guardada»)."""
    out = []
    for cred in (cfg.get("security") or {}).get("credentials") or []:
        if cred["kind"] not in accepts:
            continue
        if client_id and cred["kind"] == "app_secret" and cred["client_id"].lower() != client_id.strip().lower():
            continue
        spec = kinds.kind(cred["kind"])
        public = next((cred.get(n) for n in spec.public if cred.get(n)), "")
        out.append({"uid": cred["uid"], "label": cred["label"], "public": public, "kind_label": str(spec.label)})
    return out
