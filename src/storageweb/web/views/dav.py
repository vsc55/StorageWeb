"""Unidad de red: servidor WebDAV en ``/dav/`` (Windows, macOS, Linux, rclone, Cyberduck…).

``/dav/`` muestra las carpetas del usuario (la personal y las compartidas a las que entra) y
``/dav/<carpeta>/<ruta>`` su contenido, en cualquier almacenamiento (disco, S3, SFTP…). ``<carpeta>`` es su dirección
(``compartido``) o su clave (``home`` o su uid, que no cambia nunca: con ella va la extensión de VS Code); la respuesta
nombra las rutas como se pidieron. El listado de ``/dav/`` dice la clave de cada carpeta (:data:`ROOT_KEY_PROP`).

Seguridad (ver ``guards._load_dav_user``):

- Solo credenciales en la cabecera (``Basic usuario:token`` o ``Bearer token``); la cookie del navegador
  no sirve aquí, así que no hace falta CSRF.
- Los mismos permisos que la web, en cada petición: rol, permisos de la carpeta, solo lectura y alcance
  del token. Sobrescribir un archivo existente exige además el permiso de borrar.
- Rutas y nombres por ``clean_rel``/``safe_filename``: nada sale de la carpeta.
- Los archivos se sirven como adjunto y con ``Content-Security-Policy: sandbox``.

Clase DAV 1 y 2: con bloqueos de verdad (``dav_locks.py``, ADR 0028). Con «Solo lectura para todos» se anuncia la 1:
nadie puede bloquear, y macOS monta la unidad en solo lectura.
"""
from __future__ import annotations

import hashlib
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from itertools import batched, chain, starmap
from xml.sax.saxutils import escape

from flask import Blueprint, Response, abort, current_app, g, request

from ... import patterns, uids, xmlsafe
from ...core import backends, files as files_core, quota, storage, trash
from ...core.files import properties, saving
from ...core.audit.details import detail_of, pair
from ...core.safe_paths import NameNotAllowed, PathError, safe_filename
from ...i18n import _
from ..errors import storage_failed
from ..context import get_db, runtime, settings
from .. import writing
from ..downloads import SANDBOX, etag, send_entry
from ..multistatus import (BIG_ENTRIES, SW_NAMESPACE, EntryXml, Wanted, empty_prop, multistatus, props_of,
                           response_xml)
from ..receiving import takes_files
from ..guards import (REASON_HEADER, audit_path, deny, request_via, require_perms, require_preconditions,
                      require_unblocked, root_by_key_or_404, root_or_404, root_perms, stat_or_fail, transfer_guard)

bp = Blueprint("dav", __name__, url_prefix="/dav")


METHODS = ["OPTIONS", "PROPFIND", "PROPPATCH", "GET", "HEAD", "PUT", "DELETE", "MKCOL", "COPY", "MOVE", "LOCK",
           "UNLOCK"]
MAX_XML_BYTES = 1024 * 1024  # el cuerpo de PROPFIND, PROPPATCH y MKCOL: unas líneas de XML
XML = "application/xml; charset=utf-8"
ROOT_KEY_PROP = "sw:root-key"   # la clave de una carpeta de /dav/ (home o su uid): lo que guarda quien se vincula con ella


# --------------------------------------------------------------------------- utilidades

def _read_only() -> bool:
    return bool(settings()["security"].get("webdav_read_only"))


def _dav_class() -> str:
    return "1" if _read_only() else "1, 2"


def _xml(body: str, status: int = 207, headers: dict | None = None) -> Response:
    return Response('<?xml version="1.0" encoding="utf-8"?>\n' + body, status=status, mimetype="application/xml",
                    headers={"Content-Type": XML, **(headers or {})})


def _empty(status: int, headers: dict | None = None) -> Response:
    return Response(b"", status=status, headers=headers or {})


def _href(root: dict | None = None, rel: str = "", is_dir: bool = False) -> str:
    """La ruta de algo de ``root`` (``/dav/`` sin ella), con la carpeta como se pidió: su dirección o su uid (:func:`_root`)."""
    parts = [p for p in (root.get("requested_as") or root["address"] if root else "", *rel.split("/")) if p]
    path = request.script_root + "/dav/" + "/".join(urllib.parse.quote(p) for p in parts)
    return path + ("/" if is_dir and parts else "")


def _split(path: str) -> tuple[str, str]:
    """``carpeta/ruta/dentro`` → (carpeta: su dirección o su uid, ruta limpia). 404 si la ruta no es segura."""
    try:
        clean = backends.clean_rel(path)
    except PathError:
        abort(404)
    root_ref, _sep, rel = clean.partition("/")
    return root_ref, rel


def _root(root_ref: str) -> dict:
    """La carpeta por su dirección o por su uid (una dirección nunca tiene esa forma: ``check_storage``), con los mismos
    guardas que la web, la API y los trabajos."""
    key = root_ref.lower()
    root = root_by_key_or_404(key) if uids.is_uuid(key) else root_or_404(root_ref)
    return {**root, "requested_as": root_ref}


_stat = stat_or_fail


def _perms(root: dict) -> frozenset[str]:
    return root_perms(root)


def _require(root: dict, *needed: str) -> None:
    require_perms(root, *needed, explain=False)  # el cliente sabe si es solo lectura, su token o su rol


def _audit(action: str, root: dict, rel: str, detail: str | None = None) -> None:
    audit_path(action, root, rel, detail)



@contextmanager
def _quota_errors(root: dict, rel: str, incoming: int) -> Iterator[None]:
    """507 (Insufficient Storage, RFC 4918) con el motivo si lo de dentro no cabe en la cuota de la carpeta."""
    try:
        yield
    except quota.QuotaExceeded as exc:
        _audit("quota_exceeded", root, rel, detail_of(size=incoming))
        abort(507, description=exc.message)


def _body() -> bytes:
    """El cuerpo de PROPFIND, PROPPATCH o MKCOL. Es XML corto: más de :data:`MAX_XML_BYTES` es 413 (se lee
    solo hasta ahí; ``server.max_request_mb``, el límite de las subidas, dejaría meter gigas en memoria)."""
    length = request.content_length
    if length is not None and length > MAX_XML_BYTES:
        abort(413)
    data = request.stream.read(MAX_XML_BYTES + 1)
    if len(data) > MAX_XML_BYTES:
        abort(413)
    return data


def _parse_xml(body: bytes) -> ET.Element:
    """El XML de una petición, o 400. Sin DTD en ninguna codificación (:func:`xmlsafe.parse`)."""
    try:
        return xmlsafe.parse(body)
    except ET.ParseError:
        abort(400)


def _check_name(rel: str) -> None:
    """En WebDAV el nombre lo elige el cliente: si no es válido tal cual, se rechaza (no se cambia)."""
    name = backends.name_of(rel)
    try:
        if safe_filename(name) != name:
            abort(400)
    except NameNotAllowed:
        abort(400)


# --------------------------------------------------------------------------- autenticación y cabeceras

@bp.after_request
def _server_id(response):
    """Cada respuesta dice qué servidor es (core/server_id.py): la extensión de VS Code sabe así si una dirección nueva
    es el mismo servidor."""
    from ...core.server_id import HEADER  # noqa: PLC0415
    server = current_app.config.get("SW_SERVER_ID")
    if server:
        response.headers[HEADER] = server
    return response


@bp.before_request
def _authenticate():
    if g.get("user") is None and request.method != "OPTIONS":
        return _empty(401, {"WWW-Authenticate": 'Basic realm="StorageWeb", charset="UTF-8"'})
    return None


@bp.after_app_request
def _dav_on_site_root(response):
    """Windows pregunta ``OPTIONS /`` antes de conectar una unidad: se le dice que hay WebDAV."""
    if request.method == "OPTIONS" and request.path == "/":
        response.headers.update({"DAV": _dav_class(), "MS-Author-Via": "DAV"})
    return response


# --------------------------------------------------------------------------- PROPFIND / PROPPATCH

def _requested_props() -> list[tuple[str, str]] | None:
    """Propiedades pedidas en un PROPFIND, o ``None`` = todas (``allprop`` o cuerpo vacío)."""
    body = _body()
    if not body.strip():
        return None
    prop = _parse_xml(body).find("{DAV:}prop")
    if prop is None:
        return None
    return [(child.tag[1:].partition("}")[0], child.tag.partition("}")[2]) if child.tag.startswith("{")
            else ("", child.tag) for child in prop]


# Cuota de las carpetas (RFC 4331): el Explorador de Windows las pide para mostrar el espacio de la unidad. Solo
# se calculan si se piden expresamente (no van en «allprop»: contar lo que ocupa una carpeta puede costar).
QUOTA_PROPS = ("quota-available-bytes", "quota-used-bytes")


def _wants_quota(wanted: list[tuple[str, str]] | None) -> bool:
    return bool(wanted) and any(ns == "DAV:" and local in QUOTA_PROPS for ns, local in wanted)


def _quota_props(root: dict) -> dict[str, str]:
    """Lo usado y lo que queda: el mínimo entre lo que deja la cuota y el espacio libre del almacenamiento (si
    se sabe). Sin cuota ni espacio conocido, solo lo usado."""
    try:
        used, _complete = quota.usage(root)
        space = root["backend"].space("") or {}
    except (backends.BackendError, OSError):
        return {}
    limit = quota.limit_bytes(root)
    available = max(limit - used, 0) if limit > 0 else None
    if "free" in space:
        available = space["free"] if available is None else min(available, space["free"])
    props = {"quota-used-bytes": str(used)}
    if available is not None:
        props["quota-available-bytes"] = str(available)
    return props


# Una ruta oculta para todos (storage.hidden_patterns) responde como si no existiera (404; 403 al crearla) con esta marca,
# para que un cliente que sincroniza no la borre de su equipo creyendo que se borró ni la reintente sin fin.
# Solo se dice de la ruta que el cliente pide (ya la conoce): la lista de patrones no se envía nunca.
HIDDEN_HEADER = "X-StorageWeb-Hidden"


def locked_response(exc) -> Response:
    """423 porque está en uso (``files.LockedError``), con cuál es (RFC 4918, 16)."""
    root_ref, rel = _split((request.view_args or {}).get("path", ""))
    href = _href({"address": root_ref}, rel) if root_ref else _href()
    return _xml(f'<d:error xmlns:d="DAV:"><d:lock-token-submitted><d:href>{escape(href)}</d:href>'
                "</d:lock-token-submitted></d:error>", exc.status)


def _hidden_response(status: int) -> Response:
    return Response(f"{status} {'Not Found' if status == 404 else 'Forbidden'}\n", status=status,
                    mimetype="text/plain", headers={HIDDEN_HEADER: "1"})


def _depth() -> str:
    depth = request.headers.get("Depth", "infinity").strip().lower()
    return depth if depth in ("0", "1") else "infinity"


def _propfind_top() -> Response:
    """``/dav/``: una colección con las carpetas del usuario."""
    wanted = _requested_props()
    roots = storage.available_roots(g.user, settings())
    quota_of = _quota_props if _wants_quota(wanted) else (lambda _root: {})
    # La raíz de la unidad muestra el espacio de la carpeta personal (sin ella, ninguno: no es de una sola carpeta)
    own = next((quota_of(r) for r in roots if r["key"] == storage.HOME), {})
    responses = [response_xml(_href(), {**props_of("StorageWeb", True), **own}, wanted)]
    if _depth() != "0":
        for root in roots:
            responses.append(response_xml(_href(root, is_dir=True), {
                **props_of(str(root["label"]), True), ROOT_KEY_PROP: root["key"], **quota_of(root)}, wanted))
    return multistatus(responses)


def _propfind(root: dict, rel: str) -> Response:
    """``PROPFIND``: los datos de un archivo o de una carpeta y, con ``Depth: 1``, lo que hay dentro; con ``Depth:
    infinity``, también lo de sus subcarpetas (:func:`_whole`). Los que empiezan por punto salen siempre; lo oculto para
    todos, nunca."""
    wanted = _requested_props()
    entry = _stat(root, rel)
    if entry is None:
        abort(404)
    name = backends.name_of(rel) or str(root["label"])
    folder_quota = _quota_props(root) if _wants_quota(wanted) else {}  # la de la carpeta, para cada subcarpeta
    lock_props = dav_locks.props(root, rel, wanted, whole=entry.is_dir and _depth() == "infinity")
    own = lock_props(rel)
    itself = response_xml(_href(root, rel, entry.is_dir),
                          {**props_of(name, entry.is_dir, entry.size, entry.mtime, entry),
                           **({} if rel else {ROOT_KEY_PROP: root["key"]}),
                           **(folder_quota if entry.is_dir else {}), **own}, wanted,
                          properties.get(get_db(), root, rel, _version(entry)) if _wants_noted(wanted) else None)
    if not entry.is_dir or _depth() == "0":
        return multistatus([itself])
    entry_xml = EntryXml(_href(root, "", True), wanted, folder_quota, lock_props, own)
    if _depth() == "infinity":
        return _whole(root, rel, itself, entry_xml, (wanted, folder_quota), lock_props)
    # Siempre con los que empiezan por punto: `storage.show_dotfiles` es una preferencia de la web, y ocultárselos a un
    # cliente que sincroniza le hace creer que se borraron (y se pueden pedir igual)
    children = storage.each_visible(root, rel, patterns.of(settings()))
    inside = starmap(entry_xml, _with_noted(root, rel, children, wanted))
    try:
        return multistatus(chain([itself], inside), folder=(root["backend"].describe(), rel))
    except (backends.BackendError, PermissionError) as exc:
        raise storage_failed(exc) from exc


def _whole(root: dict, rel: str, itself: str, entry_xml: EntryXml, asked: tuple,
           lock_props: Callable[[str], dict[str, str]]) -> Response:
    """Una carpeta con todo lo de dentro (``Depth: infinity``) en una respuesta, para quien sincroniza: pedirla carpeta
    a carpeta son cientos de peticiones. Lleva su versión (``ETag``): con ella en ``If-None-Match``, si nada ha
    cambiado, 412 sin cuerpo (RFC 9110: el 304 es solo de ``GET`` y ``HEAD``). Lo que no se lista
    de una vez, y quien no dice la profundidad (que en WebDAV es esta), 403 y ``propfind-finite-depth`` (RFC 4918)."""
    try:
        if "Depth" not in request.headers:
            raise storage.ListingTooLarge
        found = storage.list_whole(root, rel, patterns.of(settings()))
    except storage.ListingTooLarge:
        return _xml('<d:error xmlns:d="DAV:"><d:propfind-finite-depth/></d:error>', 403,
                    {REASON_HEADER: "finite_depth"})
    except (backends.BackendError, OSError) as exc:
        raise storage_failed(exc) from exc
    # La versión sale de los archivos y de lo que se pide, no del XML: si nada ha cambiado, no se escribe. Sin la
    # fecha de las carpetas: la cambia lo de dentro, que ya cuenta, y Windows la da con retraso al listar
    found = list(_with_noted(root, rel, found, asked[0]))
    seen = [(child_rel, entry.size, 0 if entry.is_dir else entry.mtime, lock_props(child_rel), noted)
            for child_rel, entry, noted in found]
    version = hashlib.sha256(repr((_href(root, rel), *asked, seen)).encode()).hexdigest()
    if request.if_none_match.contains(version):
        return _empty(412, {"ETag": f'"{version}"'})
    resp = multistatus(chain([itself], starmap(entry_xml, found)), big=len(found) > BIG_ENTRIES)
    resp.set_etag(version)
    return resp


# Las propiedades de estos espacios de nombres las dice StorageWeb: no se cambian
_OUR_NAMESPACES = ("DAV:", SW_NAMESPACE)
_NOTED_BATCH = 200


def _version(entry) -> str | None:
    """Cómo es ahora un archivo, para saber si ha cambiado (``core/files/properties.py``); una carpeta no la tiene."""
    return None if entry.is_dir else etag(entry)


def _wants_noted(wanted: Wanted) -> bool:
    """Si entre lo pedido puede haber algo que puso un programa: con ``None``, todo; las nuestras no lo son."""
    return wanted is None or any(ns not in _OUR_NAMESPACES for ns, _local in wanted)


def _with_noted(root: dict, rel: str, children: Iterable[tuple], wanted: Wanted) -> Iterator[tuple]:
    """Cada ``(ruta, Entry)`` de ``children`` con las propiedades que le puso un programa."""
    if not _wants_noted(wanted):
        yield from ((child, entry, None) for child, entry in children)
        return
    rows_of = properties.in_folder(get_db(), root, rel)
    for batch in batched(children, _NOTED_BATCH, strict=False):
        rows = rows_of([child for child, _entry in batch])
        for child, entry in batch:
            yield child, entry, properties.of(rows.get(child), _version(entry))


_FIXED = "<d:error><d:cannot-modify-protected-property/></d:error>"
_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _proppatch(root: dict, rel: str) -> Response:
    """``PROPPATCH``: guarda lo que un programa le apunta al archivo (``core/files/properties.py``), todo o nada. Las de
    WebDAV, y las nuestras, no se pueden cambiar: 403, y 424 las demás de la misma petición (RFC 4918, 9.2)."""
    _require(root, "upload")
    entry = _stat(root, rel)
    if entry is None:
        abort(404)
    changes = _asked_changes(_parse_xml(_body()))
    fixed = [name for name, _value in changes if name.startswith(tuple(f"{{{ns}}}" for ns in _OUR_NAMESPACES))]
    status = {}
    if fixed:
        status = {name: "403 Forbidden" if name in fixed else "424 Failed Dependency" for name, _value in changes}
    else:
        try:
            properties.change(get_db(), root, rel, _version(entry), changes)
        except properties.TooManyProperties:
            status = {name: "424 Failed Dependency" if value is None else "507 Insufficient Storage"
                      for name, value in changes}
    parts: dict[str, list[str]] = {}
    for name, _value in changes:
        parts.setdefault(status.get(name, "200 OK"), []).append(name)
    return multistatus([f"<d:response><d:href>{escape(_href(root, rel, entry.is_dir))}</d:href>" + "".join(
        f"<d:propstat><d:prop>{''.join(map(empty_prop, dict.fromkeys(names)))}</d:prop>"
        f"<d:status>HTTP/1.1 {code}</d:status>{_FIXED if code.startswith('403') else ''}</d:propstat>"
        for code, names in parts.items()) + "</d:response>"])


def _asked_changes(update: ET.Element) -> list[tuple[str, str | None]]:
    """Lo que pide un ``PROPPATCH``, en su orden: el nombre de cada propiedad y su XML, o ``None`` si se quita. 400
    si no pide nada."""
    changes = []
    for action in update if update.tag == "{DAV:}propertyupdate" else ():
        if action.tag not in ("{DAV:}set", "{DAV:}remove"):
            continue
        for block in action.iterfind("{DAV:}prop"):
            lang = block.get(_LANG) or action.get(_LANG) or update.get(_LANG)
            for prop in block:
                prop.tail = None
                if lang and prop.get(_LANG) is None:       # la lengua que hereda es parte de su valor (RFC 4918, 4.3)
                    prop.set(_LANG, lang)
                changes.append((prop.tag, ET.tostring(prop, encoding="unicode") if action.tag == "{DAV:}set" else None))
    if not changes:
        abort(400)
    return changes


# --------------------------------------------------------------------------- escritura

def _put(root: dict, rel: str) -> Response:
    """``PUT``: escribe un archivo (``201`` si es nuevo, ``204`` si lo sustituye, que pide también el permiso de
    eliminar). La carpeta tiene que existir (``409``)."""
    if not rel:
        abort(405)
    backend = root["backend"]
    entry = _stat(root, rel)

    def allowed(current) -> None:
        if current is not None and current.is_dir:
            abort(405)
        if current is not None:
            require_unblocked(root, rel)                 # sobrescribir lo bloqueado por Integridad: no
        _require(root, "upload", *(("delete",) if current is not None else ()))  # sobrescribir = borrar lo anterior
        require_preconditions(current)
    allowed(entry)
    _check_name(rel)
    parent = backends.parent_rel(rel)
    if not backend.is_dir(parent):
        abort(409)
    try:
        saved = writing.write_body(root, rel, entry, allowed)
    except writing.FileTooLarge:
        deny(413, "too_large")
    except writing.NoSpace as exc:
        abort(507, description=exc.message)
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    if saved.before is None:
        properties.drop(get_db(), root, rel)           # de otro que hubo ahí y se borró fuera de StorageWeb
    return _empty(204 if saved.before is not None else 201,
                  {"ETag": f'"{etag(saved.after)}"'} if saved.after else None)


def _mkcol(root: dict, rel: str) -> Response:
    _require(root, "mkdir")
    if not rel:
        abort(405)
    if _body():
        abort(415)
    if _stat(root, rel) is not None:
        abort(405)
    _check_name(rel)
    if not root["backend"].is_dir(backends.parent_rel(rel)):
        abort(409)
    try:
        files_core.make_folder(get_db(), root, rel)
    except FileExistsError:
        abort(405)
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    properties.drop(get_db(), root, rel)               # de otra que hubo ahí y se borró fuera de StorageWeb
    _audit("mkdir", root, rel)
    return _empty(201)


def _existing(root: dict, rel: str):
    """Lo que se va a borrar, mover o copiar: nunca la raíz de una carpeta (403), tiene que existir (404) y cumplir
    las condiciones de la petición (``If-Match``…)."""
    if not rel:
        abort(403)
    entry = _stat(root, rel)
    if entry is None:
        abort(404)
    require_preconditions(entry)
    return entry


def _delete(root: dict, rel: str) -> Response:
    _require(root, "delete")
    entry = _existing(root, rel)
    require_unblocked(root, rel, is_dir=True)
    try:
        original = saving.original_of(get_db(), runtime().encryption_key, g.user, root, rel)
        if original is not None:            # la versión de antes de un documento que se acaba de guardar
            saving.finish(get_db(), g.user, root, rel, entry.size or 0, original)
            _audit("delete", root, rel, detail_of(reason="replaced"))
            return _empty(204)
        to_trash = trash.discard(get_db(), settings(), root, rel, g.user, via=request_via(),
                                 forever=saving.is_open_mark(entry))
    except (PathError, FileNotFoundError):
        abort(404)              # otro lo borró o lo movió entre mirarlo y borrarlo
    except (backends.BackendError, OSError) as exc:
        raise storage_failed(exc) from exc
    _audit("delete", root, rel, detail_of(mode="trash" if to_trash else None))
    return _empty(204)


def _destination() -> tuple[dict, str]:
    """La cabecera ``Destination``: carpeta y ruta (siempre dentro de ``/dav/`` de este servidor)."""
    target = urllib.parse.urlsplit(request.headers.get("Destination", ""))
    if target.netloc and target.netloc.lower() != request.host.lower():
        abort(502)  # otro servidor: WebDAV no copia entre servidores
    path = urllib.parse.unquote(target.path)
    prefix = request.script_root + "/dav/"
    if not path.startswith(prefix):
        abort(502)  # otra parte de la aplicación
    root_ref, rel = _split(path[len(prefix):])
    if not rel:
        abort(403)
    return _root(root_ref), rel


def _retire(root: dict, entry):
    """Cómo se quita lo que había en el destino de COPY o MOVE con «Overwrite: T» (RFC 4918: como un DELETE), o
    ``None`` si se sustituye sin más (``files.place``). Una carpeta va a la papelera (``trash.keep_replaced_folders``):
    se llevaría todo lo de dentro, también lo de otras personas, y si no, eso solo lo puede eliminar para siempre quien
    se salta la papelera. Un archivo se sustituye sin más, como al subir o guardar encima (si no, la papelera se
    llenaría de versiones)."""
    if entry is None or not entry.is_dir or not settings()["trash"]["keep_replaced_folders"]:
        return None

    def retire(rel: str) -> None:
        to_trash = trash.discard(get_db(), settings(), root, rel, g.user, via=request_via())
        _audit("delete", root, rel, detail_of(mode="trash" if to_trash else None, reason="replaced"))
    return retire


def _copy_move(root: dict, rel: str, move: bool) -> Response:
    """``COPY`` y ``MOVE`` (``move``), también de una carpeta de StorageWeb a otra. Se comprueba todo antes de tocar
    nada: los permisos en los dos sitios, lo oculto, lo bloqueado y la cuota.

    Sin ``Overwrite: F`` se sustituye lo que haya en el destino, si se puede eliminar. Mover dentro de la misma
    carpeta de StorageWeb pide el permiso de renombrar; entre dos, es descargar, eliminar y subir."""
    source = _existing(root, rel)          # 404 si no está
    require_unblocked(root, rel, is_dir=True)
    dst_root, dst_rel = _destination()
    _check_name(dst_rel)
    if storage.is_hidden(settings(), dst_rel):
        return _hidden_response(403)
    same = dst_root["key"] == root["key"]
    backend = root["backend"]
    if same and (backend.same_or_inside(dst_rel, rel) or backend.same_or_inside(rel, dst_rel)):
        # En sí misma, sobre sí misma (en Windows o SMB «A.txt» es «a.txt») o encima de la carpeta que la contiene:
        # con «Overwrite: T» se borraría el destino, y con él el origen, antes de mover o copiar
        deny(403, "same_path")
    if move:
        _require(root, *(("rename",) if same else ("download", "delete")))
    else:
        _require(root, "download")
    if not (move and same):
        _require(dst_root, "upload")
    overwrite = request.headers.get("Overwrite", "T").strip().upper() != "F"
    existing = _stat(dst_root, dst_rel)
    if existing is not None:
        if not overwrite:
            abort(412)
        _require(dst_root, "delete")
    if not dst_root["backend"].is_dir(backends.parent_rel(dst_rel)):
        abort(409)
    if move:
        try:
            storage.check_nothing_hidden_inside(settings(), backend, rel)
        except NameNotAllowed as exc:
            abort(403, description=exc.message)      # lo oculto para todos de dentro dejaría de estarlo
    retire = _retire(dst_root, existing)
    try:
        # Mover dentro de la misma carpeta no ocupa más. Lo que se sustituye deja su sitio; si va a la papelera, el
        # sitio lo descuenta ella (``trash.discard``)
        size, size_known = (0, True) if move and same else quota.measure(backend, rel)
        freed, freed_known = quota.measure(dst_root["backend"], dst_rel) if existing is not None else (0, True)
        if retire is not None and trash.counts_quota(settings()):
            freed = 0                  # en la papelera sigue contando
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    try:
        with _quota_errors(dst_root, dst_rel, size), quota.reserve(dst_root, settings(), size, freed) as room:
            if retire is not None:
                room.delta = size
            # De una carpeta copiada, lo oculto se queda fuera: lo que ocupa de verdad, al medirla otra vez
            room.uncertain = not (size_known and freed_known) or (source.is_dir and not move)
            # Al copiar, lo oculto para todos se queda fuera; al mover, ya se ha mirado arriba
            with files_core.relocating(get_db(), g.user, root, rel, dst_root, dst_rel, move=move,
                                       replaces=existing is not None) as spots:
                files_core.place(root, rel, dst_root, dst_rel, move=move, existing=existing, retire=retire,
                                 skip=None if move else patterns.of(settings()), spots=spots)
        if existing is not None and existing.is_dir and retire is None:
            _audit("delete", dst_root, dst_rel, detail_of(reason="replaced"))
    except FileExistsError:
        abort(412)
    except FileNotFoundError:
        abort(409)
    except (backends.BackendError, OSError) as exc:
        raise storage_failed(exc) from exc
    if move and not same:
        quota.record(root, -size)
        if not size_known:
            quota.invalidate(root)
    if move and same and backends.parent_rel(dst_rel) == backends.parent_rel(rel):
        _audit("rename", root, rel, pair("to", backends.name_of(dst_rel)))     # en su misma carpeta: renombrar
        if not source.is_dir:
            saving.set_aside(get_db(), runtime().encryption_key, g.user, root, rel, dst_rel)
    elif move:                             # «move»: donde estaba, y a dónde fue en el detalle
        _audit("move", root, rel, pair("to", f"{dst_root['address']}:/{dst_rel}"))
    else:                                  # «copy»: el archivo nuevo, y de dónde viene en el detalle
        _audit("copy", dst_root, dst_rel, pair("from", f"{root['address']}:/{rel}"))
    return _empty(204 if existing is not None else 201)


# --------------------------------------------------------------------------- reparto

def _options() -> Response:
    return _empty(200, {"DAV": _dav_class(), "MS-Author-Via": "DAV", "Allow": ", ".join(METHODS),
                        "Content-Length": "0"})


def _folder_page() -> Response:
    text = _("This is a WebDAV folder of StorageWeb: connect it as a network drive or with a WebDAV client.")
    return Response(text, mimetype="text/plain", headers={"Content-Security-Policy": SANDBOX})


# Lo que cambia algo (lo que «Solo lectura para todos» rechaza)
WRITE_METHODS = frozenset({"PUT", "MKCOL", "DELETE", "COPY", "MOVE", "PROPPATCH", "LOCK"})


@takes_files("PUT")
def dav(path: str = ""):
    """Todas las peticiones de la unidad de red: comprueba lo común (que la ruta no esté oculta, el modo de solo
    lectura) y reparte según el método. En la raíz, ``/dav/``, solo se puede mirar."""
    method = request.method
    if method == "OPTIONS":
        return _options()
    root_ref, rel = _split(path)
    if not root_ref:
        if method == "PROPFIND":
            return _propfind_top()
        if method in ("GET", "HEAD"):
            return _folder_page()
        if method in ("PROPPATCH", "LOCK", "UNLOCK"):
            abort(403)
        abort(405)
    if storage.is_hidden(settings(), rel):  # oculto para todos: no existe, y no se puede crear
        return _hidden_response(403 if method in ("PUT", "MKCOL", "LOCK") else 404)
    root = _root(root_ref)
    if method in WRITE_METHODS and _read_only():
        # API y WebDAV → Unidad de red → «Solo lectura para todos»: se ve y se descarga, nada más
        deny(403, "read_only", _("WebDAV is read-only."))
    with dav_locks.presented(root, rel):
        return _answer(method, root, rel)


def _answer(method: str, root: dict, rel: str) -> Response:
    if method == "PROPFIND":
        return _propfind(root, rel)
    if method == "LOCK":
        return dav_locks.lock(root, rel)
    if method == "UNLOCK":
        return dav_locks.unlock(root, rel)
    if method in ("GET", "HEAD"):
        entry = _stat(root, rel)
        if entry is None:
            abort(404)
        if entry.is_dir:
            return _folder_page()
        _require(root, "download")
        rv = send_entry(root, rel, entry, headers_only=method == "HEAD", guard=transfer_guard([(root, rel)]))
        if method == "GET":
            _audit("download", root, rel)
        return rv
    if method == "PUT":
        return _put(root, rel)
    if method == "MKCOL":
        return _mkcol(root, rel)
    if method == "DELETE":
        return _delete(root, rel)
    if method in ("COPY", "MOVE"):
        return _copy_move(root, rel, method == "MOVE")
    if method == "PROPPATCH":
        return _proppatch(root, rel)
    abort(405)


bp.add_url_rule("/", "root", dav, methods=METHODS, provide_automatic_options=False, strict_slashes=False)
bp.add_url_rule("/<path:path>", "item", dav, methods=METHODS, provide_automatic_options=False)

from . import dav_locks  # noqa: E402 (usa lo de este módulo)
