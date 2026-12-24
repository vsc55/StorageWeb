"""Las plantillas de un directorio LDAP: qué se pone de serie al darlo de alta según qué es (Active Directory, OpenLDAP,
FreeIPA u otro). Lo que ponen son valores de sus campos (``method.ITEM``); después se cambian en su pestaña."""
from __future__ import annotations

from dataclasses import dataclass, field

from ...i18n import _l


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    description: object
    icon: str
    values: dict = field(default_factory=dict)      # los campos que pone (los demás, los de method.ITEM)
    server_hint: str = ""                           # cómo es su servidor
    base_hint: str = ""                             # cómo es su base de búsqueda
    bind_hint: str = ""                             # cómo es su cuenta de servicio
    help: object = ""                               # lo que hay que preparar en el directorio
    beta: bool = True                               # aún se prueba («Beta»: todo LDAP es nuevo)


PRESETS: dict[str, Preset] = {p.key: p for p in (
    Preset("ad", "Active Directory", _l("A Windows domain: its domain controllers"), "microsoft",
           values={"security": "ldaps",
                   # Se entra con el nombre de inicio de sesión (sAMAccountName) o con el UPN (juan@contoso.com)
                   "user_filter": "(&(objectCategory=person)(objectClass=user)"
                                  "(|(sAMAccountName={username})(userPrincipalName={username})))",
                   "username_attribute": "sAMAccountName", "name_attribute": "displayName",
                   "email_attribute": "mail", "id_attribute": "objectGUID",
                   "group_mode": "memberof", "nested_groups": True, "group_filter": "(objectClass=group)"},
           server_hint="dc1.contoso.local", base_hint="DC=contoso,DC=local",
           bind_hint="CN=storageweb,OU=Servicios,DC=contoso,DC=local",
           help=_l("A user of the domain with no special rights is enough as the service account (it only reads). "
                   "LDAPS (port 636) needs a certificate on the domain controllers; if they have none, use StartTLS "
                   "or ask for one.")),
    Preset("openldap", "OpenLDAP", _l("An OpenLDAP server (inetOrgPerson, groupOfNames)"), "server",
           values={"security": "starttls",
                   "user_filter": "(&(objectClass=inetOrgPerson)(uid={username}))",
                   "username_attribute": "uid", "name_attribute": "cn", "email_attribute": "mail",
                   "id_attribute": "entryUUID", "group_mode": "search", "nested_groups": False,
                   "group_filter": "(|(objectClass=groupOfNames)(objectClass=groupOfUniqueNames)"
                                   "(objectClass=posixGroup))"},
           server_hint="ldap.example.com", base_hint="ou=people,dc=example,dc=com",
           bind_hint="cn=storageweb,ou=services,dc=example,dc=com",
           help=_l("Without the memberof overlay the groups are found by searching them (who is in each one).")),
    Preset("freeipa", "FreeIPA", _l("A FreeIPA or Red Hat Identity Management domain"), "key",
           values={"security": "ldaps",
                   "user_filter": "(&(objectClass=person)(uid={username}))",
                   "username_attribute": "uid", "name_attribute": "displayName", "email_attribute": "mail",
                   "id_attribute": "ipaUniqueID", "group_mode": "memberof", "nested_groups": False,
                   "group_filter": "(objectClass=groupOfNames)"},
           server_hint="ipa.example.com", base_hint="cn=users,cn=accounts,dc=example,dc=com",
           bind_hint="uid=storageweb,cn=sysaccounts,cn=etc,dc=example,dc=com",
           help=_l("FreeIPA already gives in memberOf the groups a person is in through other groups.")),
    Preset("generic", _l("Other directory"), _l("Any LDAP v3 directory"), "users",
           values={"security": "ldaps",
                   "user_filter": "(&(objectClass=person)(uid={username}))",
                   "username_attribute": "uid", "name_attribute": "cn", "email_attribute": "mail",
                   "id_attribute": "entryUUID", "group_mode": "search", "nested_groups": False,
                   "group_filter": "(|(objectClass=groupOfNames)(objectClass=groupOfUniqueNames))"},
           server_hint="ldap.example.com", base_hint="dc=example,dc=com"),
)}


def get(key: str) -> Preset:
    return PRESETS.get(key) or PRESETS["generic"]
