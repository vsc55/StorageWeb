"""Almacenamiento en un servidor FTP o FTPS (FTP con TLS): NAS, hostings, equipos antiguos.

Usa ``ftplib`` (biblioteca estándar, sin dependencias). FTP no permite varias operaciones a la vez por
conexión, así que cada operación tiene la suya (modo pasivo): una que haya quedado libre (``idle.py``) o una nueva.
Para listar usa ``MLSD`` y, si el servidor
no lo tiene, ``NLST`` preguntando por cada nombre. Las descargas usan ``REST`` para empezar donde haga
falta (descargas reanudadas, vídeo).

Con ``tls`` (recomendado) la sesión y los datos van cifrados (FTPS explícito). ``tls_verify``
comprueba el certificado; desactívalo solo con certificados propios de un NAS.
"""
from __future__ import annotations

import ftplib
import io
import posixpath
import ssl
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ...i18n import _, _l
from ...settings.location_types import LocationSchema, Option
from . import waits
from .base import (BackendError, Entry, RangedReader, RemoteBackend, certificate_error, clean_rel, join_rel, limits_of,
                   name_of, remove_tree)
from .idle import IdleConnections
from ...tls import client_context

SURE_SECONDS = 5         # una que lleva parada más que esto se comprueba antes de usarla
FAREWELL_SECONDS = 2     # lo que se espera a que el servidor dé por acabada una descarga

def _error(exc: Exception) -> BackendError:
    if isinstance(exc, BackendError):
        return exc
    text = str(exc)
    if isinstance(exc, ssl.SSLCertVerificationError):
        return certificate_error(exc)
    if isinstance(exc, ftplib.error_perm) and text[:3] in ("530", "532"):
        return BackendError(_("The FTP server refused the user or the password."))
    if isinstance(exc, ftplib.error_perm) and text[:3] == "550":
        return BackendError(_("The FTP server denied the access to the folder: %(error)s", error=text))
    return BackendError(_("FTP error: %(error)s", error=text or exc.__class__.__name__))


def _mtime(value: str) -> float:
    """``YYYYMMDDHHMMSS[.sss]`` (MLSD/MDTM, en UTC) → marca de tiempo."""
    try:
        return datetime.strptime(value[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


class FTPConnector:
    """Abre conexiones a una ubicación. ``ftp_class`` se puede sustituir (tests)."""

    def __init__(self, location: dict, ftp_class=None, tls_class=None):
        self.location = location
        self.ftp_class = ftp_class or ftplib.FTP
        self.tls_class = tls_class or ftplib.FTP_TLS
        self.limits = limits_of(location)
        self.idle = IdleConnections(_hang_up)

    def open(self):
        """Una sesión: la que haya libre o una nueva. Al acabar, :meth:`give_back` o :meth:`discard`."""
        context = client_context(self.location.get("tls_verify", True)) if self.location.get("tls") else None
        while found := self.idle.take(context):
            ftp, idle_seconds = found
            if idle_seconds < SURE_SECONDS or self._alive(ftp):
                self._wait(ftp)
                return ftp
            self.discard(ftp)
        return self._connect(context)

    def _connect(self, context):
        loc, limits = self.location, self.limits
        ftp = self.tls_class(context=context) if context is not None else self.ftp_class()
        try:
            ftp.connect(loc["host"], int(loc.get("port") or 21), timeout=limits.connect_seconds)
            self._wait(ftp)
            ftp.login(loc.get("username") or "anonymous", loc.get("password") or "")
            if context is not None:
                ftp.prot_p()
        except BaseException:
            _hang_up(ftp)
            raise
        ftp.set_pasv(True)
        return ftp

    def _wait(self, ftp) -> None:
        """Lo que espera esta sesión, para lo que se está haciendo ahora."""
        ftp.timeout = waits.seconds(self.limits)              # el de las conexiones de datos
        ftp.sock.settimeout(ftp.timeout)

    def _alive(self, ftp) -> bool:
        try:
            ftp.sock.settimeout(self.limits.connect_seconds)
            ftp.voidcmd("NOOP")
        except (OSError, EOFError, ftplib.Error):
            return False
        return True

    def give_back(self, ftp) -> None:
        """La sesión acabó bien: en su carpeta y sin respuestas pendientes."""
        if ftp.sock is None:
            return
        self.idle.give(ftp, getattr(ftp, "context", None) if self.location.get("tls") else None)

    def discard(self, ftp) -> None:
        """La sesión falló: esa no vale, y las que estén libres seguramente tampoco."""
        _hang_up(ftp)
        self.idle.close()

    def close(self) -> None:
        self.idle.close()

    @contextmanager
    def session(self):
        try:
            ftp = self.open()
        except BackendError:
            raise
        except (OSError, EOFError, ftplib.Error) as exc:
            raise _error(exc) from exc
        clean = False
        try:
            yield ftp
            clean = True
        except (FileExistsError, FileNotFoundError):         # lo dice StorageWeb, entre una orden y otra
            clean = True
            raise
        except ftplib.error_perm as exc:                     # el servidor ha dicho que no, y sigue ahí
            clean = True
            raise _error(exc) from exc
        except (EOFError, ftplib.Error, ConnectionError, TimeoutError, ssl.SSLError) as exc:
            raise _error(exc) from exc
        finally:
            if clean:
                self.give_back(ftp)
            else:
                self.discard(ftp)


def _hang_up(ftp) -> None:
    """Cierra la sesión despidiéndose, sin esperar la respuesta."""
    try:
        if ftp.sock is not None:
            ftp.putcmd("QUIT")
    except (OSError, EOFError, ftplib.Error):
        pass
    try:
        ftp.close()
    except OSError:
        pass


def _is_dir(ftp, path: str) -> bool:
    """Si ``path`` es una carpeta (CWD), sin cambiar la carpeta actual de la sesión."""
    here = ftp.pwd()
    try:
        ftp.cwd(path)
    except ftplib.error_perm:
        return False
    try:
        ftp.cwd(here)
    except ftplib.error_perm:       # se ha quedado en otra carpeta: con rutas relativas, no puede usarla nadie más
        ftp.close()
        raise
    return True


class _Download:
    """Lectura de los ``left`` bytes de un ``RETR``. Su sesión queda libre si se leyó entero; a medias, se cierra."""

    def __init__(self, client: FTPConnector, ftp, sock, left: int):
        self.client, self.ftp, self.sock, self.left = client, ftp, sock, left
        self.stream = sock.makefile("rb")

    def read(self, n: int = -1) -> bytes:
        data = self.stream.read(n)
        self.left -= len(data)
        return data

    def close(self) -> None:
        clean = self.left == 0 and self._ended()
        for closer in (self.stream.close, self.sock.close):
            try:
                closer()
            except OSError:
                pass
        if clean:
            self.client.give_back(self.ftp)
        else:
            _hang_up(self.ftp)

    def _ended(self) -> bool:
        """Si el servidor también la da por acabada (``226``)."""
        try:
            self.sock.settimeout(FAREWELL_SECONDS)
            self.ftp.sock.settimeout(FAREWELL_SECONDS)
            if self.stream.read(1):
                return False
            self.ftp.voidresp()
        except (OSError, EOFError, ftplib.Error):
            return False
        return True


class FTPBackend(RemoteBackend):
    type = "ftp"
    schema = LocationSchema(
        credential_kinds=("password",),
        type="ftp",
        windows_option=True,
        label=_l("FTP / FTPS"),
        short_label="FTP",
        icon="ftp",
        description=_l("An FTP server; better with TLS (FTPS)."),
        stable_id="sometimes",
        change_note=_l("Only the date and the size: a file is read again when either changes."),
        id_note=_l("Some servers give an id per file in the listing («unique»); with it, a moved or renamed file is "
                   "followed without reading it again. Without it, it is recognised by its name, size and date."),
        hash_note=_l("FTP does not give one in the listing: StorageWeb computes it by downloading the file."),
        doc="Servidor FTP o FTPS (FTP con TLS). Sin dependencias.",
        place_title=_l("Server"),
        label_placeholder=_l("Files server"),
        name_placeholder="ftp",
        credentials_help=_l("Empty user = anonymous access."),
        options=(
            Option("host", _l("Server"), "Nombre o IP del servidor.", required=True, placeholder="ftp.example.com"),
            Option("port", _l("Port"), "Puerto (`21`).", kind="port", default=21),
            Option("path", _l("Folder"),
                   "Carpeta del servidor donde va todo: absoluta (`/datos`) o relativa a la del usuario.",
                   kind="server_path", placeholder="/storageweb",
                   help=_l("Absolute (/srv/files) or relative to the home folder of the user (empty = that folder).")),
            Option("tls", _l("Encrypt with TLS (FTPS)"), "Usar FTPS explícito (`AUTH TLS`): sesión y datos cifrados.",
                   kind="bool", default=True,
                   help=_l("Recommended. Without it the password and the files travel in clear text.")),
            Option("tls_verify", _l("Check the certificate"),
                   "Comprobar el certificado TLS del servidor. Desactívalo solo con certificados propios.",
                   kind="bool", default=True,
                   help=_l("Turn it off only for servers with their own certificate (many NAS).")),
            Option("username", _l("User"), "Usuario (vacío = anónimo).", section="credentials"),
            Option("password", _l("Password"), "Contraseña (secreto).", kind="secret", section="credentials"),
        ),
    )

    def __init__(self, client: FTPConnector, base: str, staging: Path, label: str = ""):
        super().__init__(staging)
        self.client, self.label = client, label
        self.absolute = base.startswith("/")
        self.base = clean_rel(base)

    @classmethod
    def connect(cls, location: dict):
        return FTPConnector(location)

    @classmethod
    def create(cls, client, location: dict, base: str, staging: Path) -> FTPBackend:
        root = location.get("path", "")
        return cls(client, ("/" if root.startswith("/") else "") + join_rel(root, base), staging,
                   cls.address(location))

    @classmethod
    def address(cls, location: dict, path: str = "") -> str:
        root = location.get("path", "")
        port = int(location.get("port") or 21)
        scheme = "ftps" if location.get("tls") else "ftp"
        where = location["host"] + (f":{port}" if port != 21 else "")
        user = f"{location['username']}@" if location.get("username") else ""
        home = "" if root.startswith("/") else "~/"  # absoluta o relativa a la carpeta del usuario
        return f"{scheme}://{user}{where}/{home}{join_rel(root, path)}".rstrip("/")

    def describe(self) -> str:
        return self.label

    def _fail(self, exc: Exception) -> BackendError:
        return _error(exc)

    def _p(self, rel: str) -> str:
        joined = join_rel(self.base, self._clean(rel))
        return ("/" + joined) if self.absolute else joined

    def _dir(self, rel: str) -> str:
        return self._p(rel) or ("/" if self.absolute else ".")

    # ------------------------------------------------------------------ listados
    def _entries(self, ftp, rel: str) -> list[Entry]:
        """Lo que hay en la carpeta, con ``MLSD``; si el servidor no lo tiene, con ``NLST`` (:meth:`_entries_nlst`).
        Cualquier otro error de permiso sigue su camino."""
        path = self._dir(rel)
        try:
            items = list(ftp.mlsd(path, facts=["type", "size", "modify", "unique"]))
        except ftplib.error_perm as exc:
            if str(exc)[:3] not in ("500", "501", "502", "504"):  # no es «MLSD no existe»
                raise
            return self._entries_nlst(ftp, path)
        entries = []
        for name, facts in items:
            kind = facts.get("type", "").lower()
            if kind in ("cdir", "pdir") or name in (".", ".."):
                continue
            is_dir = kind == "dir"
            entries.append(Entry(posixpath.basename(name.rstrip("/")), is_dir,
                                 0 if is_dir else int(facts.get("size") or 0), _mtime(facts.get("modify", "")),
                                 # «unique» (RFC 3659): el id del archivo en el servidor, si lo da (dispositivo + inodo)
                                 storage_id=str(facts.get("unique") or "")[:80]))
        return entries

    def _entries_nlst(self, ftp, path: str) -> list[Entry]:
        """Servidores sin MLSD: nombres con NLST y, por cada uno, si es carpeta (CWD) o su tamaño (SIZE)."""
        entries = []
        for name in ftp.nlst(path):
            waits.go_on()
            base = posixpath.basename(name.rstrip("/"))
            if base in (".", ".."):
                continue
            full = posixpath.join(path, base)
            if _is_dir(ftp, full):
                entries.append(Entry(base, True))
                continue
            size = 0
            mtime = 0.0
            try:
                ftp.voidcmd("TYPE I")
                size = int(ftp.size(full) or 0)
                mtime = _mtime(ftp.voidcmd(f"MDTM {full}").split()[-1])
            except ftplib.error_perm:
                pass
            entries.append(Entry(base, False, size, mtime))
        return entries

    def _stat(self, ftp, rel: str) -> Entry | None:
        rel = clean_rel(rel)
        if not rel:
            return Entry("", True) if _is_dir(ftp, self._dir("")) else None
        parent, name = posixpath.dirname(rel), name_of(rel)
        try:
            found = self._entries(ftp, parent)
        except ftplib.error_perm:
            return None  # la carpeta de arriba no existe
        return next((e for e in found if e.name == name), None)

    # ------------------------------------------------------------------ interfaz
    def stat(self, rel: str) -> Entry | None:
        with self.client.session() as ftp:
            return self._stat(ftp, rel)

    def listdir(self, rel: str) -> list[Entry]:
        with self.client.session() as ftp:
            return self._entries(ftp, rel)

    def open(self, rel: str):
        entry = self._file_entry(rel)
        path = self._p(rel)

        def fetch(pos: int):
            with self._opening() as ftp:
                ftp.voidcmd("TYPE I")
                return _Download(self.client, ftp, ftp.transfercmd(f"RETR {path}", rest=pos or None), entry.size - pos)
        return io.BufferedReader(RangedReader(fetch, entry.size), 256 * 1024), entry.size, entry.mtime

    @contextmanager
    def _opening(self):
        """Una sesión que se queda la descarga; si no llega a empezar, se cierra."""
        ftp = None
        try:
            ftp = self.client.open()
            yield ftp
        except (OSError, EOFError, ftplib.Error) as exc:
            if ftp is not None:
                self.client.discard(ftp)
            raise _error(exc) from exc

    def mkdir(self, rel: str) -> None:
        with self.client.session() as ftp:
            if self._stat(ftp, rel) is not None:
                raise FileExistsError(rel)
            ftp.mkd(self._p(rel))

    def _move(self, rel: str, new_rel: str, entry: Entry) -> None:
        with self.client.session() as ftp:
            ftp.rename(self._p(rel), self._p(new_rel))

    def _replace(self, rel: str, new_rel: str) -> None:
        with self.client.session() as ftp:
            def rename(old: str, new: str) -> None:
                ftp.rename(self._p(old), self._p(new))
            try:
                rename(rel, new_rel)
            except ftplib.error_perm:       # los de Windows no renombran encima de otro
                self._swap(rel, new_rel, rename)

    def delete(self, rel: str) -> None:
        with self.client.session() as ftp:
            entry = self._stat(ftp, rel)
            if entry is None:
                raise FileNotFoundError(rel)
            if entry.is_dir:
                remove_tree(clean_rel(rel), lambda r: self._entries(ftp, r), lambda r: ftp.delete(self._p(r)),
                            lambda r: ftp.rmd(self._p(r)))
            else:
                ftp.delete(self._p(rel))

    def _send(self, local: Path, rel: str) -> None:
        with self.client.session() as ftp, open(local, "rb") as src:
            ftp.voidcmd("TYPE I")               # lo de ``storbinary``, que no deja tocar la conexión de datos
            with waits.tell_when_sent(ftp.transfercmd(f"STOR {self._p(rel)}")) as data:
                while chunk := src.read(256 * 1024):
                    data.sendall(chunk)
                if isinstance(data, ssl.SSLSocket):
                    data.unwrap()
            ftp.voidresp()

    def ensure_root(self, is_home: bool = False) -> None:
        with self.client.session() as ftp:
            built = ""
            for part in self.base.split("/") if self.base else []:
                built = join_rel(built, part)
                path = ("/" + built) if self.absolute else built
                if not _is_dir(ftp, path):
                    ftp.mkd(path)
