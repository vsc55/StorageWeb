"""Hablar con un directorio LDAP o Active Directory (``ldap3``, el extra opcional ``[ldap]``): enlazar con la cuenta de
servicio y con la de la persona, buscarla, leer sus grupos (también los anidados), buscar y listar personas y grupos
para importarlos y comprobar la conexión.

``section`` es el elemento de ``auth.ldap.providers`` (sus campos, ``method.ITEM``). Cada operación abre su conexión y la
cierra: el directorio no guarda estado de StorageWeb. El único punto de entrada a la red es :data:`FACTORY` (la
conexión sin enlazar): los tests ponen ahí una de ``ldap3`` en modo simulado (``MOCK_SYNC``).

Seguridad: una contraseña vacía nunca se envía (en LDAP un enlace sin contraseña «vale» como anónimo); todo lo que va
en un filtro se escapa (``escape_filter_chars``); con LDAPS o StartTLS el certificado del servidor se comprueba (salvo
que se apague a propósito)."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import importlib.util
import re
import ssl
import time
import uuid

from ...settings.errors import UserError

AD_IN_CHAIN = "1.2.840.113556.1.4.1941"     # Active Directory: «miembro, también a través de otros grupos»
PAGED = "1.2.840.113556.1.4.319"            # el control de resultados por páginas (RFC 2696)
MAX_DEPTH = 5                               # grupos de grupos: hasta cuántos niveles se suben
MAX_GROUPS = 500                            # los grupos de una persona: como mucho (lo demás se ignora)
MAX_COOKIE = 2048                           # el cursor de una lista por páginas (viene del navegador)
MAX_CHECKED = 1000                          # Probar conexión: cuenta personas y grupos hasta aquí (solo sus DN)

# Los códigos de Active Directory en el mensaje de un enlace que no vale («… data 533, …»): por qué
AD_CODES = {"525": "no_user", "52e": "bad_password", "530": "not_permitted", "531": "not_permitted",
            "532": "password_expired", "533": "disabled_in_directory", "701": "disabled_in_directory",
            "773": "password_expired", "775": "locked"}


class LDAPUnavailable(UserError):
    """No se pudo hablar con el directorio: ``code`` ``unreachable`` (red, TLS), ``service_bind`` (la cuenta de
    servicio no vale) o ``search`` (la búsqueda falló); ``message``, lo que dijo, o el código si no dijo nada."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class BindRefused(Exception):
    """El directorio no aceptó las credenciales: ``reason`` (``bad_password``, ``no_user``, ``disabled_in_directory``,
    ``password_expired``, ``locked``, ``not_permitted``)."""

    def __init__(self, reason: str, message: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.message = message


def unavailable() -> str | None:
    """``None`` si ``ldap3`` está instalado; si no, por qué no. Sin importarlo: lo pregunta la página de Inicio de
    sesión al pintarse, e importarlo tarda ~0,4 s (se importa al usarlo)."""
    return None if importlib.util.find_spec("ldap3") is not None else "ldap3 is not installed"


# --------------------------------------------------------------------------- la conexión

def servers(section: dict) -> list[tuple[str, int, bool]]:
    """Los servidores de ``section["server"]`` (uno o varios, separados por espacios o comas; el primero que responda):
    ``(nombre, puerto, con TLS)``. Cada uno puede ser ``nombre``, ``nombre:puerto`` o ``ldap(s)://nombre[:puerto]``."""
    out = []
    for raw in re.split(r"[\s,;]+", str(section.get("server") or "").strip()):
        if not raw:
            continue
        use_ssl = section.get("security") == "tls"
        found = re.match(r"^(ldaps?)://", raw, re.IGNORECASE)
        if found:
            use_ssl = found.group(1).lower() == "ldaps"
            raw = raw[found.end():]
        raw = raw.rstrip("/")
        host, _sep, port = raw.rpartition(":") if raw.count(":") == 1 else (raw, "", "")
        try:
            number = int(port) if port else int(section.get("port") or 0)
        except ValueError:
            number = 0
        out.append((host, number or (636 if use_ssl else 389), use_ssl))
    return out


def _tls(section: dict):
    import ldap3  # noqa: PLC0415
    verify = section.get("tls_verify", True)
    return ldap3.Tls(validate=ssl.CERT_REQUIRED if verify else ssl.CERT_NONE,
                     ca_certs_data=(section.get("ca_cert") or "").strip() or None)


def connection(section: dict, bind_name: str | None, password: str | None):
    """La conexión (sin abrir ni enlazar) con el directorio de ``section``, como ``bind_name``/``password`` (``None``:
    anónima). Solo lectura, sin seguir referencias (no lleva la contraseña a otro servidor)."""
    import ldap3  # noqa: PLC0415
    timeout = int(section.get("timeout_seconds") or 10)
    tls = _tls(section) if section.get("security") in ("tls", "starttls") else None
    found = [ldap3.Server(host, port=port, use_ssl=use_ssl, tls=tls, get_info=ldap3.NONE, connect_timeout=timeout)
             for host, port, use_ssl in servers(section)]
    if not found:
        raise LDAPUnavailable("unreachable", "no server")
    target = found[0] if len(found) == 1 else ldap3.ServerPool(found, ldap3.FIRST, active=1, exhaust=True)
    return ldap3.Connection(target, user=bind_name, password=password,
                            authentication=ldap3.SIMPLE if bind_name else ldap3.ANONYMOUS, read_only=True,
                            raise_exceptions=False, auto_referrals=False, receive_timeout=timeout)


# El punto de entrada a la red (los tests ponen aquí una conexión simulada de ldap3)
FACTORY = connection


def _reason(result: dict | None) -> str:
    message = str((result or {}).get("message") or "")
    found = re.search(r"data ([0-9a-f]{3})", message, re.IGNORECASE)
    if found and found.group(1).lower() in AD_CODES:
        return AD_CODES[found.group(1).lower()]
    return "bad_password"


def bind(section: dict, bind_name: str | None, password: str | None):
    """Una conexión abierta y enlazada como ``bind_name`` (``None``: anónima). :class:`LDAPUnavailable` si no se llega;
    :class:`BindRefused` si las credenciales no valen (nunca se manda una contraseña vacía)."""
    from ldap3.core.exceptions import LDAPException  # noqa: PLC0415
    if bind_name and not password:
        raise BindRefused("bad_password", "empty password")
    try:
        conn = FACTORY(section, bind_name, password)
        conn.open()
        if section.get("security") == "starttls" and not conn.start_tls():
            raise LDAPUnavailable("unreachable", str((conn.result or {}).get("description") or "StartTLS"))
        ok = conn.bind()
    except LDAPException as exc:
        raise LDAPUnavailable("unreachable", str(exc)[:300]) from exc
    if not ok:
        result = conn.result or {}
        close(conn)
        raise BindRefused(_reason(result), str(result.get("message") or result.get("description") or ""))
    return conn


def service(section: dict):
    """Enlazado con la cuenta de servicio (``bind_dn``/``bind_password``; vacía, anónima): para buscar. Que no valga
    no es culpa de quien entra: :class:`LDAPUnavailable` (``service_bind``)."""
    try:
        return bind(section, section.get("bind_dn") or None, section.get("bind_password") or None)
    except BindRefused as exc:
        raise LDAPUnavailable("service_bind", exc.message or exc.reason) from exc


def close(conn) -> None:
    try:
        conn.unbind()
    except Exception:  # noqa: BLE001 (cerrar nunca falla hacia fuera)
        pass


# --------------------------------------------------------------------------- lo que hay en el directorio

@dataclass
class DirectoryEntry:
    """Una entrada del directorio: su DN y sus atributos (nombre en minúsculas → valores en bytes)."""
    dn: str
    attrs: dict

    def raw(self, name: str) -> list:
        return list(self.attrs.get(str(name or "").lower()) or [])

    def values(self, name: str) -> list[str]:
        out = []
        for value in self.raw(name):
            if isinstance(value, bytes):
                if str(name).lower() == "objectguid" and len(value) == 16:
                    out.append(str(uuid.UUID(bytes_le=value)))
                    continue
                try:
                    value = value.decode("utf-8")
                except UnicodeDecodeError:
                    value = value.hex()
            out.append(str(value))
        return out

    def first(self, name: str) -> str:
        found = self.values(name)
        return found[0].strip() if found else ""


def _entries(conn) -> list[DirectoryEntry]:
    found = []
    for item in conn.response or []:
        if item.get("type") != "searchResEntry":
            continue
        raw = item.get("raw_attributes") or {}
        attrs = {str(k).lower(): [v if isinstance(v, bytes) else str(v).encode() for v in (vs if isinstance(vs, list)
                                                                                         else [vs])]
                 for k, vs in raw.items()}
        found.append(DirectoryEntry(str(item.get("dn") or ""), attrs))
    return found


def search(conn, base: str, flt: str, attrs: list[str], *, scope: str = "SUBTREE", limit: int = 0) -> list[DirectoryEntry]:
    """Las entradas de ``base`` que cumplen ``flt`` (ya escapado), con ``attrs``. :class:`LDAPUnavailable` si falla."""
    import ldap3  # noqa: PLC0415
    from ldap3.core.exceptions import LDAPException  # noqa: PLC0415
    try:
        conn.search(base, flt, search_scope=getattr(ldap3, scope), attributes=attrs or [ldap3.NO_ATTRIBUTES],
                    size_limit=limit)
    except LDAPException as exc:
        raise LDAPUnavailable("search", str(exc)[:300]) from exc
    result = conn.result or {}
    if result.get("result") not in (0, 4, 32, None):     # 4: hay más del límite; 32: la base no existe → nada
        raise LDAPUnavailable("search", str(result.get("description") or result.get("message") or ""))
    return _entries(conn)


def search_page(conn, base: str, flt: str, attrs: list[str], page_size: int,
                cursor: str = "") -> tuple[list[DirectoryEntry], str]:
    """Una página de una búsqueda (el control de páginas, RFC 2696): sus entradas y el cursor de la siguiente
    (``""``: no hay más). ``cursor`` viene del navegador: se comprueba que es lo que dio la página anterior."""
    import ldap3  # noqa: PLC0415
    from ldap3.core.exceptions import LDAPException  # noqa: PLC0415
    cookie = decode_cursor(cursor) if cursor else None
    try:
        conn.search(base, flt, search_scope=ldap3.SUBTREE, attributes=attrs, paged_size=max(1, min(page_size, 500)),
                    paged_cookie=cookie)
    except LDAPException as exc:
        raise LDAPUnavailable("search", str(exc)[:300]) from exc
    found = _entries(conn)
    control = ((conn.result or {}).get("controls") or {}).get(PAGED) or {}
    following = ((control.get("value") or {}).get("cookie")) or b""
    return found, (base64.urlsafe_b64encode(following).decode().rstrip("=") if following else "")


def decode_cursor(cursor: str) -> bytes:
    """El cursor de una lista por páginas, de vuelta a lo que dio el directorio. ``ValueError`` si no lo es."""
    text = str(cursor or "")
    if len(text) > MAX_COOKIE or not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        raise ValueError("bad cursor")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("bad cursor") from exc


def escape(text: str) -> str:
    from ldap3.utils.conv import escape_filter_chars  # noqa: PLC0415
    return escape_filter_chars(str(text))


def id_filter(id_attribute: str, value: str) -> str:
    """El filtro de la entrada cuyo identificador (``id_attribute``) es ``value``: un objectGUID de Active Directory
    va en bytes (escapados); los demás, como texto."""
    from ldap3.utils.conv import escape_bytes  # noqa: PLC0415
    if id_attribute.lower() == "objectguid":
        try:
            return f"(objectGUID={escape_bytes(uuid.UUID(value).bytes_le)})"
        except ValueError:
            return "(objectGUID=\\00)"               # no es un GUID: no hay nadie
    return f"({id_attribute}={escape(value)})"


def entry_id(section: dict, entry: DirectoryEntry) -> str:
    """El identificador de una entrada (el que la une a su cuenta aunque cambie de nombre o de sitio): el de
    ``id_attribute`` o, si no lo tiene, su DN."""
    return entry.first(section.get("id_attribute") or "") or entry.dn.lower()


def _unescape(value: str) -> str:
    r"""Un valor de un DN sin sus escapes (RFC 4514: ``\,`` y ``\2C`` son una coma; ``\xx`` seguidos, en UTF-8)."""
    out, raw = [], bytearray()
    i = 0
    while i < len(value):
        pair = value[i + 1:i + 3]
        if value[i] == "\\" and re.fullmatch(r"[0-9a-fA-F]{2}", pair):
            raw.append(int(pair, 16))
            i += 3
            continue
        if raw:
            out.append(raw.decode("utf-8", errors="replace"))
            raw = bytearray()
        if value[i] == "\\" and i + 1 < len(value):
            out.append(value[i + 1])
            i += 2
            continue
        out.append(value[i])
        i += 1
    if raw:
        out.append(raw.decode("utf-8", errors="replace"))
    return "".join(out)


def rdn_value(dn: str) -> str:
    r"""El valor del primer componente de un DN, sin escapes (``CN=Ventas\, Madrid,OU=Grupos,…`` → ``Ventas,
    Madrid``)."""
    try:
        from ldap3.utils.dn import parse_dn  # noqa: PLC0415
        parts = parse_dn(dn, escape=False)
        return _unescape(str(parts[0][1])) if parts else dn
    except Exception:  # noqa: BLE001 (un DN raro: lo de antes de la primera coma)
        return dn.split(",", 1)[0].partition("=")[2] or dn


def user_attrs(section: dict) -> list[str]:
    """Los atributos que se leen de una persona."""
    names = [section.get("username_attribute"), section.get("name_attribute"), section.get("email_attribute"),
             section.get("id_attribute"), "memberOf", "userAccountControl", "nsAccountLock", "pwdAccountLockedTime",
             "title", "department"]
    return list(dict.fromkeys(n for n in names if n))


def enabled(entry: DirectoryEntry) -> bool:
    """Si la cuenta está activa en el directorio: Active Directory (``userAccountControl``, el bit 2), FreeIPA
    (``nsAccountLock``) u OpenLDAP con bloqueo de contraseñas (``pwdAccountLockedTime``)."""
    try:
        if int(entry.first("userAccountControl") or 0) & 2:
            return False
    except ValueError:
        pass
    if entry.first("nsAccountLock").upper() == "TRUE":
        return False
    return not entry.first("pwdAccountLockedTime")


def find_user(conn, section: dict, username: str) -> DirectoryEntry | None:
    """La persona que entra como ``username`` (el filtro ``user_filter``, con él escapado); ``None`` si no hay ninguna
    o hay más de una."""
    flt = str(section.get("user_filter") or "").replace("{username}", escape(username))
    found = search(conn, section.get("base_dn") or "", flt, user_attrs(section), limit=2)
    return found[0] if len(found) == 1 else None


def find_by_id(conn, section: dict, external_id: str) -> DirectoryEntry | None:
    """Una persona por su identificador (el que guarda su cuenta)."""
    id_attr = section.get("id_attribute") or ""
    if not id_attr or "=" in external_id:           # sin atributo de identificador, es su DN
        found = search(conn, external_id, "(objectClass=*)", user_attrs(section), scope="BASE")
    else:
        found = search(conn, section.get("base_dn") or "", id_filter(id_attr, external_id), user_attrs(section), limit=2)
    return found[0] if len(found) == 1 else None


def _group_base(section: dict) -> str:
    return section.get("group_base_dn") or section.get("base_dn") or ""


def _names(section: dict, entries: list[DirectoryEntry]) -> list[str]:
    attr = section.get("group_name_attribute") or "cn"
    return [(e.first(attr) or rdn_value(e.dn)).lower() for e in entries]


def groups(conn, section: dict, entry: DirectoryEntry, username: str) -> list[str]:
    """Los grupos de una persona (sus nombres, en minúsculas: ``role_mappings`` y ``allowed_groups`` los comparan
    así), según ``groups``: ``memberof`` (el atributo memberOf de su entrada) o ``search`` (buscar los grupos que la
    tienen como miembro). Con ``nested_groups``, también los grupos de sus grupos: Active Directory lo resuelve él
    (la regla LDAP_MATCHING_RULE_IN_CHAIN); los demás, subiendo nivel a nivel."""
    flt = section.get("group_filter") or "(objectClass=*)"
    nested = bool(section.get("nested_groups"))
    if section.get("group_mode") == "search":
        who = f"(|(member={escape(entry.dn)})(uniqueMember={escape(entry.dn)})(memberUid={escape(username)}))"
        found = search(conn, _group_base(section), f"(&{flt}{who})", [section.get("group_name_attribute") or "cn"],
                       limit=MAX_GROUPS)
        names, seen, level = _names(section, found), {e.dn.lower() for e in found}, found
        for _depth in range(MAX_DEPTH if nested else 0):
            if not level:
                break
            who = "".join(f"(member={escape(e.dn)})(uniqueMember={escape(e.dn)})" for e in level[:50])
            level = [e for e in search(conn, _group_base(section), f"(&{flt}(|{who}))",
                                       [section.get("group_name_attribute") or "cn"], limit=MAX_GROUPS)
                     if e.dn.lower() not in seen]
            seen.update(e.dn.lower() for e in level)
            names += _names(section, level)
        return sorted(set(names))[:MAX_GROUPS]
    # memberOf
    if nested and (section.get("id_attribute") or "").lower() == "objectguid":
        # Active Directory: todos de una vez (el servidor sube por los grupos de grupos)
        try:
            found = search(conn, _group_base(section), f"(&{flt}(member:{AD_IN_CHAIN}:={escape(entry.dn)}))",
                           [section.get("group_name_attribute") or "cn"], limit=MAX_GROUPS)
            if found:
                return sorted(set(_names(section, found)))[:MAX_GROUPS]
        except LDAPUnavailable:
            pass                                    # sin esa regla: nivel a nivel, como los demás
    dns = entry.values("memberOf")
    names = [rdn_value(d).lower() for d in dns]
    seen = {d.lower() for d in dns}
    level = dns
    for _depth in range(MAX_DEPTH if nested else 0):
        following = []
        for dn in level[:50]:
            for parent in search(conn, dn, "(objectClass=*)", ["memberOf"], scope="BASE"):
                following += [d for d in parent.values("memberOf") if d.lower() not in seen]
        seen.update(d.lower() for d in following)
        names += [rdn_value(d).lower() for d in following]
        level = following
        if not level:
            break
    return sorted(set(names))[:MAX_GROUPS]


# --------------------------------------------------------------------------- entrar

@dataclass
class Found:
    """Lo que dice el directorio de quien entra: ``entry`` (su entrada), ``groups`` y ``reason`` si no vale."""
    ok: bool
    reason: str = ""
    entry: DirectoryEntry | None = None
    groups: list | None = None
    message: str = ""


def authenticate(section: dict, username: str, password: str) -> Found:
    """Comprueba ``username``/``password`` contra el directorio: busca a la persona (con la cuenta de servicio, o
    enlazando primero como ella con ``user_bind``), enlaza como ella con su contraseña y lee sus grupos. Nunca lanza
    por las credenciales: ``Found(ok=False, reason=…)``; :class:`LDAPUnavailable` si no se puede hablar con él."""
    if not password:
        return Found(False, "bad_password")
    template = str(section.get("user_bind") or "")
    if not section.get("bind_dn") and template:
        # Sin cuenta de servicio: se enlaza como la persona y se busca a sí misma
        try:
            conn = bind(section, template.replace("{username}", username), password)
        except BindRefused as exc:
            return Found(False, exc.reason, message=exc.message)
        try:
            entry = find_user(conn, section, username)
            if entry is None:
                return Found(False, "no_user")
            return Found(True, entry=entry, groups=groups(conn, section, entry, username))
        finally:
            close(conn)
    conn = service(section)
    try:
        entry = find_user(conn, section, username)
        if entry is None:
            return Found(False, "no_user")
        try:
            close(bind(section, entry.dn, password))
        except BindRefused as exc:
            return Found(False, exc.reason, entry=entry, message=exc.message)
        return Found(True, entry=entry, groups=groups(conn, section, entry, username))
    finally:
        close(conn)


# --------------------------------------------------------------------------- comprobar la conexión

def check(section: dict) -> list[dict]:
    """*Probar conexión*: llegar al servidor (y su TLS), enlazar con la cuenta de servicio, buscar en la base y en la
    de los grupos. Sin iniciar sesión nadie. ``[{key, ok, message}]``: con ``connect``, el servidor que respondió y
    cuánto tardó (``host``, ``ms``); con ``users`` y ``groups``, cuántos encuentra (``count``, hasta
    :data:`MAX_CHECKED`: ``has_more`` si hay más); si falla, lo que dijo el directorio."""
    out = []
    started = time.monotonic()
    try:
        conn = service(section)
    except LDAPUnavailable as exc:
        return [{"key": "connect" if exc.code == "unreachable" else "bind", "ok": False, "message": exc.message}]
    try:
        server = getattr(conn, "server", None)
        out.append({"key": "connect", "ok": True, "message": "", "host": str(getattr(server, "host", "") or ""),
                    "ssl": bool(getattr(server, "ssl", False)), "ms": int((time.monotonic() - started) * 1000)})
        out.append({"key": "bind", "ok": True, "message": section.get("bind_dn") or ""})
        people_filter = str(section.get("user_filter") or "").replace("{username}", "*")
        for key, base, flt in (("users", section.get("base_dn") or "", people_filter),
                               ("groups", _group_base(section), section.get("group_filter") or "(objectClass=*)")):
            try:
                found = search(conn, base, flt, [], limit=MAX_CHECKED)
                out.append({"key": key, "ok": bool(found), "message": "", "count": len(found),
                            "has_more": len(found) >= MAX_CHECKED})
            except LDAPUnavailable as exc:
                out.append({"key": key, "ok": False, "message": exc.message})
    finally:
        close(conn)
    return out
