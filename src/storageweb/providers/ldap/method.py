"""La familia «ldap»: directorios LDAP y Active Directory, cada uno un método de inicio de sesión con usuario y contraseña
(``ldap-<uid>``). Como los de SAML y OIDC, cada uno es un elemento de ``auth.ldap.providers`` con su uid; se dan de
alta en su pestaña («LDAP / AD») con una plantilla (``presets.py``) y se fijan campo a campo en config.json o el
entorno.

Al entrar: se busca a la persona (con la cuenta de servicio), se enlaza como ella con su contraseña y se leen sus
grupos (los anidados también). Su cuenta se une a ella por su identificador del directorio (objectGUID, entryUUID…):
aunque cambie de nombre o de sitio sigue siendo la misma, y otra persona con el nombre de antes no entra en ella. Los
grupos, por su nombre en minúsculas (``role_mappings``, ``allowed_groups``). También importar personas y grupos, la
revisión periódica (``directory_sync``) y *Probar*. Lo de hablar con el directorio, en ``client.py``."""
from __future__ import annotations

import copy

from ...i18n import _, _l
from ...settings import checks, credentials
from ...settings.auth_methods import AuthConfig
from ...settings.errors import ConfigError
from ...settings.fields import Field
from ...uids import is_uuid
from ..base import USERNAME_RE, DirectoryPerson, DirectoryUser, GroupDirectory, Identity, PasswordCheck
from ..family import ListMethod, check_items, find_item, groups_allowed, username_from
from . import client, presets


PREFIX = "ldap-"
SECURITY = ("tls", "starttls", "none")
GROUP_MODES = ("memberof", "search")

ITEM = {
    "uid": "",                      # su uid (UUID): la clave ldap-<uid> (cuentas, grupos); no se cambia
    "label": "",
    "preset": "generic",
    "enabled": False,
    # La conexión
    "server": "",                   # uno o varios (el primero que responda): nombre, nombre:puerto, ldaps://nombre
    "security": "tls",              # tls | starttls | none
    "port": 0,                      # 0: el de serie (636 con LDAPS, 389 si no)
    "tls_verify": True,            # comprobar el certificado del servidor (LDAPS, StartTLS)
    "ca_cert": "",                  # su CA en PEM, si no es de las del sistema
    "timeout_seconds": 10,                  # segundos
    "bind_dn": "",                  # la cuenta de servicio (vacía: anónima)
    "bind_password": "",            # secreto: su contraseña
    "bind_credential": "",          # o una credencial guardada (su uid): su contraseña y, sin bind_dn, su usuario
    "user_bind": "",                # sin cuenta de servicio: enlazar como la persona (p. ej. {username}@contoso.com)
    # Las personas
    "base_dn": "",
    "user_filter": "(&(objectClass=person)(uid={username}))",
    "username_attribute": "uid",
    "name_attribute": "cn",
    "email_attribute": "mail",
    "id_attribute": "entryUUID",
    "strip_domain": False,
    # Los grupos
    "group_mode": "search",             # memberof (el atributo de la persona) | search (buscar quién es miembro)
    "group_base_dn": "",            # vacía: la de las personas
    "group_filter": "(|(objectClass=groupOfNames)(objectClass=groupOfUniqueNames))",
    "group_name_attribute": "cn",
    "nested_groups": False,
    # Quién entra y con qué rol (como los demás proveedores)
    "allowed_groups": [],
    "auto_provision": True,
    "default_role": "",
    "role_mappings": {},
    "sync_role_on_login": True,
    "diagnostics": False,
}

TEXTS = ("server", "ca_cert", "bind_dn", "bind_credential", "user_bind", "base_dn", "user_filter", "username_attribute",
         "name_attribute", "email_attribute", "id_attribute", "group_base_dn", "group_filter", "group_name_attribute")
FLAGS = ("enabled", "tls_verify", "strip_domain", "nested_groups", "auto_provision", "sync_role_on_login",
         "diagnostics")


def new_item(**values) -> dict:
    """Un directorio con todos sus campos: los de :data:`ITEM`, los de su plantilla y ``values``."""
    preset = presets.get(str(values.get("preset") or "generic"))
    return {**copy.deepcopy(ITEM), **copy.deepcopy(preset.values), **values}


def _validate(section: dict, cfg: dict) -> None:
    # Lo común (uid, nombre, plantilla, quién entra y con qué rol), en providers.base; los grupos llegan en minúsculas
    # (client.groups): los permitidos y las claves de los roles, también
    check_items(section, "auth.ldap.providers", presets=presets.PRESETS,
                build=lambda raw: new_item(**{k: v for k, v in raw.items() if k in ITEM}),
                each=_("Each LDAP directory must be an object"),
                twice=lambda uid: _("Two LDAP directories have the uid «%(uid)s»", uid=uid), check=_check, lower=True)


def _check(item: dict, base: str) -> None:
    """Lo propio de un directorio (``check_items`` ya hizo lo común)."""
    for name in FLAGS:
        item[name] = bool(item[name])
    for name in TEXTS:
        item[name] = str(item[name] or "").strip()
    item["bind_password"] = str(item["bind_password"] or "")
    item["bind_credential"] = item["bind_credential"].lower()   # que exista, lo mira el cargador (_credential_refs)
    item["security"] = checks.one_of(item["security"], SECURITY, f"{base}.security")
    item["group_mode"] = checks.one_of(item["group_mode"], GROUP_MODES, f"{base}.group_mode")
    item["port"] = checks.int_range(item["port"] or 0, 0, 65535, f"{base}.port")
    item["timeout_seconds"] = checks.int_range(item["timeout_seconds"], 1, 60, f"{base}.timeout_seconds")
    for name in ("user_filter", "user_bind"):
        where = f"{base}.{name}"
        if item[name] and "{username}" not in item[name]:
            raise ConfigError(_("%(field)s must contain {username} (where the name typed goes)", field=where),
                              where)
    for name in ("user_filter", "group_filter"):
        where = f"{base}.{name}"
        if item[name] and not (item[name].startswith("(") and item[name].endswith(")")):
            raise ConfigError(_("%(field)s must be an LDAP filter in parentheses", field=where), where)
    if item["enabled"]:
        for name in ("server", "base_dn", "user_filter", "username_attribute"):
            where = f"{base}.{name}"
            if not item[name]:
                raise ConfigError(_("%(field)s is required", field=where), where)


# Qué es cada campo de un directorio (su ⓘ en la web; los comunes, settings/auth_methods.COMMON_ITEM_DOCS)
ITEM_DOCS = {
    "server": Field(doc=("El servidor del directorio: su nombre (`dc1.contoso.local`), con su puerto si no es el de "
                         "serie (`dc1:3269`) o con el esquema (`ldaps://dc1`). Varios, separados por espacios: se usa "
                         "el primero que responda (los controladores de dominio)."), label=_l("Server"), page="auth"),
    "security": Field(doc=("Cómo va cifrada la conexión: `tls` (LDAPS, TLS desde el principio, puerto 636), `starttls` "
                           "(empieza sin cifrar en el 389 y pasa a TLS antes de enviar nada) o `none` (sin cifrar: las "
                           "contraseñas viajan a la vista; solo en una red de confianza)."),
                      label=_l("Security"), page="auth"),
    "port": Field(doc="El puerto. 0: el predeterminado (636 con LDAPS, 389 si no).", label=_l("Port"), page="auth"),
    "tls_verify": Field(doc=("Comprobar el certificado del servidor (que sea de una CA de confianza y para ese "
                              "nombre). Apagarlo solo para probar: cualquiera en medio podría leer las contraseñas."),
                         label=_l("Check the certificate of the server"), page="auth"),
    "ca_cert": Field(doc=("El certificado (PEM) de la CA que firmó el del servidor, si no es una de las del sistema "
                          "(la CA de la empresa). Vacío: las del sistema."), label=_l("CA certificate"), page="auth"),
    "timeout_seconds": Field(doc="Cuántos segundos se espera al servidor (al conectar y cada respuesta), de 1 a 60.",
                     label=_l("Timeout (seconds)"), page="auth"),
    "bind_dn": Field(doc=("La cuenta de servicio con la que StorageWeb busca a las personas y sus grupos (su DN o, en "
                          "Active Directory, también `usuario@dominio`). Solo necesita leer. Vacía: búsquedas "
                          "anónimas (si el directorio las permite) o, con `user_bind`, como la propia persona."),
                     label=_l("Service account"), page="auth"),
    "bind_credential": Field(doc=("O una credencial guardada de usuario y contraseña (su `uid`, de "
                                  "`security.credentials`): su contraseña sustituye a `bind_password` y, si `bind_dn` está "
                                  "vacío, su usuario a `bind_dn`. Cambiarla en *Seguridad → Credenciales* la cambia aquí."),
                             label=_l("Saved credential"), page="auth"),
    "bind_password": Field(doc="La contraseña de la cuenta de servicio. Secreta: se guarda cifrada.",
                           label=_l("Service account password"), page="auth"),
    "user_bind": Field(doc=("Sin cuenta de servicio: cómo se enlaza como la persona, con `{username}` donde va lo "
                            "que escribe (`{username}@contoso.com`, `uid={username},ou=people,dc=example,dc=com`). "
                            "Entonces no se puede importar ni revisar las cuentas (no hay con qué buscar)."),
                       label=_l("Bind as the person (without a service account)"), page="auth"),
    "base_dn": Field(doc="Dónde se buscan las personas (y todo lo que hay debajo): `DC=contoso,DC=local`.",
                     label=_l("Base DN"), page="auth"),
    "user_filter": Field(doc=("Cómo se encuentra a quien entra, con `{username}` donde va lo que escribe (escapado): "
                              "`(&(objectClass=person)(uid={username}))`. También el de importar personas (con `*`)."),
                         label=_l("User filter"), page="auth"),
    "username_attribute": Field(doc=("El atributo cuyo valor es su nombre de usuario en StorageWeb (en minúsculas): "
                                     "`sAMAccountName`, `uid`, `userPrincipalName`…"),
                                label=_l("User name attribute"), page="auth"),
    "name_attribute": Field(doc="El atributo del nombre que se enseña (`displayName`, `cn`).",
                            label=_l("Name attribute"), page="auth"),
    "email_attribute": Field(doc="El atributo del correo (`mail`).", label=_l("Email attribute"), page="auth"),
    "id_attribute": Field(doc=("El atributo que identifica a cada persona para siempre (`objectGUID` en Active "
                               "Directory, `entryUUID`, `ipaUniqueID`): une su cuenta con ella aunque cambie de nombre "
                               "o de sitio. Vacío: su DN (cambia si se mueve)."),
                          label=_l("Identifier attribute"), page="auth"),
    "group_mode": Field(doc=("Cómo se saben sus grupos: `memberof` (el atributo `memberOf` de la persona: Active "
                         "Directory, FreeIPA, OpenLDAP con su módulo) o `search` (buscar los grupos que la tienen como "
                         "miembro: `member`, `uniqueMember` o `memberUid`)."), label=_l("Groups from"), page="auth"),
    "group_base_dn": Field(doc="Dónde se buscan los grupos. Vacía: la de las personas.", label=_l("Group base DN"),
                           page="auth"),
    "group_filter": Field(doc="Qué es un grupo: `(objectClass=group)`, `(objectClass=groupOfNames)`…",
                          label=_l("Group filter"), page="auth"),
    "group_name_attribute": Field(doc="El atributo del nombre de un grupo (`cn`): el que va en la tabla de roles.",
                                  label=_l("Group name attribute"), page="auth"),
    "nested_groups": Field(doc=("También los grupos de sus grupos (quien está en *Contabilidad*, que está en "
                                "*Oficina*, está en los dos). Active Directory lo resuelve él de una vez; los demás, "
                                "subiendo nivel a nivel (hasta 5)."), label=_l("Groups inside groups"), page="auth"),
}


CONFIG = AuthConfig(
    key="ldap",
    defaults={"providers": []},
    fields={"providers": Field(
        doc=("Directorios LDAP y Active Directory, cada uno un método de inicio de sesión con usuario y contraseña. Una lista de "
             "objetos: `uid` (su UUID: la crea la web al darlo de alta; en config.json o el entorno se escribe uno; el "
             "origen de sus cuentas es `ldap-<uid>`), `label`, `preset` (`ad`, `openldap`, `freeipa`, `generic`), "
             "`enabled`, `server`, `security` (`tls`, `starttls`, `none`), `port`, `tls_verify`, `ca_cert`, "
             "`timeout_seconds`, `bind_dn` y `bind_password` (secreto: la cuenta de servicio) o `user_bind`, `base_dn`, "
             "`user_filter` (con `{username}`), `username_attribute`, `name_attribute`, `email_attribute`, "
             "`id_attribute`, `strip_domain`, `group_mode` (`memberof` o `search`), `group_base_dn`, `group_filter`, "
             "`group_name_attribute`, `nested_groups`, `allowed_groups`, `auto_provision`, `default_role`, "
             "`role_mappings` ({grupo: rol}, los grupos por su nombre), `sync_role_on_login` y `diagnostics`. Necesita "
             "el extra `ldap` (ldap3). En config.json o el entorno, cada campo de cada directorio por su `uid` "
             "(`STORAGEWEB_AUTH__LDAP__PROVIDERS__<UID>__<CAMPO>`; los guiones del uid, `_`): ver *Instalación → "
             "Configuración*."),
        label=_l("LDAP directories"), page="auth",
        words="ldap active directory ad openldap freeipa directorio directory dominio domain")},
    validate=_validate,
    items="providers",
    item_template=ITEM,
    item_docs=ITEM_DOCS,
    item_secrets=("bind_password",),
    order=30,
)


def find(cfg: dict, key: str) -> dict | None:
    """El elemento de ``auth.ldap.providers`` del método de inicio de sesión ``key`` (``ldap-<uid>``), tal cual se guarda."""
    return find_item(cfg, "ldap", key)


def with_credential(cfg: dict, item: dict) -> dict:
    """``item`` listo para conectar: con la cuenta de servicio de su credencial guardada (``bind_credential``), si
    elige una (una copia: nunca para guardarla). Su ``bind_dn`` escrito manda sobre el usuario de la credencial."""
    return credentials.with_login(cfg, item, "bind_credential", "bind_dn", "bind_password", keep_user=True)


def _username(section: dict, entry: client.DirectoryEntry) -> str:
    raw = username_from(section, entry.first(section.get("username_attribute") or ""))
    return raw if USERNAME_RE.match(raw) else ""


def _seen(section: dict, entry: client.DirectoryEntry) -> dict:
    """Lo que dijo el directorio de la persona (su pestaña *Diagnóstico*): su DN y los atributos que se leen."""
    seen = {"dn": [entry.dn]}
    for name in client.user_attrs(section):
        values = entry.values(name)
        if values:
            seen[name] = values[:5]
    return seen


def identity_from_entry(section: dict, entry: client.DirectoryEntry, groups: list[str]) -> Identity | None:
    """La persona de una entrada del directorio; ``None`` si no trae un nombre de usuario válido."""
    username = _username(section, entry)
    if not username:
        return None
    return Identity(username=username, external_id=client.entry_id(section, entry),
                    display_name=entry.first(section.get("name_attribute") or "") or None,
                    email=entry.first(section.get("email_attribute") or "") or None, groups=list(groups),
                    seen=_seen(section, entry))


class LDAPMethod(ListMethod):
    """Un directorio LDAP o Active Directory. Sin ``key`` de clase: los hace :func:`providers.sync` con
    :meth:`from_item`."""

    config = CONFIG
    family = "ldap"

    def section(self, cfg: dict) -> dict:
        """Su elemento listo para usarlo: con la cuenta de servicio de su credencial guardada, si elige una (todo lo
        que conecta lee de aquí; lo que se guarda, de la lista: :func:`find`)."""
        return with_credential(cfg, self.stored(cfg))
    template = "ldap"
    add_label = _l("LDAP / AD")              # su pestaña de dar de alta (Inicio de sesión → Métodos de inicio de sesión)
    description = _l("LDAP directory")
    icon = "users"
    order = 30
    password = True
    provisions = True
    external_groups = True
    profile_from_provider = True
    lowercase_usernames = True

    @classmethod
    def from_item(cls, item: dict) -> LDAPMethod:
        method = cls.from_list_item(item, presets)
        method.description = method.preset.label
        method.provisions = bool(item.get("auto_provision", True))
        return method

    def blank_item(self) -> dict:
        return new_item(uid=self.uid(), label=str(self.label))

    def unavailable(self) -> str | None:
        if client.unavailable() is not None:
            return _("It needs the «ldap» extra (ldap3): install it to sign in with a directory.")
        return None

    # --- entrar
    def check_password(self, section: dict, user, username: str, password: str) -> PasswordCheck:
        """Como al entrar, diciendo por qué no (también apagado: se puede probar antes de encenderlo)."""
        if self.unavailable():
            return PasswordCheck(False, "unavailable")
        try:
            found = client.authenticate(section, username, password)
        except client.LDAPUnavailable as exc:
            return PasswordCheck(False, "unreachable" if exc.code != "service_bind" else "service_bind")
        if not found.ok:
            return PasswordCheck(False, found.reason)
        identity = identity_from_entry(section, found.entry, found.groups or [])
        if identity is None:
            return PasswordCheck(False, "no_username", groups=found.groups or [])
        # Su cuenta se une a la persona del directorio: otra con el nombre de antes no entra en ella
        if user is not None and user["external_id"] and identity.external_id != user["external_id"]:
            return PasswordCheck(False, "other_person", groups=identity.groups)
        if not client.enabled(found.entry):
            return PasswordCheck(False, "disabled_in_directory", groups=identity.groups)
        if not groups_allowed(section, identity.groups):
            return PasswordCheck(False, "not_allowed", groups=identity.groups)
        return PasswordCheck(True, identity=identity, groups=identity.groups)

    def verify(self, section: dict, user, username: str, password: str) -> Identity | None:
        found = self.check_password(section, user, username, password)
        return found.identity if found.ok else None

    # --- lo que mandó (Diagnóstico, Probar)
    def claim_uses(self, section: dict) -> dict[str, str]:
        return {"username": section.get("username_attribute") or "", "email": section.get("email_attribute") or "",
                "name": section.get("name_attribute") or "",
                "groups": "memberOf" if section.get("group_mode") == "memberof" else ""}

    def status(self, section: dict) -> tuple[str, str] | None:
        if section.get("enabled") and section.get("security") == "none":
            return "warn", _("not encrypted")
        if section.get("enabled") and not section.get("tls_verify", True):
            return "warn", _("certificate not checked")
        return None

    # --- el directorio: grupos, personas, revisión periódica
    def _searchable(self, section: dict) -> bool:
        """Si se puede buscar sin que nadie entre: encendido, funciona aquí y con cuenta de servicio (o anónima;
        no con ``user_bind`` solo)."""
        return bool(section.get("enabled") and not self.unavailable() and section.get("server")
                    and section.get("base_dn") and (section.get("bind_dn") or not section.get("user_bind")))

    def directory(self, section: dict) -> GroupDirectory | None:
        return _Groups(section) if self._searchable(section) else None

    def can_sync(self, section: dict) -> bool:
        return self._searchable(section)

    def can_import(self, section: dict) -> bool:
        return self._searchable(section)

    def _person(self, section: dict, conn, entry: client.DirectoryEntry, with_groups: bool) -> DirectoryPerson | None:
        username = _username(section, entry)
        if not username:
            return None
        groups = None
        if with_groups:
            try:
                groups = client.groups(conn, section, entry, username)
            except client.LDAPUnavailable:
                groups = None
        detail = " · ".join(x for x in (entry.first("title"), entry.first("department")) if x)
        warning = "" if groups is None or groups_allowed(section, groups) else _(
            "It is in none of the groups allowed to sign in.")
        return DirectoryPerson(external_id=client.entry_id(section, entry), username=username,
                               display_name=entry.first(section.get("name_attribute") or ""),
                               email=entry.first(section.get("email_attribute") or ""), enabled=client.enabled(entry),
                               detail=detail, groups=groups, warning=warning)

    def _people_filter(self, section: dict, text: str = "") -> str:
        base = str(section.get("user_filter") or "").replace("{username}", "*")
        if not text:
            return base
        t = client.escape(text)
        names = [section.get("username_attribute"), section.get("name_attribute"), section.get("email_attribute")]
        any_of = "".join(f"({n}={t}*)" for n in dict.fromkeys(n for n in names if n))
        return f"(&{base}(|{any_of}))"

    def search_people(self, section: dict, text: str, limit: int = 25) -> list[DirectoryPerson] | None:
        try:
            conn = client.service(section)
        except client.LDAPUnavailable:
            return None
        try:
            found = client.search(conn, section.get("base_dn") or "", self._people_filter(section, text),
                                  client.user_attrs(section), limit=limit)
            return [p for p in (self._person(section, conn, e, False) for e in found) if p is not None]
        except client.LDAPUnavailable:
            return None
        finally:
            client.close(conn)

    def list_people(self, section: dict, cursor: str = "",
                    page_size: int = 50) -> tuple[list[DirectoryPerson], str] | None:
        try:
            conn = client.service(section)
        except client.LDAPUnavailable:
            return None
        try:
            found, following = client.search_page(conn, section.get("base_dn") or "", self._people_filter(section),
                                                  client.user_attrs(section), page_size, cursor)
            return [p for p in (self._person(section, conn, e, False) for e in found) if p is not None], following
        except (client.LDAPUnavailable, ValueError):
            return None
        finally:
            client.close(conn)

    def get_person(self, section: dict, external_id: str) -> DirectoryPerson | None:
        try:
            conn = client.service(section)
        except client.LDAPUnavailable:
            return None
        try:
            entry = client.find_by_id(conn, section, external_id)
            return self._person(section, conn, entry, True) if entry is not None else None
        except client.LDAPUnavailable:
            return None
        finally:
            client.close(conn)

    def lookup_user(self, section: dict, user) -> DirectoryUser | None:
        """Cómo está ahora una cuenta en el directorio: se busca por su identificador, que no cambia al renombrarla,
        o por su usuario. ``None`` si el directorio no contesta: no se sabe, y no se le quita nada."""
        try:
            conn = client.service(section)
        except client.LDAPUnavailable:
            return None
        try:
            if user["external_id"]:
                entry = client.find_by_id(conn, section, user["external_id"])
            else:
                entry = client.find_user(conn, section, user["username"])
            if entry is None:
                return DirectoryUser(exists=False)
            groups = client.groups(conn, section, entry, user["username"])
            return DirectoryUser(exists=True, enabled=client.enabled(entry), allowed=groups_allowed(section, groups),
                                 groups=groups)
        except client.LDAPUnavailable:
            return None
        finally:
            client.close(conn)


class _Groups(GroupDirectory):
    """Los grupos del directorio: su identificador en StorageWeb es su nombre en minúsculas (como al entrar)."""

    def __init__(self, section: dict):
        self.section = section

    def configured(self) -> bool:
        return True

    def names_for(self, ids) -> dict[str, str]:
        # Un UUID es el identificador de un grupo de otro directorio (el Object ID de Entra ID), que tiene nombre en el
        # suyo, y quien pregunta (core/groups.directory_lookup) se queda con la primera respuesta
        return {i: i for i in ids if not is_uuid(str(i).lower())}

    def known(self, ids) -> list[dict]:
        # Su nombre es su identificador: no hace falta preguntar al directorio al abrir la página
        return [{"external_id": i, "label": i} for i in ids]

    def _filter(self, text: str = "") -> str:
        base = self.section.get("group_filter") or "(objectClass=*)"
        attr = self.section.get("group_name_attribute") or "cn"
        return f"(&{base}({attr}={client.escape(text)}*))" if text else base

    def _rows(self, found) -> list[dict]:
        attr = self.section.get("group_name_attribute") or "cn"
        rows = []
        for entry in found:
            label = entry.first(attr) or client.rdn_value(entry.dn)
            rows.append({"external_id": label.lower(), "label": label, "description": entry.first("description")})
        return rows

    def search(self, text: str, limit: int = 20) -> list[dict] | None:
        try:
            conn = client.service(self.section)
        except client.LDAPUnavailable:
            return None
        try:
            attr = self.section.get("group_name_attribute") or "cn"
            return self._rows(client.search(conn, self.section.get("group_base_dn") or self.section.get("base_dn"),
                                            self._filter(text.strip()), [attr, "description"], limit=limit))
        except client.LDAPUnavailable:
            return None
        finally:
            client.close(conn)

    def list(self, cursor: str = "", page_size: int = 50) -> tuple[list[dict], str] | None:
        try:
            conn = client.service(self.section)
        except client.LDAPUnavailable:
            return None
        try:
            attr = self.section.get("group_name_attribute") or "cn"
            found, following = client.search_page(conn, self.section.get("group_base_dn") or
                                                  self.section.get("base_dn"), self._filter(), [attr, "description"],
                                                  page_size, cursor)
            return self._rows(found), following
        except (client.LDAPUnavailable, ValueError):
            return None
        finally:
            client.close(conn)
