"""Almacenamiento en un servidor WebDAV: Nextcloud, ownCloud, SharePoint, NAS (Synology, QNAP…).

Sin dependencias: HTTP con ``urllib``, por las conexiones que hayan quedado libres (``idle.py``). ``PROPFIND`` para
consultar y listar, ``GET`` con ``Range`` para leer desde cualquier posición, ``PUT``, ``MKCOL``, ``MOVE`` y ``DELETE``
para el resto. Autenticación básica sobre HTTPS (en Nextcloud, mejor con una contraseña de aplicación).

Dirección de ejemplo en Nextcloud: ``https://nube.empresa.es/remote.php/dav/files/<usuario>/``.
"""
from __future__ import annotations

import base64
import http.client
import io
import posixpath
import secrets
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

from ... import xmlsafe
from ...i18n import _, _l
from ...settings.location_types import LocationSchema, Option
from ..safe_paths import UPLOAD_TMP_PREFIX
from . import waits
from .base import (BackendError, Entry, RangedReader, RemoteBackend, certificate_error, clean_rel, join_rel,
                   limits_of, name_of)
from .idle import IdleConnections
from ...tls import NoRedirect, client_context

DAV = "{DAV:}"
# getetag: la marca de cambio; oc:fileid y oc:checksums (Nextcloud, ownCloud): el id que sobrevive a mover y la huella
# que envió el cliente. Un servidor que no las tiene las contesta con 404 en su propstat (se ignoran)
PROPFIND_BODY = (b'<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">'
                 b"<d:prop><d:resourcetype/><d:getcontentlength/><d:getlastmodified/><d:getetag/><oc:fileid/>"
                 b"<oc:checksums/></d:prop></d:propfind>")
OC = "{http://owncloud.org/ns}"
CHECKSUM_KINDS = ("SHA256", "SHA1", "MD5")       # la mejor que dé, en este orden
# Lo que se puede pedir otra vez si la conexión que había libre se cierra sin contestar: solo leer. Un MOVE o un DELETE
# puede haberse hecho, así que va en una conexión nueva
REPEATABLE = {"GET", "HEAD", "PROPFIND"}
SKIP_BYTES = 256 * 1024
QUOTA_BODY = (b'<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop>'
              b"<d:quota-available-bytes/><d:quota-used-bytes/></d:prop></d:propfind>")


class WebDAVError(Exception):
    def __init__(self, status: int, reason: str = ""):
        super().__init__(f"HTTP {status} {reason}".strip())
        self.status = status


class NameRefused(BackendError):
    """El servidor no deja escribir con el nombre temporal."""


def _error(exc: Exception) -> BackendError:
    if isinstance(exc, BackendError):
        return exc
    status = getattr(exc, "status", None)
    if status in (401, 403):
        return BackendError(_("The WebDAV server denied the access: check the user, the password and the "
                              "address."))
    if status == 507:
        return BackendError(_("The WebDAV server has no space left."))
    if status is not None and 300 <= status < 400:
        return BackendError(_("The WebDAV server redirects to another address: write the final one in the location."))
    return BackendError(_("WebDAV error: %(error)s", error=exc))


class Response:
    """``body``: bytes o fichero para leer. ``conn``: la conexión por la que llega, que queda libre al cerrar."""

    def __init__(self, status: int, headers: dict, body, conn: _Connection | None = None):
        self.status, self.headers, self.body, self.conn = status, headers, body, conn

    def read(self, n: int = -1) -> bytes:
        return self.body.read(n) if hasattr(self.body, "read") else self.body

    def close(self) -> None:
        if self.conn is not None:
            self.conn.done(self.body)
        elif hasattr(self.body, "close"):
            self.body.close()


class _Connection:
    """Lo que ``urllib`` toma por una conexión nueva (``http.client.HTTPConnection``): una que estaba libre, si la hay.
    ``urllib`` las cierra siempre; aquí decide :meth:`done`."""

    sock = None                              # para urllib no hay nada que cerrar

    def __init__(self, idle: IdleConnections, seconds: float):
        self.idle, self.seconds = idle, seconds
        self.conn = self.answer = None

    def to(self, kind: type, host: str, **options) -> _Connection:
        """``kind`` y lo demás: con qué abriría ``urllib`` la suya."""
        self.kind, self.host, self.options, self.tunnel = kind, host, options, None
        return self

    def set_debuglevel(self, _level: int) -> None:
        pass

    def set_tunnel(self, host: str, port: int | None = None, headers: dict | None = None) -> None:
        self.tunnel = (host, port, headers)

    @property
    def key(self) -> tuple:
        return self.kind, self.host, self.tunnel and self.tunnel[0], self.options.get("context")

    def request(self, method: str, url: str, body=None, headers: dict | None = None, **options) -> None:
        asked = (method, url, body, {name: value for name, value in headers.items() if name != "Connection"})
        found = self.idle.take(self.key) if method in REPEATABLE else None
        if found:
            self.conn = found[0]
            self.conn.sock.settimeout(self.seconds)
            try:
                self.conn.request(*asked, **options)
                self.answer = self.conn.getresponse()
                return
            except ConnectionError:          # se cerró justo ahora
                self.close()
        self.conn = self._new()
        self.conn.request(*asked, **options)

    def _new(self) -> http.client.HTTPConnection:
        """``urllib`` tiene un solo tiempo máximo, que aquí es el de conectar; una vez conectado vale
        ``seconds``."""
        conn = self.kind(self.host, **self.options)
        if self.tunnel:
            conn.set_tunnel(self.tunnel[0], self.tunnel[1], headers=self.tunnel[2])
        try:
            conn.connect()
        except BaseException:
            conn.close()
            raise
        waits.tell_when_sent(conn.sock).settimeout(self.seconds)
        return conn

    def getresponse(self) -> http.client.HTTPResponse:
        return self.answer or self.conn.getresponse()

    def close(self) -> None:
        """Ha fallado: esa no vale, y las que estén libres seguramente tampoco."""
        if self.conn is not None:
            self.conn.close()
        self.idle.close()

    def done(self, answer: http.client.HTTPResponse) -> None:
        """Se ha acabado con la respuesta. Si se leyó entera y el servidor no cierra, la conexión queda libre."""
        whole = answer.isclosed()
        answer.close()
        if whole and self.conn.sock is not None:
            self.idle.give(self.conn, self.key)
        else:
            self.conn.close()


def _whole(answer: http.client.HTTPResponse) -> bytes:
    """La respuesta entera, según va llegando: la de una carpeta grande puede tardar, y se mira si queda tiempo."""
    parts = []
    while part := answer.read1(SKIP_BYTES):
        parts.append(part)
        waits.go_on()
    return b"".join(parts)


def _handlers(context, conn: _Connection) -> tuple:
    """Los de ``urllib``, para que pidan por ``conn``."""
    class Http(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(lambda *args, **options: conn.to(http.client.HTTPConnection, *args, **options), req)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(lambda *args, **options: conn.to(http.client.HTTPSConnection, *args, **options), req,
                                context=context)
    return Http(), Https(context=context)


class WebDAVClient:
    """Peticiones HTTP a un servidor WebDAV. Los tests sustituyen :meth:`send`.

    No sigue redirecciones (:class:`storageweb.tls.NoRedirect`): ``urllib`` repetiría la petición con la cabecera
    ``Authorization`` en la dirección nueva, también en otro servidor. Una llega como su código, y es un error."""

    def __init__(self, location: dict):
        self.base_url = location["url"].rstrip("/") + "/"
        self.saves_whole = "/remote.php/" in self.base_url      # ya guarda sin dejar nada a medias (store)
        self.limits = limits_of(location)
        self.headers = {"User-Agent": "StorageWeb"}
        if location.get("username"):
            token = f"{location['username']}:{location.get('password') or ''}".encode()
            self.headers["Authorization"] = "Basic " + base64.b64encode(token).decode()
        self.verify = bool(location.get("tls_verify", True))
        self.idle = IdleConnections(http.client.HTTPConnection.close)

    def close(self) -> None:
        self.idle.close()

    @property
    def context(self):
        """El contexto TLS, pedido en cada petición: el cliente vive en la caché de clientes, y guardarlo aquí le haría
        usar uno más viejo que :data:`storageweb.tls.CONTEXT_CACHE_SECONDS` (una CA quitada seguiría valiendo)."""
        return client_context(self.verify)

    def url(self, path: str) -> str:
        """URL de una ruta relativa a la dirección configurada (cada parte, codificada; conserva la «/» final)."""
        quoted = "/".join(urllib.parse.quote(p) for p in path.split("/") if p)
        return self.base_url + quoted + ("/" if quoted and path.endswith("/") else "")

    def send(self, method: str, url: str, headers: dict, body=None, stream: bool = False) -> Response:
        """Hace una petición y devuelve la respuesta, también con un código de error: quien llama decide qué
        significa. :class:`BackendError` solo si no hay respuesta (red, certificado). ``stream``: sin leer el cuerpo,
        que cierra quien lo pide."""
        req = urllib.request.Request(  # noqa: S310 (la URL configurada)
            url, data=body, method=method, headers={**self.headers, **headers})
        conn = _Connection(self.idle, waits.seconds(self.limits))
        opener = urllib.request.build_opener(NoRedirect, *_handlers(self.context, conn))
        try:
            resp = opener.open(req, timeout=self.limits.connect_seconds)
        except urllib.error.HTTPError as exc:
            try:
                return Response(exc.code, dict(exc.headers or {}), exc.read())
            finally:
                conn.done(exc.fp)
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, ssl.SSLCertVerificationError):
                exc = reason
                raise certificate_error(exc) from exc
            raise BackendError(_("Cannot connect to the WebDAV server: %(error)s", error=reason)) from exc
        if stream:
            return Response(resp.status, dict(resp.headers), resp, conn)
        try:
            return Response(resp.status, dict(resp.headers), _whole(resp))
        finally:
            conn.done(resp)

    def request(self, method: str, path: str, headers: dict | None = None, body=None, stream: bool = False,
                ok=(200, 201, 204, 207)) -> Response:
        resp = self.send(method, self.url(path), headers or {}, body, stream)
        if resp.status not in ok:
            resp.close()
            raise WebDAVError(resp.status)
        return resp


def _parse_multistatus(xml: bytes) -> list[tuple[str, Entry]]:
    """``[(ruta del href sin codificar, Entry)]`` de una respuesta ``207 Multi-Status``."""
    root = xmlsafe.parse(xml)  # sin DTD: nada de «billion laughs» ni XXE, tampoco en UTF-16
    found = []
    for response in root.iter(f"{DAV}response"):
        href = urllib.parse.unquote(urllib.parse.urlsplit(response.findtext(f"{DAV}href") or "").path)
        is_dir, size, mtime, extra = False, 0, 0.0, {}
        for propstat in response.iter(f"{DAV}propstat"):
            if " 200" not in (propstat.findtext(f"{DAV}status") or " 200"):
                continue
            prop = propstat.find(f"{DAV}prop")
            if prop is None:
                continue
            kind = prop.find(f"{DAV}resourcetype")
            if kind is not None and kind.find(f"{DAV}collection") is not None:
                is_dir = True
            length = prop.findtext(f"{DAV}getcontentlength")
            if length and length.strip().isdigit():
                size = int(length)
            modified = prop.findtext(f"{DAV}getlastmodified")
            if modified:
                try:
                    mtime = parsedate_to_datetime(modified).timestamp()
                except (TypeError, ValueError):
                    pass
            extra.update(_extras(prop))
        name = posixpath.basename(href.rstrip("/"))
        found.append((href.rstrip("/"), Entry(name, is_dir, 0 if is_dir else size, mtime, **extra)))
    return found


def _extras(prop) -> dict:
    """La marca de cambio, el id y la huella de un ``<d:prop>``, si los trae."""
    out = {}
    etag = (prop.findtext(f"{DAV}getetag") or "").strip()
    if etag:
        out["etag"] = etag.removeprefix("W/").strip('"')[:200]
    storage_id = (prop.findtext(f"{OC}fileid") or "").strip()
    if storage_id:
        out["storage_id"] = storage_id[:80]
    node = prop.find(f"{OC}checksums")             # <oc:checksums><oc:checksum>SHA1:… MD5:…</oc:checksum></oc:checksums>
    sums = " ".join(t.strip() for t in node.itertext() if t.strip()) if node is not None else ""
    found = dict(part.split(":", 1) for part in sums.split() if ":" in part)
    for kind in CHECKSUM_KINDS:
        value = found.get(kind) or found.get(kind.lower())
        if value and value.isalnum():
            out.update(hash=value.lower()[:128], hash_kind=kind.lower())
            break
    return out


def _parse_quota(xml: bytes) -> dict | None:
    """``{"total", "free"}`` de las propiedades de cuota de la primera respuesta, o ``None`` si no las da."""
    root = xmlsafe.parse(xml)
    for prop in root.iter(f"{DAV}prop"):
        free, used = prop.findtext(f"{DAV}quota-available-bytes"), prop.findtext(f"{DAV}quota-used-bytes")
        try:
            free, used = int((free or "").strip()), int((used or "").strip())
        except ValueError:
            continue
        if free >= 0 and used >= 0 and free + used > 0:
            return {"total": free + used, "free": free}
    return None


class WebDAVBackend(RemoteBackend):
    type = "webdav"
    schema = LocationSchema(
        credential_kinds=("password",),
        type="webdav",
        windows_option=True,
        label=_l("WebDAV (Nextcloud, ownCloud, SharePoint, NAS…)"),
        short_label="WebDAV",
        badge="DAV",
        icon="globe",
        space="volume",
        description=_l("A folder of another server over WebDAV (https)."),
        change_token="etag", stable_id="sometimes", own_hash="sometimes",
        change_note=_l("The ETag comes in the listing: a file is only read again if it changed."),
        id_note=_l("Nextcloud and ownCloud give an id per file (oc:fileid): a moved or renamed file is followed without "
                   "reading it again. Other servers: by its name, size and ETag."),
        hash_note=_l("Nextcloud and ownCloud keep the checksum that the client sent when uploading, if it sent one. If "
                     "not, StorageWeb computes it by downloading the file."),
        doc="Servidor WebDAV (Nextcloud, ownCloud, SharePoint, NAS). Sin dependencias.",
        place_title=_l("Server"),
        label_placeholder=_l("Company cloud"),
        name_placeholder="cloud",
        credentials_help=_l("In Nextcloud and ownCloud, better an app password (Settings → Security)."),
        options=(
            Option("url", _l("Address"), "Dirección WebDAV. Nextcloud: `https://servidor/remote.php/dav/files/<usuario>/`.",
                   kind="url", required=True, placeholder="https://cloud.example.com/remote.php/dav/files/user/",
                   help=_l("Nextcloud and ownCloud: https://server/remote.php/dav/files/USER/")),
            Option("path", _l("Folder"), "Carpeta dentro de esa dirección donde va todo (vacía = su raíz).",
                   kind="path", placeholder="storageweb",
                   help=_l("Folder inside that address where everything goes (empty = its root).")),
            Option("tls_verify", _l("Check the certificate"),
                   "Comprobar el certificado TLS del servidor. Desactívalo solo con certificados propios.",
                   kind="bool", default=True,
                   help=_l("Turn it off only for servers with their own certificate (many NAS).")),
            Option("username", _l("User"), "Usuario.", section="credentials"),
            Option("password", _l("Password"), "Contraseña o contraseña de aplicación (secreto).", kind="secret",
                   section="credentials"),
        ),
    )

    def __init__(self, client: WebDAVClient, base: str, staging: Path):
        super().__init__(staging)
        self.client = client
        self.base = clean_rel(base)

    @classmethod
    def connect(cls, location: dict):
        return WebDAVClient(location)

    @classmethod
    def create(cls, client, location: dict, base: str, staging: Path) -> WebDAVBackend:
        return cls(client, join_rel(location.get("path", ""), base), staging)

    @classmethod
    def address(cls, location: dict, path: str = "") -> str:
        return (location["url"].rstrip("/") + "/" + join_rel(location.get("path", ""), path)).rstrip("/")

    def describe(self) -> str:
        return self.client.url(self.base)

    def _fail(self, exc: Exception) -> BackendError:
        return _error(exc)

    def _p(self, rel: str) -> str:
        return join_rel(self.base, self._clean(rel))

    def _propfind(self, rel: str, depth: str) -> list[tuple[str, Entry]] | None:
        resp = self.client.send("PROPFIND", self.client.url(self._p(rel)),
                                {"Depth": depth, "Content-Type": "application/xml; charset=utf-8"}, PROPFIND_BODY)
        if resp.status == 404:
            return None
        if resp.status != 207:
            raise WebDAVError(resp.status)
        return _parse_multistatus(resp.read())

    def measure_space(self, dir_rel: str = "") -> dict | None:
        try:
            resp = self.client.send("PROPFIND", self.client.url(self._p(dir_rel)),
                                    {"Depth": "0", "Content-Type": "application/xml; charset=utf-8"}, QUOTA_BODY)
            if resp.status != 207:
                return None
            return _parse_quota(resp.read())
        except (WebDAVError, ET.ParseError):
            return None

    def stat(self, rel: str) -> Entry | None:
        try:
            found = self._propfind(rel, "0")
        except (WebDAVError, ET.ParseError) as exc:
            raise _error(exc) from exc
        if not found:
            return None
        entry = found[0][1]
        return Entry(name_of(clean_rel(rel)), entry.is_dir, entry.size, entry.mtime)

    def listdir(self, rel: str) -> list[Entry]:
        try:
            found = self._propfind(rel, "1")
        except (WebDAVError, ET.ParseError) as exc:
            raise _error(exc) from exc
        if found is None:
            raise BackendError(_("WebDAV error: %(error)s", error="404"))
        own = urllib.parse.unquote(urllib.parse.urlsplit(self.client.url(self._p(rel))).path).rstrip("/")
        return [entry for href, entry in found if href != own and entry.name]

    def open(self, rel: str):
        entry = self._file_entry(rel)
        path = self._p(rel)

        def fetch(pos: int):
            try:
                resp = self.client.request("GET", path, {"Range": f"bytes={pos}-"} if pos else {}, stream=True,
                                           ok=(200, 206))
            except WebDAVError as exc:
                raise _error(exc) from exc
            if pos and resp.status == 200:  # el servidor no admite Range: se descarta lo anterior, por trozos
                left = pos
                while left and (data := resp.read(min(left, SKIP_BYTES))):
                    left -= len(data)
            return resp
        return io.BufferedReader(RangedReader(fetch, entry.size), 256 * 1024), entry.size, entry.mtime

    def mkdir(self, rel: str) -> None:
        if self.exists(rel):
            raise FileExistsError(rel)
        try:
            self.client.request("MKCOL", self._p(rel), ok=(200, 201))
        except WebDAVError as exc:
            raise _error(exc) from exc

    def _move(self, rel: str, new_rel: str, entry: Entry) -> None:
        suffix = "/" if entry.is_dir else ""
        try:
            self.client.request("MOVE", self._p(rel) + suffix,
                                {"Destination": self.client.url(self._p(new_rel) + suffix), "Overwrite": "F"},
                                ok=(201, 204))
        except WebDAVError as exc:
            if exc.status == 412:
                raise FileExistsError(name_of(new_rel)) from exc
            raise _error(exc) from exc

    def _replace(self, rel: str, new_rel: str) -> None:
        try:
            self.client.request("MOVE", self._p(rel), {"Destination": self.client.url(self._p(new_rel)),
                                                       "Overwrite": "T"}, ok=(201, 204))
        except WebDAVError as exc:
            raise _error(exc) from exc

    def delete(self, rel: str) -> None:
        entry = self._existing(rel)
        try:  # una carpeta se borra con todo su contenido
            self.client.request("DELETE", self._p(rel) + ("/" if entry.is_dir else ""), ok=(200, 204))
        except WebDAVError as exc:
            raise _error(exc) from exc

    def store(self, local: Path, rel: str) -> None:
        # Nextcloud y ownCloud ya guardan así, y al mover encima se perderían las versiones y los enlaces del archivo.
        # Un servidor que no admite el nombre temporal (otro StorageWeb, que también guarda así), directo desde entonces
        if not self.client.saves_whole:
            try:
                super().store(local, rel)
                return
            except NameRefused:
                self.client.saves_whole = True
        self._send(local, rel)
        local.unlink(missing_ok=True)

    def beside(self, rel: str) -> str:
        return f"{clean_rel(rel)}.{secrets.token_hex(6)}.tmp"       # otro StorageWeb no admite los nombres internos

    def _send(self, local: Path, rel: str) -> None:
        size = local.stat().st_size
        try:
            with open(local, "rb") as src:
                self.client.request("PUT", self._p(rel), {"Content-Length": str(size),
                                                          "Content-Type": "application/octet-stream"}, src,
                                    ok=(200, 201, 204))
        except WebDAVError as exc:
            if exc.status == 403 and name_of(rel).startswith(UPLOAD_TMP_PREFIX):
                raise NameRefused(_error(exc).message) from exc
            raise _error(exc) from exc

    def ensure_root(self, is_home: bool = False) -> None:
        built = ""
        for part in self.base.split("/") if self.base else []:
            built = join_rel(built, part)
            try:
                found = self.client.send("PROPFIND", self.client.url(built), {"Depth": "0"}, PROPFIND_BODY)
                if found.status == 404:
                    self.client.request("MKCOL", built, ok=(200, 201, 405))
                elif found.status != 207:
                    raise WebDAVError(found.status)
            except WebDAVError as exc:
                raise _error(exc) from exc
