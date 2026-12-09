"""Un directorio LDAP simulado para los tests (``ldap3`` en modo ``MOCK_SYNC``: las entradas, en memoria): se pone en
``providers.ldap.client.FACTORY`` y cada conexión que abre StorageWeb habla con él. :func:`directory` crea uno con unas
personas y unos grupos de ejemplo (una OpenLDAP: ``uid``, ``entryUUID``, grupos por búsqueda o por ``memberOf``)."""
from __future__ import annotations

import uuid

from ldap3 import MOCK_SYNC, Connection, Server

from storageweb.providers.ldap import client

BASE = "dc=example,dc=com"
PEOPLE = f"ou=people,{BASE}"
GROUPS = f"ou=groups,{BASE}"
SERVICE = f"cn=storageweb,{BASE}"
SERVICE_PASSWORD = "Clave-Del-Servicio-42"


class Directory:
    """El directorio simulado: ``add_person`` y ``add_group``; ``install(monkeypatch)`` lo pone como el de StorageWeb.
    ``down = True``: no responde (la red)."""

    def __init__(self):
        self.server = Server("fake-ldap")
        self.down = False
        self.connections = 0
        self._factory = Connection(self.server, user=SERVICE, password=SERVICE_PASSWORD, client_strategy=MOCK_SYNC)
        self._add(SERVICE, {"objectClass": ["person"], "cn": "storageweb", "userPassword": SERVICE_PASSWORD})

    def _add(self, dn: str, attrs: dict) -> None:
        self._factory.strategy.add_entry(dn, attrs)

    def add_person(self, uid: str, password: str = "secreto", *, name: str = "", mail: str = "", groups=(),
                   locked: bool = False, extra: dict | None = None) -> str:
        dn = f"uid={uid},{PEOPLE}"
        attrs = {"objectClass": ["person", "inetOrgPerson"], "uid": uid, "cn": name or uid,
                 "mail": mail or f"{uid}@example.com", "userPassword": password,
                 "entryUUID": str(uuid.uuid5(uuid.NAMESPACE_DNS, uid)),
                 "memberOf": [f"cn={g},{GROUPS}" for g in groups], **(extra or {})}
        if not attrs["memberOf"]:
            attrs.pop("memberOf")
        if locked:
            attrs["pwdAccountLockedTime"] = "000001010000Z"
        self._add(dn, attrs)
        return dn

    def add_group(self, name: str, members=(), parent: str = "") -> str:
        dn = f"cn={name},{GROUPS}"
        attrs = {"objectClass": ["groupOfNames"], "cn": name,
                 "member": [m if "=" in m else f"uid={m},{PEOPLE}" for m in members] or [SERVICE]}
        if parent:
            attrs["memberOf"] = [f"cn={parent},{GROUPS}"]
        self._add(dn, attrs)
        return dn

    def factory(self, item, user, password):
        if self.down:
            from ldap3.core.exceptions import LDAPSocketOpenError
            raise LDAPSocketOpenError("the server does not answer")
        self.connections += 1
        return Connection(self.server, user=user, password=password, client_strategy=MOCK_SYNC)

    def install(self, monkeypatch) -> "Directory":
        monkeypatch.setattr(client, "FACTORY", self.factory)
        return self


def item(uid: str, **values) -> dict:
    """Un directorio de ``auth.ldap.providers`` que apunta al simulado (OpenLDAP, sin cifrar: el simulado no tiene
    TLS), encendido."""
    from storageweb.providers.ldap import method
    return method.new_item(**{"uid": uid, "label": "Directorio", "preset": "openldap", "enabled": True,
                              "server": "fake-ldap", "security": "none", "base_dn": BASE, "bind_dn": SERVICE,
                              "bind_password": SERVICE_PASSWORD, "group_base_dn": GROUPS, **values})


def directory(monkeypatch) -> Directory:
    """Uno con personas y grupos de ejemplo: ana (sistemas, que está dentro de oficina), luis (ventas), bloqueado
    (bloqueado en el directorio)."""
    found = Directory()
    # «sistemas» está dentro de «oficina» (grupos de grupos): como miembro y en su memberOf
    sistemas = found.add_group("sistemas", members=["ana"], parent="oficina")
    found.add_group("oficina", members=[sistemas])
    found.add_group("ventas", members=["luis"])
    found.add_person("ana", name="Ana García", groups=["sistemas"])
    found.add_person("luis", name="Luis Martín", groups=["ventas"])
    found.add_person("bloqueado", locked=True)
    return found.install(monkeypatch)
