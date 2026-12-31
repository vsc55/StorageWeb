"""Las páginas públicas de los enlaces para compartir (sin sesión): ``/s/<token>`` (la página: contraseña si la tiene,
el archivo, el contenido de la carpeta o el buzón para subir), ``/s/<token>/download`` y ``/s/<token>/zip``
(``?path=`` = ruta dentro de lo compartido) y ``/s/<token>/upload``.

Siempre con ``Referrer-Policy: no-referrer`` (el token va en la dirección), sin caché y marcadas para no indexarse
(``__init__._headers``). Un token que no existe cuenta como infracción de la IP (``token_invalid``) y una contraseña
equivocada como un inicio de sesión fallido (limitador por IP y enlace). Cada acceso vuelve a mirar al creador ahora
(``core/links.resolve``).
"""
from __future__ import annotations

from datetime import datetime, timezone
import time

from flask import abort, flash, redirect, render_template, request, session, url_for

from .... import patterns
from ....clock import utcnow
from ....core import backends, blocking, links, preview, storage
from ....core import files as files_core
from ....core.audit.details import detail_of
from ....i18n import _, duration_until, format_datetime, format_size, ngettext
from ...errors import storage_failed
from ...context import boot_config, get_db, login_limiter, settings, start_attempt
from ...downloads import send_entry, take_place, take_place_for, zip_response
from ...forms import flash_outcome
from ...guards import TransferGuard, audit_event, client_ip
from ...receiving import before_body, takes_files
from . import _record, bp


UNLOCK_SECONDS = 3600          # una contraseña correcta vale una hora en ese navegador
_SESSION_KEY = "share_unlocked"


def _gone(code: int = 404):
    return render_template("links/gone.html", current_user=None, code=code), code


QUARANTINE_REF = "Q423"      # lo que enseña un enlace a algo en cuarentena: genérico, con esta referencia interna


def _blocked(link, root, rel: str, is_dir: bool):
    """Si lo que se pide del enlace está en cuarentena (Integridad; una carpeta, si lleva algo dentro), la página de
    «no está disponible» genérica, sin decir por qué (solo la referencia :data:`QUARANTINE_REF`, para quien lo
    administra), y queda en la actividad del enlace. ``None`` si no."""
    from ....core import integrity  # noqa: PLC0415
    try:
        integrity.refuse(get_db(), settings(), None, root, rel, is_dir=is_dir, ip=client_ip(),
                         attempt=(request.endpoint or "").rsplit(".", 1)[-1], via="links")
    except integrity.QuarantinedError:
        _record(link, "refused", rel=rel, detail=detail_of(reason="integrity_blocked"))
        return render_template("links/gone.html", current_user=None, code=404, ref=QUARANTINE_REF), 404
    return None


def _open(token: str):
    """``(enlace, dueño, carpeta, permisos)`` o una respuesta de error (no existe, caducó, ya no funciona)."""
    link = links.get_by_token(get_db(), token)
    if link is None:
        blocking.record_offense(get_db(), settings(), client_ip(), "token_invalid")
        return None, _gone(404)
    state = links.state(link)
    if state != "ok":
        _record(link, "refused", detail=detail_of(reason=state))
        return None, _gone(410)
    if not links.enabled(settings()):
        _record(link, "refused", detail=detail_of(reason="disabled"))
        return None, _gone(404)
    try:
        owner, root, perms = links.resolve(get_db(), settings(), link)
    except links.LinkError:
        _record(link, "refused", detail=detail_of(reason="unavailable"))
        return None, _gone(404)
    return (link, owner, root, perms), None


def _unlocked(link) -> bool:
    if not link["password_hash"]:
        return True
    until = (session.get(_SESSION_KEY) or {}).get(link["uid"], 0)
    return until > time.time()


def _unlock(link) -> None:
    opened = {k: v for k, v in (session.get(_SESSION_KEY) or {}).items() if v > time.time()}
    opened[link["uid"]] = time.time() + UNLOCK_SECONDS
    session[_SESSION_KEY] = opened


def _target(link, root, path: str) -> tuple[str, object]:
    """La ruta en la carpeta de StorageWeb y su ``Entry``; 404 si sale de lo compartido, está oculta o no existe."""
    try:
        rel = links.inside(link, path)
    except links.LinkError:
        abort(404)
    if storage.is_hidden(settings(), rel):
        abort(404)
    try:
        entry = root["backend"].stat(rel)
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    if entry is None:
        abort(404)
    return rel, entry


def _audit(action: str, link, root: dict, rel: str, **pairs) -> None:
    audit_event(action, f"{root['address']}:/{rel}",
                detail_of(link=link["uid"][:8], owner=link["owner"], **pairs))


@bp.route("/s/<token>", methods=["GET", "POST"])
def public(token: str):
    """La página de un enlace, sin sesión: pide la contraseña si la tiene y enseña el archivo, la carpeta o el buzón.
    ``path``: dónde se está, desde lo compartido. Cada visita queda en la actividad del enlace."""
    opened, error = _open(token)
    if error:
        return error
    link, owner, root, _perms = opened
    if request.method == "POST" and link["password_hash"] and not _unlocked(link):
        return _try_password(token, link, root)
    if not _unlocked(link):
        if request.method == "GET":
            _record(link, "opened", detail=detail_of(stage="password"))
        return render_template("links/public.html", current_user=None, state="locked", link=link, token=token,
                               owner=owner, **_bars(link), **_look())
    cfg = settings()
    context = dict(current_user=None, state="open", link=link, token=token, owner=owner,
                   expires_text=format_datetime(link["expires_at"]) if link["expires_at"] else "",
                   left=(link["max_downloads"] - link["downloads"]) if link["max_downloads"] else None,
                   **_bars(link), **_look())
    if link["mode"] == "upload":
        _record(link, "opened")
        context.update(max_request_mb=boot_config()["server"]["max_request_mb"],
                       max_file_size_mb=cfg["uploads"]["max_file_size_mb"])
        return render_template("links/public.html", **context)
    path = request.args.get("path", "")
    rel, entry = _target(link, root, path)
    if not entry.is_dir and (refused := _blocked(link, root, rel, False)) is not None:
        return refused
    _record(link, "opened", rel=rel)
    if not entry.is_dir:
        links.touch(get_db(), link["id"])
        name = backends.name_of(rel)
        context.update(file={"name": name, "size_text": format_size(entry.size), "ext": preview.extension(name).upper(),
                             "mtime_text": format_datetime(datetime.fromtimestamp(entry.mtime, timezone.utc))},
                       path=path, fingerprint=_fingerprint(root, rel, entry))
        return render_template("links/public.html", **context)
    try:
        listing = storage.list_directory(root, rel, cfg["storage"]["show_dotfiles"], hidden=patterns.of(cfg))
    except (PermissionError, backends.BackendError) as exc:
        raise storage_failed(exc) from exc
    size = cfg["tables"]["folder_page_size"]
    here = path.strip("/")
    crumbs = [("", link["rel"].split("/")[-1] if link["rel"] else root["label"])]
    acc = []
    for part in [p for p in here.split("/") if p]:
        acc.append(part)
        crumbs.append(("/".join(acc), part))
    rows = [{"name": e["name"], "is_dir": e["is_dir"], "size_text": e["size_text"], "mtime_text": e["mtime_text"],
             "path": backends.join_rel(here, e["name"]) if here else e["name"]}
            for e in storage.with_texts(listing[:size])]
    context.update(rows=rows, more_count=max(0, len(listing) - size), crumbs=crumbs, path=here,
                   parent=("/".join(here.split("/")[:-1]) if here else None))
    links.touch(get_db(), link["id"])
    return render_template("links/public.html", **context)


def _look() -> dict:
    """Cómo se ve la página (Sistema → Apariencia): su fondo (``link_bg``: la imagen subida o una ilustración; de los
    elegidos, uno al azar en cada visita) y su texto (``link_layout``: brand, who o none). Siempre en el tema oscuro
    (``current_theme``, por encima del de quien la abre): está pensada sobre el fondo oscuro de la imagen."""
    from ....core import branding  # noqa: PLC0415
    cfg = settings()
    return {"link_bg": branding.pick_link_art(cfg),
            "link_layout": cfg["branding"].get("link_layout") or "brand",
            "link_panel": cfg["branding"].get("link_panel") or "card", "current_theme": "dark"}


def _bars(link) -> dict:
    """Las barras de la página pública (diseño P6): cuánto tiempo le queda al enlace (sobre lo que duraba entero) y
    cuántas descargas (sobre el máximo). Cada una solo si el enlace tiene ese límite."""
    out: dict = {"time_bar": None, "downloads_bar": None}
    if link["expires_at"]:
        try:
            start, end = datetime.fromisoformat(link["created_at"]), datetime.fromisoformat(link["expires_at"])
            total = max((end - start).total_seconds(), 1)
            remaining = max((end - utcnow()).total_seconds(), 0)
        except (TypeError, ValueError):
            total, remaining = 1, 0
        out["time_bar"] = {"left": duration_until(link["expires_at"]), "until": format_datetime(link["expires_at"]),
                           "percent": int(round(100 * remaining / total))}
    if link["max_downloads"]:
        done = min(int(link["downloads"] or 0), int(link["max_downloads"]))
        left = int(link["max_downloads"]) - done
        out["downloads_bar"] = {"left": left, "max": int(link["max_downloads"]), "done": done,
                                "percent": int(round(100 * left / int(link["max_downloads"])))}
    return out


def _fingerprint(root: dict, rel: str, entry) -> dict | None:
    """La huella del archivo, si el índice la tiene y es de este archivo tal como está (mismo tamaño y fecha): para
    comprobar lo descargado. No se calcula aquí (sería leerlo entero en cada visita)."""
    from ....core.finder import duplicates  # noqa: PLC0415
    try:
        return duplicates.fingerprint(get_db(), root, rel, entry)
    except Exception:  # noqa: BLE001 (sin índice o sin poder leerlo: la página sale igual, sin huella)
        return None


def _try_password(token: str, link, root):
    cfg = settings()
    ip = client_ip()
    limiter = login_limiter()
    if start_attempt(ip, link["uid"], "links"):
        _record(link, "refused", detail=detail_of(reason="throttled"))
        flash(_("Too many failed attempts. Wait a few minutes."), "error")
    elif links.check_password(link, request.form.get("password", "")):
        limiter.record_success(ip, link["uid"], scope="links")
        _unlock(link)
        _record(link, "unlocked")
        return redirect(url_for("links.public", token=token))
    else:
        limiter.record_failure(ip, link["uid"], scope="links")
        blocking.record_offense(get_db(), cfg, ip, "login_failed")
        _audit("link_password_failed", link, root, link["rel"])
        _record(link, "password_failed")
        flash(_("Wrong password."), "error")
    return redirect(url_for("links.public", token=token))


def _counted(link) -> bool:
    """Suma la descarga; False (y nada que descargar) si ya no quedaban."""
    return links.add_download(get_db(), link["id"])


def _for_download(token: str, is_dir: bool):
    """Lo común de descargar un archivo (``is_dir=False``) o una carpeta como ZIP desde un enlace: el enlace abierto
    y de descarga, lo pedido (``?path=``) del tipo que toca y una descarga más contada. Devuelve
    ``((link, root, rel, entry), None)`` o ``(None, respuesta)`` (la página del enlace que ya no vale, o 410 si se
    gastaron las descargas)."""
    opened, error = _open(token)
    if error:
        return None, error
    link, _owner, root, _perms = opened
    if link["mode"] != "download" or not _unlocked(link) or (is_dir and not link["is_dir"]):
        abort(404)
    rel, entry = _target(link, root, request.args.get("path", ""))
    if entry.is_dir != is_dir:
        abort(404)
    if (refused := _blocked(link, root, rel, is_dir)) is not None:
        return None, refused
    if is_dir:                               # el sitio, antes de contarla: sin él no se gasta ninguna
        take_place()
    else:
        take_place_for(root, rel)
    if not _counted(link):
        _record(link, "refused", rel=rel, detail=detail_of(reason="used_up"))
        return None, _gone(410)
    return (link, root, rel, entry), None


def _link_guard(link, root: dict, rel: str) -> TransferGuard:
    """Una descarga larga desde un enlace se corta a mitad si lo revocan o caduca, o si quien lo creó deja de poder
    compartir eso (cuenta desactivada, carpeta o permiso perdidos: :func:`links.resolve`, como en cada visita)."""
    link_id = link["id"]

    def check() -> str:
        conn, cfg = get_db(), settings()
        now = links.get_by_id(conn, link_id)
        if now is None or links.state(now) in ("revoked", "expired"):
            return "link_closed"
        try:
            links.resolve(conn, cfg, now)
        except links.LinkError:
            return "no_access"
        return "hidden" if storage.is_hidden(cfg, rel) else ""

    def cut(reason: str) -> None:
        _audit("download_cut", link, root, rel, reason=reason)
        _record(link, "refused", rel=rel, detail=detail_of(reason=reason, stage="download"))

    return TransferGuard(check, cut)


@bp.route("/s/<token>/download")
def public_download(token: str):
    found, error = _for_download(token, is_dir=False)
    if error:
        return error
    link, root, rel, entry = found
    _audit("link_downloaded", link, root, rel)
    _record(link, "download", rel=rel, detail=detail_of(size=entry.size))
    return send_entry(root, rel, entry, guard=_link_guard(link, root, rel))


@bp.route("/s/<token>/zip")
def public_zip(token: str):
    found, error = _for_download(token, is_dir=True)
    if error:
        return error
    link, root, rel, _entry = found
    _audit("link_downloaded", link, root, rel, mode="zip")
    _record(link, "zip", rel=rel)
    return zip_response(settings(), [(root, rel)], guard=_link_guard(link, root, rel))


@bp.route("/s/<token>/upload", methods=["POST"])
@takes_files("POST")
def public_upload(token: str):
    """Guarda lo que se envía a un buzón. A quien sube no se le cuenta por qué falló al escribir, porque eso habla
    del servidor; el dueño ve en la actividad lo que se rechazó."""
    opened, error = _open(token)
    if error:
        return error
    link, _owner, root, _perms = opened
    if link["mode"] != "upload" or not _unlocked(link):
        abort(404)
    rel, entry = _target(link, root, "")
    if not entry.is_dir:
        abort(404)
    before_body()
    cfg = settings()
    saved, errors = [], []
    for item in request.files.getlist("files"):
        if not item or not item.filename:
            continue
        try:
            final, size = files_core.receive(get_db(), cfg, root, rel, item.filename, item.save)
        except files_core.UploadRefused as exc:
            # A quien sube por un enlace no se le cuentan detalles del servidor
            reason = {"write": _("write error"), "in_use": _("The folder is in use: try again later.")}.get(
                exc.reason, exc.message)
            errors.append(f"{exc.name}: {reason}")
            if exc.reason in ("quota_exceeded", "too_large"):
                _record(link, "refused", rel=backends.join_rel(rel, exc.name), detail=detail_of(reason=exc.reason))
            continue
        links.add_upload(get_db(), link["id"])
        saved.append(backends.name_of(final))
        _audit("link_uploaded", link, root, final, size=size)
        _record(link, "upload", rel=final, detail=detail_of(size=size))
    flash_outcome(ngettext("%(num)d file uploaded.", "%(num)d files uploaded.", len(saved)) if saved else None,
                  errors)
    return redirect(url_for("links.public", token=token))
