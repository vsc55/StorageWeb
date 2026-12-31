"""Cifrado de los secretos de los ajustes (AES-256-GCM).

Los secretos (``SECRET_FIELDS``: el ``client_secret`` de Entra ID, el token de las métricas… y las opciones
``secret`` de cada ubicación remota) se guardan en la base de datos (``settings_values`` y ``location_options``)
cifrados, como ``enc:v1:<base64>``.
Quien se lleve solo la base de datos (o una copia de ella) no los puede leer.

La clave (32 bytes, en base64url) es, por orden: la variable ``STORAGEWEB_ENCRYPTION_KEY`` o el fichero
``<data_dir>/encryption.key`` (``0600``), que se genera la primera vez. Es independiente de la ``secret_key`` de las
sesiones. Las copias de seguridad la incluyen; al restaurar una copia de otro servidor, sus secretos se vuelven a
cifrar con la clave de este (:func:`rekey`).

En ``config.json`` o en el entorno también se puede poner un secreto cifrado (``storageweb secret-encrypt``); lo
que no empiece por ``enc:v1:`` se usa tal cual. Contraseñas y tokens de API no pasan por aquí: de ellos solo se
guarda el hash.
"""
from __future__ import annotations

import base64
import binascii
import copy
import logging
import os
import secrets
from collections.abc import Callable
from pathlib import Path

from ..db.types import Connection
from ..i18n import _
from . import credentials, location_types
from .defaults import SECRET_FIELDS
from .errors import ConfigError, UserError
from .layers import _get, _set
from ..fsutil import write_private

PREFIX = "enc:v1:"
KEY_FILE = "encryption.key"
ENV = "STORAGEWEB_ENCRYPTION_KEY"
_NONCE = 12
_AAD = b"storageweb-settings"
_log = logging.getLogger(__name__)


class SecretError(UserError):
    pass


# --------------------------------------------------------------------------- la clave

def generate_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


def parse_key(text: str) -> bytes:
    """Los 32 bytes de una clave de cifrado escrita en base64 (con o sin ``=`` al final). :class:`SecretError` si no
    lo es o no mide eso."""
    try:
        key = base64.urlsafe_b64decode(text.strip() + "=" * (-len(text.strip()) % 4))
    except (binascii.Error, ValueError) as exc:
        raise SecretError(_("The encryption key is not valid base64.")) from exc
    if len(key) != 32:
        raise SecretError(_("The encryption key must be 32 bytes (44 base64 characters)."))
    return key


def key_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / KEY_FILE


def load_key(data_dir: str | Path, environ=None, create: bool = True) -> bytes | None:
    """La clave: de ``STORAGEWEB_ENCRYPTION_KEY`` o de ``<data_dir>/encryption.key`` (que se crea si falta y
    ``create``). ``None`` si no hay ninguna y no se crea."""
    environ = os.environ if environ is None else environ
    if environ.get(ENV):
        return parse_key(environ[ENV])
    path = key_path(data_dir)
    if path.exists():
        return parse_key(path.read_text(encoding="utf-8"))
    if not create:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    text = generate_key()
    write_private(path, text)
    return parse_key(text)


def write_key(data_dir: str | Path, text: str) -> None:
    """Sustituye el fichero de la clave (al rotarla o al restaurar una copia en un servidor nuevo)."""
    parse_key(text)
    write_private(key_path(data_dir), text.strip(), exclusive=False)


# --------------------------------------------------------------------------- un valor

def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(encryption_key: bytes, plain: str, place: str = "") -> str:
    """``place``: de qué fila es. Solo se abre diciendo la misma: copiado a otra, no vale."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415 (solo al usarlo)
    nonce = secrets.token_bytes(_NONCE)
    sealed = AESGCM(encryption_key).encrypt(nonce, plain.encode("utf-8"), _AAD + place.encode("utf-8"))
    return PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode("ascii")


def decrypt(encryption_key: bytes | None, value: str, place: str = "") -> str:
    """El valor en claro. Lo que no está cifrado se devuelve tal cual (un secreto escrito en claro en config.json o
    en el entorno)."""
    if not is_encrypted(value):
        return value
    if encryption_key is None:
        raise SecretError(_("A secret is encrypted but there is no encryption key (%(file)s or %(env)s).",
                            file=KEY_FILE, env=ENV))
    from cryptography.exceptions import InvalidTag  # noqa: PLC0415
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415
    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX):])
        return AESGCM(encryption_key).decrypt(raw[:_NONCE], raw[_NONCE:],
                                              _AAD + place.encode("utf-8")).decode("utf-8")
    except (InvalidTag, binascii.Error, ValueError) as exc:
        raise SecretError(_("A secret cannot be decrypted with this encryption key (was it changed?).")) from exc


# --------------------------------------------------------------------------- un documento de ajustes

def _map(doc: dict, fn: Callable[[str], str]) -> dict:
    """Copia de ``doc`` con ``fn`` aplicada a cada secreto no vacío (campos, los de cada proveedor de una familia de
    métodos de inicio de sesión y opciones de ubicaciones)."""
    out = copy.deepcopy(doc)
    for keys in SECRET_FIELDS:
        value = _get(out, keys)
        if isinstance(value, str) and value:
            _set(out, keys, fn(value))
    from . import auth_methods  # noqa: PLC0415 (auth_methods importa defaults, como este)
    for conf in auth_methods.configs():      # los secretos de cada elemento de una familia (auth.oidc.providers)
        if not conf.items:
            continue
        for item in ((out.get("auth") or {}).get(conf.key) or {}).get(conf.items) or []:
            for name in conf.item_secrets if isinstance(item, dict) else ():
                if isinstance(item.get(name), str) and item[name]:
                    item[name] = fn(item[name])
    for item in (out.get("security") or {}).get("credentials") or []:   # las credenciales guardadas
        for name in credentials.SECRETS if isinstance(item, dict) else ():
            if isinstance(item.get(name), str) and item[name]:
                item[name] = fn(item[name])
    for loc in (out.get("storage") or {}).get("locations") or []:
        if not isinstance(loc, dict):
            continue
        schema = location_types.get(loc.get("type", ""))
        for name in schema.secrets if schema else ():
            if isinstance(loc.get(name), str) and loc[name]:
                loc[name] = fn(loc[name])
    return out


def encrypt_doc(encryption_key: bytes, doc: dict) -> dict:
    return _map(doc, lambda v: v if is_encrypted(v) else encrypt(encryption_key, v))


def decrypt_doc(encryption_key: bytes | None, doc: dict, lenient: bool = False) -> dict:
    """Con ``lenient``, un secreto que no se puede descifrar queda vacío (y se avisa en el registro): el servicio
    sigue funcionando y basta con volver a escribirlo en la web."""
    def open_one(value: str) -> str:
        try:
            return decrypt(encryption_key, value)
        except SecretError:
            if not lenient:
                raise
            _log.error("A stored secret cannot be decrypted with the encryption key: it is ignored until saved again")
            return ""
    return _map(doc, open_one)


def decrypt_layer(encryption_key: bytes | None, doc: dict, where: str) -> dict:
    """Descifra los secretos de config.json o del entorno; :class:`ConfigError` si no se puede."""
    try:
        return decrypt_doc(encryption_key, doc)
    except SecretError as exc:
        raise ConfigError(f"{where}: {exc}") from exc


# --------------------------------------------------------------------------- la base de datos

def _locations(conn: Connection, profile: str, fn: Callable[[str], str]) -> int:
    """Aplica ``fn`` a los secretos de las ubicaciones guardadas del perfil (tabla ``location_options``) y
    guarda las que cambian. Devuelve cuántas."""
    from ..db.repositories import catalog  # noqa: PLC0415
    changed = 0
    for position, loc in enumerate(catalog.list_locations(conn, profile)):
        sealed = _map({"storage": {"locations": [loc]}}, fn)["storage"]["locations"][0]
        if sealed != loc:
            catalog.save_location(conn, profile, sealed, position, "system")
            changed += 1
    conn.commit()
    return changed


def _reseal(value: str, old: bytes | None, new: bytes, what: str) -> str | None:
    """``value`` (cifrado con ``old``) cifrado con ``new``; ``None`` si no se puede descifrar con ``old`` (si tampoco
    está ya con ``new``, se avisa en el registro: se deja como está)."""
    try:
        return encrypt(new, decrypt(old, value))
    except SecretError:
        try:
            decrypt(new, value)  # ya estaba con la clave nueva
        except SecretError:
            _log.warning("%s cannot be decrypted with either key: it is kept as is", what)
        return None


# La cuenta de Microsoft 365 conectada para enviar las notificaciones (core/notifications/m365.py): su refresh token, cifrado
MAIL_ACCOUNT_KEY = "state:m365_account"


def rekey(conn: Connection, old: bytes | None, new: bytes) -> int:
    """Vuelve a cifrar los secretos guardados (ajustes, ubicaciones, semillas de la verificación en dos pasos, la
    cuenta de correo y los tokens de los enlaces para compartir) de la clave ``old`` a ``new`` (rotación, o una
    copia restaurada de otro servidor). Lo que esté en claro también queda cifrado. Un secreto que no se pueda
    descifrar con ``old`` se deja como está (y se avisa en el registro)."""
    from . import store  # noqa: PLC0415
    changed = 0
    for name in store.profile_names(conn):
        def convert(value: str, name=name) -> str:
            if not is_encrypted(value):
                return encrypt(new, value)
            sealed = _reseal(value, old, new, f"A secret in {name}")
            return value if sealed is None else sealed
        doc = store.read_doc(conn, name)
        sealed = _map(doc, convert)
        if sealed != doc:
            store.put_doc(conn, name, sealed, "system")
            changed += 1
        changed += _locations(conn, name, convert)
    return changed + _mfa_seeds(conn, old, new) + _mail_account(conn, old, new) + _link_tokens(conn, old, new)


def _link_tokens(conn: Connection, old: bytes | None, new: bytes) -> int:
    """Vuelve a cifrar el token de cada enlace para compartir, para que su dueño pueda seguir copiando su dirección (el
    enlace funciona igual sin esto: se busca por su hash)."""
    from ..db.repositories import share_links  # noqa: PLC0415
    changed = 0
    for row in share_links.tokens(conn):
        sealed = _reseal(row["token_enc"], old, new, "The address of a share link")
        if sealed is None:
            continue
        share_links.set_token(conn, row["id"], sealed)
        changed += 1
    conn.commit()
    return changed


def _mail_account(conn: Connection, old: bytes | None, new: bytes) -> int:
    """Vuelve a cifrar el refresh token de la cuenta que envía las notificaciones, si hay una conectada."""
    from ..db.repositories import state as state_repo  # noqa: PLC0415
    stored = state_repo.get(conn, MAIL_ACCOUNT_KEY) or {}
    token = stored.get("refresh_token")
    if not token:
        return 0
    sealed = encrypt(new, token) if not is_encrypted(token) else _reseal(token, old, new, "The mail account token")
    if sealed is None:
        return 0
    state_repo.put(conn, MAIL_ACCOUNT_KEY, {**stored, "refresh_token": sealed}, "system")
    return 1


def _mfa_seeds(conn: Connection, old: bytes | None, new: bytes) -> int:
    """Vuelve a cifrar las semillas de la verificación en dos pasos (van con la cuenta, no con un perfil)."""
    from ..db.repositories import mfa  # noqa: PLC0415
    changed = 0
    for row in mfa.secrets(conn):
        sealed = _reseal(row["secret"], old, new, "A two-step verification seed")
        if sealed is None:
            continue
        mfa.set_secret(conn, row["user_id"], sealed)
        changed += 1
    conn.commit()
    return changed
