"""``LOCK`` y ``UNLOCK`` de la unidad de red (RFC 4918; ADR 0028), la cabecera ``If`` y lo que ``PROPFIND`` cuenta de
los bloqueos. Lo que se guarda y cómo se respeta está en ``core/files/locks.py``.

Son del blueprint ``dav``: ``dav.py`` importa este módulo al final y le pasa lo que le toca."""
from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import nullcontext

from flask import Response, abort, g, request
from werkzeug.exceptions import HTTPException

from ...clock import parse_iso, utcnow
from ...core import backends, quota
from ...core.audit.details import detail_of
from ...core.files import locks
from ...core.safe_paths import PathError
from .. import if_header
from ..errors import storage_failed
from ..context import get_db, settings
from ..downloads import etag
from ..guards import deny, require_unblocked
from .dav import _audit, _body, _check_name, _empty, _href, _parse_xml, _require, _root, _split, _stat, _xml

LOCK_PROPS = ("supportedlock", "lockdiscovery")
_SUPPORTED = "".join(f"<d:lockentry><d:lockscope><d:{scope}/></d:lockscope>"
                     "<d:locktype><d:write/></d:locktype></d:lockentry>" for scope in ("exclusive", "shared"))


# --------------------------------------------------------------------------- la cabecera If

def presented(root: dict, rel: str):
    """Lo que la petición presenta (``If``), para lo de dentro. 412 si no se cumple y 400 si no se entiende."""
    header = request.headers.get("If")
    if not header:
        return nullcontext()
    try:
        clauses = if_header.parse(header)
    except if_header.BadIfHeader:
        abort(400)

    def state_of(target: str | None) -> tuple[set[str], str | None]:
        try:
            where = (root, rel) if target is None else _place_of(target)
        except (HTTPException, PathError):         # una ruta que no es de aquí, o que esta persona no ve
            return set(), None
        entry = _stat(*where)
        return ({lock["uid"] for lock in locks.covering(get_db(), *where)},
                f'"{etag(entry)}"' if entry is not None and not entry.is_dir else None)
    if not if_header.holds(clauses, state_of):
        abort(412)
    return locks.presenting(g.user["id"], if_header.tokens(clauses))


def _place_of(target: str) -> tuple[dict, str]:
    url = urllib.parse.urlsplit(target)
    path, prefix = urllib.parse.unquote(url.path), request.script_root + "/dav/"
    if (url.netloc and url.netloc.lower() != request.host.lower()) or not path.startswith(prefix):
        abort(404)
    root_ref, rel = _split(path[len(prefix):])
    return _root(root_ref), rel


# --------------------------------------------------------------------------- LOCK y UNLOCK

def _seconds() -> int:
    """Lo que dura: lo que pide (``Timeout: Second-600``), hasta ``security.webdav_lock_minutes``."""
    limit = settings()["security"]["webdav_lock_minutes"] * 60
    for part in request.headers.get("Timeout", "").split(","):
        kind, _sep, value = part.strip().partition("-")
        if kind.lower() == "second" and value.isdigit() and int(value) > 0:
            return min(int(value), limit)
    return limit


def lock(root: dict, rel: str) -> Response:
    """``LOCK``: reserva un archivo o una carpeta (``200``; ``201`` si no existía: se crea vacío, como pide el RFC).
    Pide los permisos de guardar ahí. Sin cuerpo, renueva el que se presenta en ``If``."""
    if not rel:
        abort(403)                   # una carpeta de StorageWeb entera: dejaría a todos sin poder escribir
    _require(root, "upload")
    seconds, body = _seconds(), _body()
    if not body.strip():
        return _renew(root, rel, seconds)
    info = _parse_xml(body)
    scopes = [scope for scope in ("exclusive", "shared") if info.find(f"{{DAV:}}lockscope/{{DAV:}}{scope}") is not None]
    if info.tag != "{DAV:}lockinfo" or len(scopes) != 1 or info.find("{DAV:}locktype/{DAV:}write") is None:
        abort(422)
    depth = request.headers.get("Depth", "infinity").strip().lower()
    if depth not in ("0", "infinity"):
        abort(400)
    entry = _stat(root, rel)
    if entry is None:
        _create_empty(root, rel)
    elif not entry.is_dir:
        _require(root, "delete")     # guardar encima es borrar lo de antes
        require_unblocked(root, rel)
    owner = info.find("{DAV:}owner")
    client_owner = ET.tostring(owner, encoding="unicode").strip() if owner is not None else ""
    try:
        row = locks.acquire(get_db(), g.user, root, rel, shared=scopes == ["shared"], whole=depth == "infinity",
                            client_owner=client_owner if 0 < len(client_owner) <= locks.MAX_OWNER_CHARS else None,
                            seconds=seconds)
    except locks.LockedError as exc:
        return _conflict(root, rel, exc.locks)
    except locks.TooManyLocks as exc:
        abort(507, description=exc.message)
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    return _granted(root, rel, [row], 200 if entry is not None else 201,
                    {"Lock-Token": f"<{if_header.TOKEN_PREFIX}{row['uid']}>"})


def _create_empty(root: dict, rel: str) -> None:
    """El archivo vacío que deja bloquear algo que no existe: Office reserva así un documento nuevo."""
    _check_name(rel)
    backend, parent = root["backend"], backends.parent_rel(rel)
    if not backend.is_dir(parent):
        abort(409)
    tmp = backend.staging_file(parent)

    def free(current) -> None:
        backends.must_be_free(current)
        locks.require_free(get_db(), root, rel, member=True)
    try:
        with quota.reserve(root, settings(), 0):
            tmp.touch()
            backend.save(tmp, rel, check=free)
    except FileExistsError:
        return                       # otro lo acaba de crear: se bloquea ese
    except quota.QuotaExceeded as exc:
        abort(507, description=exc.message)
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    finally:
        tmp.unlink(missing_ok=True)
    _audit("upload", root, rel, detail_of(size=0))


def _renew(root: dict, rel: str, seconds: int) -> Response:
    mine = [row for row in locks.covering(get_db(), root, rel) if locks.is_presented(row)]
    if not mine:
        abort(412)
    return _granted(root, rel, [locks.renew(get_db(), root, rel, row, seconds) for row in mine], 200)


def _granted(root: dict, rel: str, rows: list, status: int, headers: dict | None = None) -> Response:
    return _xml(f'<d:prop xmlns:d="DAV:"><d:lockdiscovery>{_discovery(root, rel, rows)}</d:lockdiscovery></d:prop>',
                status, headers)


def _conflict(root: dict, rel: str, rows: list) -> Response:
    """423; si lo que choca está dentro de la carpeta, 207 con cuáles son (RFC 4918, 9.10.9)."""
    key = root["backend"].place_key(rel)
    within = [row for row in rows if row["place_key"].startswith(key + "/")]
    if not within:
        return _xml('<d:error xmlns:d="DAV:"><d:no-conflicting-lock/></d:error>', 423)
    parts = [(_href(root, _rel_of(root, rel, key, row)), "423 Locked") for row in within]
    parts.append((_href(root, rel, True), "424 Failed Dependency"))
    return _xml('<d:multistatus xmlns:d="DAV:">' + "".join(
        f"<d:response><d:href>{href}</d:href><d:status>HTTP/1.1 {status}</d:status></d:response>"
        for href, status in parts) + "</d:multistatus>")


def _rel_of(root: dict, rel: str, key: str, row) -> str:
    """La ruta de un bloqueo vista desde ``root``: pudo pedirse por otra carpeta que lleva al mismo sitio. ``rel`` y
    ``key``, un punto conocido de los dos: el bloqueo está dentro de él o lo contiene."""
    if row["root_key"] == root["key"]:
        return row["rel"]
    if row["place_key"].startswith(key + "/"):
        return backends.join_rel(rel, row["place_key"][len(key) + 1:])
    up = key.count("/") - row["place_key"].count("/")
    parts = rel.split("/")
    return "/".join(parts[:max(len(parts) - up, 0)])


def unlock(root: dict, rel: str) -> Response:
    """``UNLOCK``: suelta el de ``Lock-Token``, si vale para esta ruta y es de quien lo pide."""
    header = request.headers.get("Lock-Token", "").strip()
    if not (header.startswith("<") and header.endswith(">")):
        abort(400)
    uid = if_header.uid_of(header[1:-1])
    row = next((row for row in locks.covering(get_db(), root, rel) if row["uid"] == uid), None)
    if row is None:
        return _xml('<d:error xmlns:d="DAV:"><d:lock-token-matches-request-uri/></d:error>', 409)
    if row["user_id"] != g.user["id"]:
        deny(403, "no_permission")
    locks.release(get_db(), root, rel, row)
    return _empty(204)


# --------------------------------------------------------------------------- PROPFIND

def _discovery(root: dict, rel: str, rows: list) -> str:
    """``lockdiscovery``. El token solo se le dice a quien lo tiene: a los demás no les sirve."""
    out = []
    for row in rows:
        left = max(int((parse_iso(row["expires_at"]) - utcnow()).total_seconds()), 0)
        token = (f"<d:locktoken><d:href>{if_header.TOKEN_PREFIX}{row['uid']}</d:href></d:locktoken>"
                 if row["user_id"] == g.user["id"] else "")
        place = _href(root, _rel_of(root, rel, root["backend"].place_key(rel), row))
        out.append(f"<d:activelock><d:locktype><d:write/></d:locktype><d:lockscope><d:"
                   f"{'shared' if row['shared'] else 'exclusive'}/></d:lockscope>"
                   f"<d:depth>{'infinity' if row['whole'] else '0'}</d:depth>{row['client_owner'] or ''}"
                   f"<d:timeout>Second-{left}</d:timeout>{token}<d:lockroot><d:href>{place}</d:href></d:lockroot>"
                   "</d:activelock>")
    return "".join(out)


def props(root: dict, rel: str, wanted: list[tuple[str, str]] | None, *,
          whole: bool) -> Callable[[str], dict[str, str]]:
    """``de(ruta)``: las propiedades de los bloqueos de ``rel`` o de algo de dentro. Se dan si se piden y con «todas»,
    menos en un árbol entero (``whole``): son lo mismo repetido en cada archivo."""
    if (whole if wanted is None else not any(ns == "DAV:" and local in LOCK_PROPS for ns, local in wanted)):
        return lambda _rel: {}
    of = locks.in_folder(get_db(), root, rel)
    return lambda child: {"supportedlock": _SUPPORTED, "lockdiscovery": _discovery(root, child, of(child))}
