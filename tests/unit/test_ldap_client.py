"""El cliente LDAP (providers/ldap/client.py) en lo que no necesita un directorio: los servidores, los motivos de Active
Directory, el escapado de los filtros, el cursor de las listas por páginas y los identificadores."""
import uuid

import pytest

pytest.importorskip("ldap3")

from storageweb.providers.ldap import client, method  # noqa: E402


def test_servers():
    item = {"server": "dc1.contoso.local, ldap://dc2:3268 ldaps://dc3", "security": "starttls", "port": 0}
    assert client.servers(item) == [("dc1.contoso.local", 389, False), ("dc2", 3268, False), ("dc3", 636, True)]
    assert client.servers({"server": "ldap.example.com", "security": "tls", "port": 0}) == [
        ("ldap.example.com", 636, True)]
    assert client.servers({"server": "ldap.example.com", "security": "none", "port": 10389}) == [
        ("ldap.example.com", 10389, False)]
    assert client.servers({"server": ""}) == []


@pytest.mark.parametrize("message, reason", [
    ("80090308: LdapErr: DSID-0C09044E, comment: AcceptSecurityContext error, data 52e, v4563", "bad_password"),
    ("80090308: LdapErr: DSID-0C09044E, comment: AcceptSecurityContext error, data 533, v4563", "disabled_in_directory"),
    ("… data 532, v4563", "password_expired"),
    ("… data 773, v4563", "password_expired"),
    ("… data 775, v4563", "locked"),
    ("… data 701, v4563", "disabled_in_directory"),
    ("… data 530, v4563", "not_permitted"),
    ("invalidCredentials", "bad_password"),
    ("", "bad_password"),
])
def test_reasons_of_active_directory(message, reason):
    assert client._reason({"message": message}) == reason


def test_filters_are_escaped():
    """Lo que escribe la persona va escapado: no puede cambiar el filtro (``*``, paréntesis, ``\\``)."""
    assert client.escape("ana*)(uid=*") == "ana\\2a\\29\\28uid=\\2a"
    guid = "0f6c8d2e-1a2b-4c3d-8e9f-0a1b2c3d4e5f"
    found = client.id_filter("objectGUID", guid)
    assert found.startswith("(objectGUID=\\") and guid not in found          # en bytes (little-endian), escapados
    assert client.id_filter("objectGUID", "no-es-un-guid") == "(objectGUID=\\00)"
    assert client.id_filter("entryUUID", "a*b") == "(entryUUID=a\\2ab)"


def test_an_empty_password_is_never_sent(monkeypatch):
    """En LDAP, un enlace con contraseña vacía «vale» como anónimo: nunca se intenta."""
    called = []
    monkeypatch.setattr(client, "FACTORY", lambda *a: called.append(a))
    with pytest.raises(client.BindRefused):
        client.bind({"server": "x"}, "uid=ana,dc=x", "")
    assert client.authenticate({"server": "x"}, "ana", "").reason == "bad_password"
    assert called == []


def test_the_cursor_comes_from_the_browser():
    assert client.decode_cursor("MDIwNTk2") == b"020596"
    for bad in ("../../etc", "a" * 3000, "a b", "a+b/"):
        with pytest.raises(ValueError):
            client.decode_cursor(bad)


def test_identifiers_and_names():
    raw = uuid.UUID("0f6c8d2e-1a2b-4c3d-8e9f-0a1b2c3d4e5f").bytes_le
    entry = client.DirectoryEntry("CN=Ana García,OU=Personas,DC=contoso,DC=local",
                                  {"objectguid": [raw], "samaccountname": [b"ana"], "useraccountcontrol": [b"514"]})
    assert entry.first("objectGUID") == "0f6c8d2e-1a2b-4c3d-8e9f-0a1b2c3d4e5f"
    assert client.entry_id({"id_attribute": "objectGUID"}, entry) == "0f6c8d2e-1a2b-4c3d-8e9f-0a1b2c3d4e5f"
    assert client.entry_id({"id_attribute": ""}, entry) == entry.dn.lower()     # sin atributo: su DN
    assert not client.enabled(entry)                                            # 514 = 512 + 2 (desactivada)
    assert client.rdn_value("CN=Ventas\\, Madrid,OU=Grupos,DC=contoso,DC=local") == "Ventas, Madrid"


def test_validation():
    from storageweb.settings.errors import ConfigError
    uid = "6e4e836f-340e-4c66-b29f-c55f007bcc41"
    section = {"providers": [method.new_item(uid=uid, preset="ad", allowed_groups=["Sistemas"],
                                             role_mappings={"Domain Admins": "admin"})]}
    method._validate(section, {})
    item = section["providers"][0]
    assert item["allowed_groups"] == ["sistemas"] and item["role_mappings"] == {"domain admins": "admin"}
    for bad in ({"user_filter": "(uid=ana)"}, {"user_filter": "uid={username}"}, {"security": "ldaps"},
                {"enabled": True, "server": ""}, {"uid": "contoso"}):
        with pytest.raises(ConfigError):
            method._validate({"providers": [method.new_item(**{"uid": uid, **bad})]}, {})
