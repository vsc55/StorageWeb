"""Almacenamiento en un servidor SFTP (SSH): Linux, NAS, hostings.

Usa ``paramiko`` (extra ``[sftp]``). Una conexión SSH por ubicación y proceso; cada hilo abre su propio
canal SFTP sobre ella (paramiko no admite operaciones simultáneas en un mismo canal). Si la conexión
se cae, se reabre en la siguiente operación.

La clave del servidor se comprueba con ``host_key`` (la línea de ``ssh-keyscan`` o la huella
``SHA256:…``). Sin ella se acepta cualquiera: cómodo para probar, pero expuesto a suplantaciones.
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import socket
import stat as statmod
import threading
from pathlib import Path

from ...i18n import _, _l
from ...settings.location_types import LocationSchema, Option
from . import waits
from .base import (BackendError, Connecting, Entry, Limits, RemoteBackend, clean_rel, join_rel, limits_of, name_of,
                   remove_tree)

LOST_SECONDS = 1             # lo que se espera a que paramiko dé por perdida una conexión que se ha caído
KEEPALIVE_SECONDS = 30       # así se nota que el servidor se ha ido aunque no se le esté pidiendo nada
# Cada fallo sale ya como el de su ubicación: sin esto, además, su traza en el registro cada vez que no contesta
logging.getLogger("paramiko.transport").setLevel(logging.CRITICAL)


def _error(exc: Exception) -> BackendError:
    if isinstance(exc, BackendError):
        return exc
    if isinstance(exc, PermissionError):
        return BackendError(_("The SFTP server denied the access: check the user, the key and the folder "
                              "permissions."))
    if any(cls.__name__ == "AuthenticationException" for cls in type(exc).__mro__):
        return BackendError(_("The SFTP server refused the user, the password or the key."))
    return BackendError(_("SFTP error: %(error)s", error=exc))


def host_key_matches(expected: str, key_type: str, key_bytes: bytes) -> bool:
    """``expected`` es «tipo base64 [comentario]» (ssh-keyscan) o «SHA256:huella» (ssh-keygen -l)."""
    expected = expected.strip()
    if expected.startswith("SHA256:"):
        digest = base64.b64encode(hashlib.sha256(key_bytes).digest()).decode().rstrip("=")
        return expected[7:].rstrip("=") == digest
    parts = expected.split()
    if len(parts) >= 3 and not parts[0].startswith(("ssh-", "ecdsa-")):
        parts = parts[1:]  # línea de known_hosts: «servidor tipo clave»
    return len(parts) >= 2 and parts[0] == key_type and parts[1] == base64.b64encode(key_bytes).decode()


def _client_class(paramiko, limits: Limits) -> type:
    """El cliente de paramiko, que cada mensaje lo espera lo que toca a lo que se está haciendo (``waits.py``): el suyo
    es uno solo para todo."""
    class Client(paramiko.SFTPClient):
        def _send_packet(self, *args):
            self.sock.settimeout(waits.seconds(limits))
            return super()._send_packet(*args)

        def _read_packet(self):
            self.sock.settimeout(waits.seconds(limits))
            return super()._read_packet()
    return Client


class SFTPSession:
    """Conexión SSH de una ubicación, con un cliente SFTP por hilo."""

    def __init__(self, location: dict, paramiko):
        self.location, self.paramiko = location, paramiko
        self._transport = None
        self._connecting = Connecting()
        self._local = threading.local()

    def _private_key(self):
        text = self.location.get("private_key") or ""
        if not text.strip():
            return None
        pk = self.paramiko
        passphrase = self.location.get("password") or None
        for cls in (pk.Ed25519Key, pk.ECDSAKey, pk.RSAKey):
            try:
                return cls.from_private_key(io.StringIO(text), password=passphrase)
            except (pk.SSHException, ValueError):
                continue
        raise BackendError(_("The SFTP private key could not be read (format or passphrase)."))

    def _connect(self):
        """Abre la conexión SSH y entra, con la clave privada o, sin ella, con la contraseña. La clave del servidor se
        mira antes de mandar nada: si no es la de ``host_key``, :class:`BackendError`. Sin ``host_key`` se acepta la
        que dé."""
        loc, pk = self.location, self.paramiko
        limits = limits_of(loc)
        # Dándole la dirección, paramiko conecta sin tiempo máximo
        transport = pk.Transport(waits.tell_when_sent(
            socket.create_connection((loc["host"], int(loc.get("port") or 22)), limits.connect_seconds)))
        try:
            return self._log_in(transport, waits.seconds(limits))
        except BaseException:
            transport.close()
            raise

    def _log_in(self, transport, timeout: float):
        loc = self.location
        transport.banner_timeout = transport.handshake_timeout = transport.auth_timeout = timeout
        transport.channel_timeout = timeout
        transport.start_client(timeout=timeout)
        transport.set_keepalive(KEEPALIVE_SECONDS)
        server_key = transport.get_remote_server_key()
        expected = loc.get("host_key") or ""
        if expected and not host_key_matches(expected, server_key.get_name(), server_key.asbytes()):
            raise BackendError(_("The key of the SFTP server does not match the configured one: it may be another "
                                 "server pretending to be it."))
        key = self._private_key()
        if key is not None:
            transport.auth_publickey(loc.get("username") or "", key)
        else:
            transport.auth_password(loc.get("username") or "", loc.get("password") or "")
        return transport

    def close(self) -> None:
        """Cierra la conexión (la de una prueba de algo sin guardar: ``backends.close_client``)."""
        transport, self._transport = self._transport, None
        if transport is not None:
            transport.close()

    def sftp(self):
        with self._connecting.alone():
            if self._transport is None or not self._transport.is_active():
                self._transport = self._connect()
                self._local = threading.local()
            transport, mine = self._transport, self._local
        mine.transport = transport
        client = getattr(mine, "client", None)
        if client is None or client.sock.closed:
            kind = _client_class(self.paramiko, limits_of(self.location))
            client = mine.client = kind.from_transport(transport)
        return client

    def settle(self) -> None:
        """Tras una caída en este hilo, espera a que paramiko dé la conexión por perdida: avisa antes a quien estaba
        esperando, y lo siguiente que se pidiera iría por la misma. Si solo se ha cerrado el canal, la conexión sigue
        para los demás."""
        transport = getattr(self._local, "transport", None)
        if transport is not None:
            transport.join(LOST_SECONDS)


class SFTPBackend(RemoteBackend):
    type = "sftp"
    schema = LocationSchema(
        credential_kinds=("password", "ssh_key"),
        type="sftp",
        windows_option=True,
        label=_l("SFTP (SSH)"),
        short_label="SFTP",
        icon="key",
        space="volume",
        description=_l("A Linux server over SSH, with a password or a key."),
        change_note=_l("Only the date and the size: a file is read again when either changes."),
        id_note=_l("SFTP gives no id per file: a moved or renamed file is recognised by its name (or folder), size "
                   "and date; if they do not match, it is read again."),
        hash_note=_l("SFTP does not give one: StorageWeb computes it by downloading the file."),
        doc="Servidor SFTP (SSH): Linux, NAS, hostings.",
        place_title=_l("Server"),
        extra="sftp",
        label_placeholder=_l("Files server"),
        name_placeholder="sftp",
        credentials_help=_l("With a private key, the password is its passphrase (if it has one)."),
        options=(
            Option("host", _l("Server"), "Nombre o IP del servidor.", required=True, placeholder="files.example.com"),
            Option("port", _l("Port"), "Puerto SSH (`22`).", kind="port", default=22),
            Option("path", _l("Folder"),
                   "Carpeta del servidor donde va todo: absoluta (`/srv/datos`) o relativa a la del usuario.",
                   kind="server_path", placeholder="/srv/storageweb",
                   help=_l("Absolute (/srv/files) or relative to the home folder of the user (empty = that folder).")),
            Option("host_key", _l("Server key"),
                   "Clave pública del servidor (línea de `ssh-keyscan`) o su huella `SHA256:…`. Vacía = se acepta "
                   "cualquiera (no recomendado).",
                   placeholder="ssh-ed25519 AAAAC3Nza…",
                   help=_l("Output of «ssh-keyscan server» or the SHA256 fingerprint. Empty = any key is accepted "
                           "(not recommended).")),
            Option("username", _l("User"), "Usuario.", section="credentials", required=True),
            Option("password", _l("Password"), "Contraseña, o la frase de la clave privada (secreto).",
                   kind="secret", section="credentials"),
            Option("private_key", _l("Private key"), "Clave privada (OpenSSH o PEM). Secreta.", kind="multiline",
                   section="credentials", placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"),
        ),
    )

    def __init__(self, client: SFTPSession, base: str, staging: Path, label: str = ""):
        super().__init__(staging)
        self.client, self.label = client, label
        self.absolute = base.startswith("/")
        self.base = clean_rel(base)

    @classmethod
    def connect(cls, location: dict):
        try:
            import paramiko  # noqa: PLC0415 (biblioteca opcional)
        except ImportError as exc:
            raise cls.missing_library("paramiko") from exc
        return SFTPSession(location, paramiko)

    @classmethod
    def create(cls, client, location: dict, base: str, staging: Path) -> SFTPBackend:
        root = location.get("path", "")
        joined = join_rel(root, base)
        return cls(client, ("/" if root.startswith("/") else "") + joined, staging, cls.address(location))

    @classmethod
    def address(cls, location: dict, path: str = "") -> str:
        root = location.get("path", "")
        rel = join_rel(root, path)
        port = int(location.get("port") or 22)
        where = f"{location['host']}" + (f":{port}" if port != 22 else "")
        user = f"{location['username']}@" if location.get("username") else ""
        home = "" if root.startswith("/") else "~/"  # absoluta o relativa a la carpeta del usuario
        return f"sftp://{user}{where}/{home}{rel}".rstrip("/")

    def describe(self) -> str:
        return self.label

    def _fail(self, exc: Exception) -> BackendError:
        return _error(exc)

    def _connection_lost(self) -> None:
        self.client.settle()

    def _p(self, rel: str) -> str:
        joined = join_rel(self.base, self._clean(rel))
        return ("/" + joined) if self.absolute else (joined or ".")

    def _sftp(self):
        try:
            return self.client.sftp()
        except BackendError:
            raise
        except Exception as exc:  # red, autenticación, SSH
            raise _error(exc) from exc

    def stat(self, rel: str) -> Entry | None:
        try:
            st = self._sftp().stat(self._p(rel))
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise _error(exc) from exc
        is_dir = statmod.S_ISDIR(st.st_mode or 0)
        return Entry(name_of(clean_rel(rel)), is_dir, 0 if is_dir else int(st.st_size or 0), float(st.st_mtime or 0))

    def listdir(self, rel: str) -> list[Entry]:
        try:
            items = self._sftp().listdir_attr(self._p(rel))
        except OSError as exc:
            raise _error(exc) from exc
        entries = []
        for item in items:
            if item.filename in (".", ".."):
                continue
            is_dir = statmod.S_ISDIR(item.st_mode or 0)
            entries.append(Entry(item.filename, is_dir, 0 if is_dir else int(item.st_size or 0),
                                 float(item.st_mtime or 0)))
        return entries

    def measure_space(self, dir_rel: str = "") -> dict | None:
        """``statvfs@openssh.com``: paramiko no la ofrece, se pide tal cual (``_request`` lleva años sin cambiar). Un
        servidor sin la extensión contesta con un error: entonces no se sabe (``None``)."""
        sftp = self._sftp()
        try:
            from paramiko.sftp import CMD_EXTENDED, CMD_EXTENDED_REPLY  # noqa: PLC0415 (extra opcional)
            kind, msg = sftp._request(CMD_EXTENDED, "statvfs@openssh.com", self._p(dir_rel))
        except (OSError, EOFError, AttributeError, ValueError):
            return None
        if kind != CMD_EXTENDED_REPLY:
            return None
        _bsize, frsize, blocks, _bfree, bavail = (msg.get_int64() for _ in range(5))
        total = frsize * blocks
        return {"total": total, "free": min(frsize * bavail, total)} if total > 0 else None

    def open(self, rel: str):
        entry = self._file_entry(rel)
        try:
            return self._sftp().open(self._p(rel), "rb"), entry.size, entry.mtime
        except OSError as exc:
            raise _error(exc) from exc

    def mkdir(self, rel: str) -> None:
        if self.exists(rel):
            raise FileExistsError(rel)
        try:
            self._sftp().mkdir(self._p(rel))
        except OSError as exc:
            raise _error(exc) from exc

    def _move(self, rel: str, new_rel: str, entry: Entry) -> None:
        try:
            self._sftp().rename(self._p(rel), self._p(new_rel))
        except OSError as exc:
            raise _error(exc) from exc

    def _replace(self, rel: str, new_rel: str) -> None:
        sftp = self._sftp()
        try:
            try:
                sftp.posix_rename(self._p(rel), self._p(new_rel))
            except OSError:          # una extensión de OpenSSH: no todos los servidores la tienen
                self._swap(rel, new_rel, lambda old, new: sftp.rename(self._p(old), self._p(new)))
        except OSError as exc:
            raise _error(exc) from exc

    def delete(self, rel: str) -> None:
        entry = self._existing(rel)
        sftp = self._sftp()
        try:
            if entry.is_dir:
                remove_tree(clean_rel(rel), self.listdir, lambda r: sftp.remove(self._p(r)),
                            lambda r: sftp.rmdir(self._p(r)))
            else:
                sftp.remove(self._p(rel))
        except OSError as exc:
            raise _error(exc) from exc

    def _send(self, local: Path, rel: str) -> None:
        try:
            self._sftp().put(str(local), self._p(rel))
        except OSError as exc:
            raise _error(exc) from exc

    def ensure_root(self, is_home: bool = False) -> None:
        sftp = self._sftp()
        built = ""
        for part in self.base.split("/") if self.base else []:
            built = join_rel(built, part)
            path = ("/" + built) if self.absolute else built
            try:
                sftp.stat(path)
            except FileNotFoundError:
                try:
                    sftp.mkdir(path)
                except OSError as exc:
                    raise _error(exc) from exc
            except OSError as exc:
                raise _error(exc) from exc
