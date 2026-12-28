"""Las credenciales guardadas (*Seguridad → Credenciales*): usuarios, contraseñas, claves y secretos con los que
StorageWeb entra en otros sistemas, guardados una vez y usados en varios sitios (hoy, las ubicaciones externas).

Son la lista ``security.credentials``: cada una con su ``uid`` (un UUID, como las ubicaciones y los proveedores de
inicio de sesión), su nombre (``label``), su tipo (``kind``) y los campos de ese tipo. Como las listas de proveedores
(``settings/items.py``), se combina credencial a credencial por su ``uid`` y campo a campo, web < config.json <
entorno: así su secreto puede vivir **solo** en una variable de entorno y no llegar nunca a la base de datos::

    STORAGEWEB_SECURITY__CREDENTIALS__7C1E4B2A_5D0F_4E3A_9B61_2F8C0D7A1E55__PASSWORD=…

Quien la usa guarda solo su ``uid`` (una ubicación: ``storage.locations[].credential``); su valor se pone al conectar
(``core.credentials.connectable``). Cambiarla aquí la cambia en todos.

Este módulo solo describe y valida (capa ``settings``: no importa nada de ``core``).
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass

from .. import uids
from ..i18n import _, _l
from .errors import ConfigError, in_form
from .fields.model import Field

PATH = "security.credentials"
FAMILY = "credentials"              # su clave entre las listas por uid (settings/items.py, auth_methods.item_fields)
MAX_DESCRIPTION_CHARS = 300
MAX_LABEL_CHARS = 80
CREDENTIAL_WARN_DAYS = 30                       # de serie: avisar 30 días antes de «cambiarla antes del»
WARN_RANGE = (0, 365)


@dataclass(frozen=True)
class CredentialField:
    name: str                        # el mismo nombre que la opción de la ubicación que sustituye
    label: object
    secret: bool = False
    multiline: bool = False
    required: bool = False
    placeholder: str = ""
    help: object = ""


@dataclass(frozen=True)
class Kind:
    """Un tipo de credencial (usuario y contraseña, clave de acceso, clave SSH…): sus campos y cómo se presenta."""

    key: str
    label: object                    # «Usuario y contraseña»
    description: object              # una línea, en su tarjeta de *Nueva credencial*
    icon: str                        # un id de _icons.html
    fields: tuple[CredentialField, ...]
    any_of: tuple[str, ...] = ()     # de estos, al menos uno (Azure: la clave de la cuenta o un token SAS)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields)

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields if f.secret)

    @property
    def public(self) -> tuple[str, ...]:
        """Lo que no es secreto: se puede enseñar (el usuario, el id de la clave)."""
        return tuple(f.name for f in self.fields if not f.secret)


_USER = CredentialField("username", _l("User"), required=True, placeholder="DOMINIO\\storageweb")

KINDS: dict[str, Kind] = {k.key: k for k in (
    Kind("password", _l("User and password"), _l("An account with its password; with its domain if it needs one."),
         "user", (_USER, CredentialField("password", _l("Password"), secret=True, required=True))),
    Kind("ssh_key", _l("User and SSH key"), _l("A private key, with its passphrase if it has one."), "lock",
         (CredentialField("username", _l("User"), required=True, placeholder="storageweb"),
          CredentialField("private_key", _l("Private key"), secret=True, multiline=True, required=True,
                          placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"),
          CredentialField("password", _l("Passphrase"), secret=True,
                          help=_l("Only if the private key has one.")))),
    Kind("access_key", _l("Access key"), _l("The ID of the key and its secret."), "key",
         (CredentialField("access_key", _l("Access key ID"), required=True, placeholder="AKIA…"),
          CredentialField("secret_key", _l("Secret access key"), secret=True, required=True))),
    Kind("storage_key", _l("Azure account"), _l("The key of the account or a SAS token."), "cloud",
         (CredentialField("account_key", _l("Account key"), secret=True),
          CredentialField("sas_token", _l("SAS token"), secret=True)),
         any_of=("account_key", "sas_token")),
    Kind("app_secret", _l("Application secret"), _l("The client ID of an application and its secret (OAuth)."),
         "shield", (CredentialField("client_id", _l("Client ID"), required=True,
                                    placeholder="00000000-0000-0000-0000-000000000000"),
                    CredentialField("client_secret", _l("Client secret"), secret=True, required=True))),
)}

# Todos los campos que puede tener una (la plantilla: el tipo de cada variable de entorno) con su valor de serie
TEMPLATE: dict = {"label": "", "description": "", "kind": "", "rotate_by": "", "warn_days": CREDENTIAL_WARN_DAYS,
                  "changed_at": "", "changed_by": "",
                  **{f.name: "" for k in KINDS.values() for f in k.fields}}
SECRETS: tuple[str, ...] = tuple(sorted({name for k in KINDS.values() for name in k.secrets}))
MANAGED = ("changed_at", "changed_by")   # los escribe StorageWeb al cambiar el secreto

# Qué es cada campo (su ⓘ y la referencia generada)
DOCS: dict[str, Field] = {
    "uid": Field(doc=("Su identificador: un UUID, que crea la web al darla de alta (en config.json o el entorno se "
                      "escribe uno) y no cambia nunca. Lo guarda quien la usa y va en las variables de entorno de sus "
                      "campos (con los guiones como `_`)."), label=_l("Identifier"), page="credentials"),
    "label": Field(doc="Su nombre: el que se ve en la lista y al elegirla en una ubicación.", label=_l("Name"),
                   page="credentials"),
    "description": Field(doc="Una nota libre para quien administra: de quién es, quién la gestiona…",
                         label=_l("Description"), page="credentials"),
    "kind": Field(doc=("Qué es: `password` (usuario y contraseña: SMB, FTP, WebDAV, SFTP, la cuenta de servicio de LDAP, "
                       "el correo SMTP), `ssh_key` (usuario y clave SSH: SFTP), `access_key` (clave de acceso: S3), "
                       "`storage_key` (la clave de la cuenta o un token SAS: Azure) o `app_secret` (el ID de cliente "
                       "y el secreto de una aplicación: OIDC, Microsoft Entra ID, el correo por Microsoft 365)."),
                  label=_l("Type"), page="credentials"),
    "username": Field(doc="El usuario (con su dominio si hace falta: `DOMINIO\\usuario`).", label=_l("User"),
                      page="credentials"),
    "password": Field(doc="La contraseña, o la frase de la clave privada en `ssh_key` (secreto).",
                      label=_l("Password"), page="credentials"),
    "private_key": Field(doc="La clave privada, OpenSSH o PEM (secreto).", label=_l("Private key"),
                         page="credentials"),
    "access_key": Field(doc="El ID de la clave de acceso (Access Key ID).", label=_l("Access key ID"),
                        page="credentials"),
    "secret_key": Field(doc="El secreto de la clave de acceso (Secret Access Key).", label=_l("Secret access key"),
                        page="credentials"),
    "account_key": Field(doc="La clave de la cuenta de almacenamiento de Azure (secreto).", label=_l("Account key"),
                         page="credentials"),
    "sas_token": Field(doc="Un token SAS, en lugar de la clave de la cuenta (secreto).", label=_l("SAS token"),
                       page="credentials"),
    "client_id": Field(doc=("El ID de cliente de la aplicación (`app_secret`). Quien la usa tiene que ser de esa misma "
                            "aplicación: de la credencial solo toma el secreto."), label=_l("Client ID"),
                       page="credentials"),
    "client_secret": Field(doc="El secreto de la aplicación (`app_secret`; secreto).", label=_l("Client secret"),
                           page="credentials"),
    "rotate_by": Field(doc=("Cambiarla antes de esta fecha (`AAAA-MM-DD`; vacía = sin fecha): el Resumen y las "
                            "notificaciones avisan `warn_days` días antes. StorageWeb no la cambia por ti."),
                       label=_l("Change it before"), page="credentials"),
    "warn_days": Field(doc="Cuántos días antes de `rotate_by` avisar (0 = el mismo día).", label=_l("Warn before"),
                       page="credentials"),
    "changed_at": Field(doc="Cuándo se cambió su secreto por última vez (lo escribe StorageWeb).",
                        label=_l("Changed"), page="credentials", managed=True),
    "changed_by": Field(doc="Quién cambió su secreto por última vez (lo escribe StorageWeb).",
                        label=_l("Changed by"), page="credentials", managed=True),
}


def kind(key: str) -> Kind | None:
    return KINDS.get(key)


def _error(message: str, form_field: str = "") -> ConfigError:
    return ConfigError(message, PATH, form_field=form_field)


def _date(value, where: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return datetime.date.fromisoformat(text).isoformat()
    except ValueError:
        raise _error(_("%(where)s: «change it before» must be a date (YYYY-MM-DD)", where=where), "rotate_by") from None


def _days(value, where: str) -> int:
    try:
        days = int(value if value not in (None, "") else CREDENTIAL_WARN_DAYS)
    except (TypeError, ValueError):
        days = -1
    if not WARN_RANGE[0] <= days <= WARN_RANGE[1]:
        raise _error(_("%(where)s: the days to warn before must be between %(min)s and %(max)s", where=where,
                       min=WARN_RANGE[0], max=WARN_RANGE[1]), "warn_days")
    return days


def check(items) -> list[dict]:
    """Valida y normaliza ``security.credentials``. Cada una queda con los campos de su tipo y nada más."""
    if items in (None, ""):
        return []
    if not isinstance(items, list):
        raise _error(_("security.credentials must be a list"))
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise _error(_("security.credentials must be a list of objects"))
        uid = str(item.get("uid", "")).strip().lower()
        if not uids.is_uuid(uid):
            raise _error(_("Invalid credential uid %(uid)s: it must be a UUID (for example "
                           "3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19)", uid=repr(uid)))
        if uid in seen:
            raise _error(_("Duplicate credential uid: %(uid)s", uid=repr(uid)))
        seen.add(uid)
        where = _("Credential %(name)s", name=repr(" ".join(str(item.get("label") or "").split()) or uid))
        with in_form(where=where):          # en su ficha sobra decir de cuál es
            result.append(_check_one(item, uid, where))
    return result


def _check_one(item: dict, uid: str, where: str) -> dict:
    """Una credencial validada (``where``: cómo se llama en los errores)."""
    label = " ".join(str(item.get("label") or "").split())
    if not label:
        raise _error(_("%(where)s: it needs a name", where=where), "label")
    if len(label) > MAX_LABEL_CHARS:
        raise _error(_("%(where)s: the name is longer than %(max)s characters", where=where, max=MAX_LABEL_CHARS),
                     "label")
    found = KINDS.get(str(item.get("kind") or "").strip().lower())
    if found is None:
        raise _error(_("%(where)s: the type must be one of: %(values)s", where=where, values=", ".join(KINDS)), "kind")
    description = " ".join(str(item.get("description") or "").split())
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise _error(_("%(where)s: the description is longer than %(max)s characters", where=where,
                       max=MAX_DESCRIPTION_CHARS), "description")
    out = {"uid": uid, "label": label, "description": description, "kind": found.key}
    for spec in found.fields:
        value = item.get(spec.name)
        value = "" if value is None else str(value)
        if not (spec.secret and spec.multiline):
            value = value.strip()
        if spec.required and not value:
            raise _error(f"{where}: " + _("%(field)s is required", field="«" + spec.label + "»"), spec.name)
        out[spec.name] = value
    if found.any_of and not any(out[name] for name in found.any_of):
        raise _error(_("%(where)s: it needs the account key or a SAS token", where=where), found.any_of[0])
    out["rotate_by"] = _date(item.get("rotate_by"), where)
    out["warn_days"] = _days(item.get("warn_days"), where)
    out["changed_at"] = str(item.get("changed_at") or "").strip()
    out["changed_by"] = str(item.get("changed_by") or "").strip()
    return out


def blank(kind_key: str = "password") -> dict:
    """Una nueva, vacía, del tipo ``kind_key`` (sin uid: lo pone quien la crea)."""
    found = KINDS.get(kind_key) or KINDS["password"]
    return {"uid": "", "label": "", "description": "", "kind": found.key, **{n: "" for n in found.names},
            "rotate_by": "", "warn_days": CREDENTIAL_WARN_DAYS, "changed_at": "", "changed_by": ""}


def with_login(cfg: dict, section: dict, uid_key: str, user_key: str, password_key: str,
               keep_user: bool = False) -> dict:
    """``section`` (la de un directorio LDAP, la del correo SMTP) con el usuario y la contraseña de la credencial
    guardada que elige (``section[uid_key]``): una copia para usarla, nunca para guardarla. ``keep_user``: el usuario
    escrito en ``section`` manda (el DN de la cuenta de servicio de LDAP, que el directorio puede querer de otra
    forma). Sin credencial, tal cual."""
    uid = section.get(uid_key)
    if not uid:
        return section
    found = find((cfg.get("security") or {}).get("credentials"), uid)
    out = dict(section)
    out[password_key] = (found or {}).get("password", "")
    if not (keep_user and section.get(user_key)):
        out[user_key] = (found or {}).get("username", "")
    return out


def with_secret(cfg: dict, section: dict, uid_key: str, secret_key: str) -> dict:
    """``section`` (un proveedor OIDC o Entra ID, el correo por Microsoft 365) con el secreto de la credencial de
    aplicación que elige (``section[uid_key]``): una copia para usarla, nunca para guardarla. Sin credencial, tal cual."""
    uid = section.get(uid_key)
    if not uid:
        return section
    found = find((cfg.get("security") or {}).get("credentials"), uid)
    return {**section, secret_key: (found or {}).get("client_secret", "")}


def find(items, uid: str) -> dict | None:
    uid = str(uid or "").strip().lower()
    return next((c for c in items or [] if isinstance(c, dict) and c.get("uid") == uid), None)
