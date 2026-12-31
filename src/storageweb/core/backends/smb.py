"""Almacenamiento en un recurso compartido SMB (Windows, Samba, NAS) sin montarlo en el sistema.

Usa ``smbclient`` de la biblioteca ``smbprotocol`` (extra ``[smb]``): rutas UNC
``\\\\servidor\\recurso\\carpeta``. Cada ubicación tiene su propia conexión, aunque dos lleven al mismo servidor
(:class:`SMBClient`).
"""
from __future__ import annotations

import errno
import functools
import shutil
import stat as statmod
from pathlib import Path

from ...fsutil import COPY_BLOCK
from ...i18n import _, _l
from ...settings.location_types import LocationSchema, Option
from ..safe_paths import check_short_names, check_windows_parts
from . import waits
from .base import (BackendError, Connecting, Entry, Limits, RemoteBackend, clean_rel, join_rel, limits_of, name_of,
                   remove_tree)


def _error(exc: Exception) -> BackendError:
    if isinstance(exc, BackendError):
        return exc
    if isinstance(exc, PermissionError):
        return BackendError(_("The SMB server denied the access: check the user, the password and the share permissions."))
    return BackendError(_("SMB error: %(error)s", error=exc))


def _hung_up(exc: Exception) -> bool:
    """El servidor ha cerrado: el hilo de la biblioteca cierra el socket, y quien iba a escribir en él se encuentra un
    descriptor que ya no existe (Linux) o que ya no es un socket (Windows)."""
    return isinstance(exc, OSError) and exc.errno in (errno.EBADF, errno.ENOTSOCK)


def _timed_out(exc: Exception) -> bool:
    """La biblioteca no tiene un error propio para una espera agotada: solo se sabe por el texto."""
    return type(exc).__name__ == "SMBException" and "timeout" in str(exc).lower()


def _answer_within(connection, limits: Limits) -> None:
    """Que ``connection`` espere cada respuesta lo que toca a lo que se está haciendo (``waits.py``): la biblioteca, sin
    decírselo, no se cansa."""
    receive = getattr(connection, "receive", None)
    if receive is None or getattr(receive, "limits", None) is not None:
        return

    def receive_within(request, wait=True, timeout=None, resolve_symlinks=True):
        seconds = timeout or waits.seconds(limits)
        try:
            return receive(request, wait=wait, timeout=seconds, resolve_symlinks=resolve_symlinks)
        except Exception as exc:
            if _timed_out(exc):
                raise TimeoutError(f"no answer in {seconds:.0f} s") from exc
            raise
    receive_within.limits = limits
    connection.receive = receive_within


class SMBClient:
    """Las operaciones de ``smbclient`` para **una** ubicación, cada una con su conexión, su puerto y sus datos.

    La biblioteca guarda las conexiones en una lista común a todo el proceso, por servidor, y una operación a la que no
    se le dice con qué datos va coge lo que encuentra. Aquí la lista es de la ubicación y los datos van siempre, también
    cuando la conexión se cae y hay que abrir otra."""

    _OPERATIONS = frozenset({"stat", "scandir", "stat_volume", "open_file", "mkdir", "makedirs", "rename", "replace",
                             "remove", "rmdir"})

    def __init__(self, module, location: dict):
        self._module, self._host = module, location["host"]
        self._connecting = Connecting()
        # encrypt: exigirlo o dejar que lo decida el servidor; «False» falla si es él quien lo exige
        self._options = {"username": location.get("username") or None, "password": location.get("password") or None,
                         "port": int(location.get("port") or 445), "encrypt": bool(location.get("encrypt")) or None,
                         "connection_cache": {}}
        self._limits = limits_of(location)

    def connect(self) -> None:
        """Abre la conexión y la sesión, si no lo están ya. De una en una: varias operaciones a la vez abren una."""
        with self._connecting.alone():
            try:
                self._module.register_session(self._host, **self._options,
                                              connection_timeout=self._limits.connect_seconds)
            except Exception as exc:
                if _timed_out(exc):
                    raise TimeoutError(f"no answer in {self._limits.connect_seconds} s") from exc
                if _hung_up(exc):
                    raise ConnectionAbortedError("the server closed the connection") from exc
                raise
            for connection in self._options["connection_cache"].values():
                _answer_within(connection, self._limits)

    def __getattr__(self, name: str):
        if name not in self._OPERATIONS:
            raise AttributeError(name)
        return functools.partial(self._run, getattr(self._module, name))

    def _run(self, operation, *args, **kwargs):
        try:
            self.connect()
        except Exception as exc:
            raise _error(exc) from exc
        try:
            return operation(*args, **kwargs, **self._options)
        except TimeoutError:
            self._hang_up()
            raise
        except OSError as exc:
            if _hung_up(exc):
                raise ConnectionAbortedError("the server closed the connection") from exc
            raise

    def _hang_up(self) -> None:
        """Deja una conexión que no contesta, para abrir otra la próxima vez. Sin despedirse: sería esperarla más."""
        lost, self._options["connection_cache"] = self._options["connection_cache"], {}
        for connection in lost.values():
            try:
                connection.transport.close()
            except (OSError, AttributeError):
                pass

    def close(self) -> None:
        self._module.reset_connection_cache(fail_on_error=False, connection_cache=self._options["connection_cache"])


class SMBBackend(RemoteBackend):
    type = "smb"
    schema = LocationSchema(
        credential_kinds=("password",),
        type="smb",
        label=_l("SMB (Windows, Samba, NAS)"),
        short_label="SMB",
        icon="nas",
        space="volume",
        description=_l("A shared folder on the network: a NAS or a Windows server."),
        stable_id="yes",
        change_note=_l("Only the date and the size: a file is read again when either changes."),
        id_note=_l("The server gives each file an id that stays the same when it is moved or renamed: it is followed "
                   "without reading it again."),
        hash_note=_l("SMB does not give one: StorageWeb computes it by reading the file over the network."),
        doc="Recurso compartido de Windows, Samba o un NAS, sin montarlo en el sistema.",
        place_title=_l("Share"),
        extra="smb",
        label_placeholder=_l("Office NAS"),
        name_placeholder="nas",
        options=(
            Option("host", _l("Server"), "Nombre o IP del servidor.", required=True, placeholder="nas.example.local"),
            Option("port", _l("Port"), "Puerto (`445`).", kind="port", default=445),
            Option("share", _l("Share"), "Recurso compartido (`datos` en `\\\\nas\\datos`).", required=True,
                   placeholder="files"),
            Option("path", _l("Folder"), "Carpeta dentro del recurso donde va todo (vacía = su raíz).", kind="path",
                   placeholder="storageweb",
                   help=_l("Folder inside the share where everything goes (empty = the whole share).")),
            Option("encrypt", _l("Encrypt the traffic (SMB 3)"), "Exigir cifrado SMB 3.", kind="bool", default=True),
            Option("username", _l("User"), "Usuario (`DOMINIO\\usuario` o `usuario@dominio`).",
                   section="credentials", placeholder="DOMAIN\\storageweb"),
            Option("password", _l("Password"), "Contraseña (secreto: nunca se muestra en la web).", kind="secret",
                   section="credentials"),
        ),
    )

    @classmethod
    def connect(cls, location: dict):
        try:
            import smbclient  # noqa: PLC0415 (biblioteca opcional)
        except ImportError as exc:
            raise cls.missing_library("smbprotocol") from exc
        return SMBClient(smbclient, location)

    @classmethod
    def create(cls, client, location: dict, base: str, staging: Path) -> SMBBackend:
        return cls(client, location["host"], location["share"], join_rel(location.get("path", ""), base), staging)

    @classmethod
    def address(cls, location: dict, path: str = "") -> str:
        rel = join_rel(location.get("path", ""), path).replace("/", "\\")
        return f"\\\\{location['host']}\\{location['share']}\\{rel}".rstrip("\\")

    def __init__(self, client, host: str, share: str, base: str, staging: Path):
        super().__init__(staging)
        self.client, self.host, self.share = client, host, share
        self.base = clean_rel(base)

    def describe(self) -> str:
        return f"\\\\{self.host}\\{self.share}\\{self.base.replace('/', chr(92))}".rstrip("\\")

    def _fail(self, exc: Exception) -> BackendError:
        return _error(exc)

    def _unc(self, rel: str) -> str:
        own = [p for p in clean_rel(rel).split("/") if p]
        parts = [p for p in join_rel(self.base, "/".join(own)).split("/") if p]
        # Al otro lado hay un Windows (o un Samba con flujos): «a.txt::$DATA», «a.txt.» o «CON» no son lo que parecen,
        # y un nombre corto 8.3 abriría el largo (solo en lo pedido: la carpeta base la pone el administrador)
        check_windows_parts(parts)
        check_short_names(own)
        return "\\".join([f"\\\\{self.host}", self.share, *parts])

    def stat(self, rel: str) -> Entry | None:
        try:
            st = self.client.stat(self._unc(rel))
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as exc:
            if getattr(exc, "errno", None) == 2:  # ENOENT de smbprotocol (SMBOSError)
                return None
            raise _error(exc) from exc
        is_dir = statmod.S_ISDIR(st.st_mode)
        return Entry(name_of(clean_rel(rel)), is_dir, 0 if is_dir else st.st_size, st.st_mtime)

    def listdir(self, rel: str) -> list[Entry]:
        entries = []
        try:
            for item in self.client.scandir(self._unc(rel)):
                if item.name in (".", ".."):
                    continue
                is_dir = item.is_dir()
                st = item.stat()
                # El File ID del servidor (FileIdFullDirectoryInformation): sigue igual al mover o renombrar
                try:
                    storage_id = str(item.inode() or "")
                except (AttributeError, OSError):
                    storage_id = ""
                entries.append(Entry(item.name, is_dir, 0 if is_dir else st.st_size, st.st_mtime,
                                     storage_id=storage_id if storage_id != "0" else ""))
        except OSError as exc:
            raise _error(exc) from exc
        return entries

    def measure_space(self, dir_rel: str = "") -> dict | None:
        try:
            got = self.client.stat_volume(self._unc(dir_rel))
        except OSError as exc:
            raise _error(exc) from exc
        total, free = int(got.total_size), int(got.caller_available_size)
        return {"total": total, "free": min(free, total)} if total > 0 else None

    def open(self, rel: str):
        entry = self._file_entry(rel)
        try:
            return self.client.open_file(self._unc(rel), mode="rb"), entry.size, entry.mtime
        except OSError as exc:
            raise _error(exc) from exc

    def mkdir(self, rel: str) -> None:
        if self.exists(rel):
            raise FileExistsError(rel)
        try:
            self.client.mkdir(self._unc(rel))
        except OSError as exc:
            raise _error(exc) from exc

    def _move(self, rel: str, new_rel: str, entry: Entry) -> None:
        try:
            self.client.rename(self._unc(rel), self._unc(new_rel))
        except OSError as exc:
            raise _error(exc) from exc

    def _replace(self, rel: str, new_rel: str) -> None:
        try:
            self.client.replace(self._unc(rel), self._unc(new_rel))
        except OSError as exc:
            raise _error(exc) from exc

    def delete(self, rel: str) -> None:
        entry = self._existing(rel)
        try:
            if entry.is_dir:
                remove_tree(clean_rel(rel), self.listdir, lambda r: self.client.remove(self._unc(r)),
                            lambda r: self.client.rmdir(self._unc(r)))
            else:
                self.client.remove(self._unc(rel))
        except OSError as exc:
            raise _error(exc) from exc

    def _send(self, local: Path, rel: str) -> None:
        try:
            with open(local, "rb") as src, self.client.open_file(self._unc(rel), mode="wb") as dst:
                shutil.copyfileobj(src, dst, COPY_BLOCK)
        except OSError as exc:
            raise _error(exc) from exc

    def ensure_root(self, is_home: bool = False) -> None:
        try:
            self.client.makedirs(self._unc(""), exist_ok=True)
        except OSError as exc:
            raise _error(exc) from exc
