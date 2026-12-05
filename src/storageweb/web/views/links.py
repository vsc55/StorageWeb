"""Enlaces para compartir (``core/links.py``).

* Públicas (sin sesión): ``/s/<token>`` (la página: contraseña si la tiene, el archivo, el contenido de la carpeta
  o el buzón para subir), ``/s/<token>/download`` y ``/s/<token>/zip`` (``?p=`` = ruta dentro de lo compartido) y
  ``/s/<token>/upload``. Siempre con ``Referrer-Policy: no-referrer`` (el token va en la dirección), sin caché y
  marcadas para no indexarse. Un token que no existe cuenta como infracción de la IP (``bad_token``) y una
  contraseña equivocada como un inicio de sesión fallido (limitador por IP y enlace).
* Con sesión: ``POST /links`` (crear, JSON, desde el explorador), ``GET /links/at`` (los enlaces activos de un
  archivo o carpeta: la ventana de la columna «Compartido»), ``POST /links/<uid>/edit`` (cambiarlo) y
  ``POST /links/<uid>/revoke`` (quitarlo; su dueño o un administrador).
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone

from flask import (Blueprint, abort, flash, g, jsonify, make_response, redirect, render_template, request, session,
                   url_for)

from ... import metrics
from ...clock import iso_ago, iso_in, local_today, utcnow, zone_of
from ...core import backends, ipban, links, preview, quota, storage
from ...core import files as files_core
from ...core.permissions import is_admin
from ...core.security import PathError
from ... import qr
from ...i18n import _, duration_since, duration_until, format_datetime, format_size, ngettext
from ... import patterns
from ..context import boot_config, external_url, get_db, login_limiter, runtime, settings
from ..downloads import attachment, csv_response, send_entry, zip_response
from ..forms import flash_outcome, next_url, remembered
from ..guards import TransferGuard, audit_event, client_ip, login_required, safe_next, wants_json

bp = Blueprint("links", __name__)

UNLOCK_SECONDS = 3600          # una contraseña correcta vale una hora en ese navegador
_SESSION_KEY = "share_unlocked"


@bp.after_request
def _headers(response):
    if (request.endpoint or "").startswith("links.public"):
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# --------------------------------------------------------------------------- crear y revocar (con sesión)

@bp.route("/links", methods=["POST"])
@login_required
def create():
    """Crea un enlace de ``root``/``path`` (el explorador). Contesta en JSON con su dirección."""
    cfg = settings()
    try:
        root = storage.find_root(g.user, cfg, request.form.get("root", ""))
    except storage.RootNotFound:
        abort(404)
    from ...core import integrity  # noqa: PLC0415
    try:                                   # en cuarentena (Integridad): ni compartirlo (el enlace no serviría)
        integrity.refuse(get_db(), cfg, g.user, root, request.form.get("path", ""), folder=True, attempt="web:share",
                         ip=client_ip())
    except integrity.Blocked as exc:
        return jsonify(error=exc.message), 423
    days = request.form.get("days", "")
    limit = request.form.get("max_downloads", "").strip()
    try:
        link, token = links.create(
            get_db(), cfg, runtime().secrets_key, g.user, root, request.form.get("path", ""),
            mode=request.form.get("mode", "download"), days=int(days) if days.strip() else None,
            password=request.form.get("password", ""), max_downloads=int(limit) if limit else None,
            note=request.form.get("note", ""))
    except ValueError:
        return jsonify(error=_("Write whole numbers for the days and the downloads.")), 400
    except links.LinkError as exc:
        return jsonify(error=exc.message), 400
    detail = ", ".join(filter(None, [link["mode"], f"{days}d" if days else None,
                                     "password" if link["password_hash"] else None,
                                     f"max={link['max_downloads']}" if link["max_downloads"] else None]))
    audit_event("link_created", f"{link['root']}:/{link['rel']}", detail)
    _record(link, "created", detail=f"{g.user['username']}: {detail}")
    return jsonify(url=external_url("links.public", token=token), uid=link["uid"], mode=link["mode"],
                   expires=format_datetime(link["expires_at"]) if link["expires_at"] else "",
                   mine=url_for("profile.section", section="links"))


@bp.route("/links/<uid>/revoke", methods=["POST"])
@login_required
def revoke(uid: str):
    """Deja de compartir: el dueño, o un administrador (cualquiera). El enlace y su historial se quedan."""
    link = links.revoke(get_db(), uid, g.user, admin=is_admin(g.user), ip=client_ip(),
                        user_agent=request.user_agent.string)
    if link is None:
        abort(404)
    audit_event("link_revoked", f"{link['root']}:/{link['rel']}", f"owner={link['owner']}")
    if wants_json():
        return jsonify(message=_("Link removed: it no longer works."))
    flash(_("Link removed: it no longer works."), "info")
    return redirect(safe_next(request.form.get("next")))


@bp.route("/links/at")
@login_required
def at():
    """Los enlaces activos de un archivo o carpeta (``?root=&path=``): la ventana que abre la columna «Compartido» del
    explorador (static/js/files/link-list.js), con su dirección para quien lo creó y cambiar o quitar los suyos (o
    cualquiera, un administrador)."""
    cfg = settings()
    try:
        root = storage.find_root(g.user, cfg, request.args.get("root", ""))
        rel = backends.clean_rel(request.args.get("path", ""))
    except (storage.RootNotFound, PathError):
        abort(404)
    key, admin, db = runtime().secrets_key, is_admin(g.user), get_db()
    # Los activos y también los caducados y los quitados (sus pestañas)
    every = links.at(db, g.user, root, rel, every=True)
    acts = links.activity(db, [i["uid"] for i in every])
    soon = iso_in(days=2)
    for item in every:
        token = links.token_of(item, key) if item["mine"] and item["state"] != "revoked" else ""
        item["url"] = external_url("links.public", token=token) if token else ""
        item["qr"] = url_for("links.qr_image", uid=item["uid"]) if item["url"] else ""     # su imagen (links.qr_image)
        item["can_change"] = (item["mine"] or admin) and item["state"] != "revoked"
        item["act"] = acts.get(item["uid"]) or {"opened": 0, "downloads": 0, "uploads": 0, "refused": 0, "last": ""}
        # Lo que enseñan los diseños: cuánto falta («en 7 días»), cuánto hace del último uso y el tono de su pastilla
        left = duration_until(item["expires_at"])
        item["left"] = _("in %(time)s", time=left) if left else ("" if not item["expires_at"] else _("expired"))
        item["soon"] = item["state"] == "ok" and bool(item["expires_at"]) and item["expires_at"] <= soon
        # Cuánto apremia (la raya y el color de su barra): 1 con 7 días o menos, 2 con 5 o menos, 3 con 2 o menos
        item["urgency"] = (0 if item["state"] != "ok" or not item["expires_at"] else
                           3 if item["soon"] else next((u for u, days in URGENCY if item["expires_at"] <= iso_in(days=days)), 0))
        item["last_ago"] = _("%(time)s ago", time=duration_since(item["act"]["last"])) if item["act"]["last"] else ""
        item["tone"] = "bad" if item["state"] != "ok" else ("warn" if item["soon"] else "ok")
        item["badge"] = _("Expires %(left)s", left=item["left"]) if item["soon"] else links.STATE_LABELS[item["state"]]
        if item["expires_at"] and item["state"] in ("ok", "used_up"):
            item.update(_life(cfg, item))          # su barra de días
    items = [i for i in every if i["state"] in ("ok", "used_up")]
    top = max((i["downloads"] for i in items), default=0) or 1
    for item in items:                     # la barra de descargas de cada fila: frente al más descargado
        item["spark"] = round(100 * item["downloads"] / top)
    opts = links.options(cfg)
    ctx = {"items": items, "days": links.allowed_days(cfg),
           "require_password": bool(opts.get("require_password")), "password_min": links.PASSWORD_MIN,
           "extend_days": int(opts.get("default_days") or 7), "MODE_LABELS": links.MODE_LABELS,
           "EVENT_LABELS": links.EVENT_LABELS, "expired": [i for i in every if i["state"] == "expired"],
           "revoked": [i for i in every if i["state"] == "revoked"]}
    if every:
        events = {}
        for e in links.latest_events(db, [i["uid"] for i in every], 12):
            events.setdefault(e["link_uid"], []).append(e)
        ctx["events"] = events
    ctx["summary"] = _links_summary(cfg, db, items)
    return render_template("_links_at.html", **ctx)


@bp.route("/links/<uid>/qr.png")
@login_required
def qr_image(uid: str):
    """El código QR de la dirección de un enlace como imagen PNG (para verlo, copiarlo o, con ``?download=1``,
    descargarlo). Solo su dueño, como la dirección, y mientras no esté quitado."""
    link = links.get(get_db(), uid)
    token = links.token_of(link, runtime().secrets_key) if link is not None and link["user_id"] == g.user["id"]         and not link["revoked_at"] else ""
    image = qr.png(external_url("links.public", token=token)) if token else b""
    if not image:
        abort(404)
    if request.args.get("download"):
        return attachment(image, "image/png", f"QR {link['note'] or link['rel'].rsplit('/', 1)[-1]}.png")
    resp = make_response(image)
    resp.headers["Content-Type"] = "image/png"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


LIFE_BLOCKS = 14                 # bloques de la barra de vida, como mucho
URGENCY = ((2, 5), (1, 7))       # (nivel, días que le quedan como mucho); el 3, 2 días o menos («caduca pronto»)


def _life(cfg: dict, link: dict) -> dict:
    """La barra de días de un enlace con caducidad: un bloque por día de lo que dura (``life_blocks``, encendidos los
    que quedan), cuánto le queda («quedan 5 días de 7») y, para cuando caduca pronto, cuándo dicho con palabras
    («caduca mañana, 15:34»)."""
    created, expires = datetime.fromisoformat(link["created_at"]), datetime.fromisoformat(link["expires_at"])
    now = utcnow()
    total, left = (expires - created).total_seconds(), max((expires - now).total_seconds(), 0)
    days = max(1, round(total / 86400))
    hour = format_datetime(link["expires_at"], "HH:mm")
    day = expires.astimezone(zone_of(cfg)).date()
    today = local_today(cfg)
    when = (_("expires today, %(time)s", time=hour) if day == today else
            _("expires tomorrow, %(time)s", time=hour) if day == today + timedelta(days=1) else
            _("Expires %(when)s", when=format_datetime(link["expires_at"])))
    hours = max(1, round(left / 3600))
    if hours >= 24:                          # 23 h 59 min es «1 día», no «24 horas»
        rest = ngettext("%(num)s day left of %(total)s", "%(num)s days left of %(total)s", round(left / 86400), total=days)
    else:
        rest = ngettext("%(num)s hour left of %(total)s", "%(num)s hours left of %(total)s", hours,
                        total=ngettext("%(num)s day", "%(num)s days", days))
    # Un bloque por día de lo que dura (con más de LIFE_BLOCKS días, LIFE_BLOCKS bloques, cada uno su parte): los que
    # quedan, encendidos
    blocks = min(days, LIFE_BLOCKS)
    lit = min(blocks, max(1, math.ceil(blocks * left / total))) if total > 0 else 1
    return {"soon_text": when, "life_blocks": [i >= blocks - lit for i in range(blocks)], "life_text": rest}


def _links_summary(cfg: dict, db, items: list[dict]) -> dict:
    """La cabecera de «Resumen y actividad»: cuántos, sus accesos y descargas, el último acceso, los que caducan esta
    semana y, de cada uno de los últimos 14 días (en la zona horaria de StorageWeb), los accesos y las descargas."""
    today, zone = local_today(cfg), zone_of(cfg)
    days = {today - timedelta(days=n): {"opened": 0, "downloads": 0} for n in range(14)}
    for at, event in links.events_since(db, [i["uid"] for i in items], iso_ago(days=15), ("opened", "download", "zip")):
        day = datetime.fromisoformat(at).astimezone(zone).date()
        if day in days:
            days[day]["opened" if event == "opened" else "downloads"] += 1
    top = max((max(v.values()) for v in days.values()), default=0) or 1
    week = iso_in(days=7)
    return {"count": len(items), "downloads": sum(i["downloads"] for i in items),
            "visits": sum(i["act"].get("opened", 0) for i in items),
            "last": max((i["act"].get("last") or "" for i in items), default=""),
            "expiring": sum(1 for i in items if i["expires_at"] and i["expires_at"] <= week),
            "soon": sum(1 for i in items if i["soon"]),
            "bars": [{"day": d, "opened": v["opened"], "downloads": v["downloads"], "opened_pct": round(100 * v["opened"] / top),
                      "downloads_pct": round(100 * v["downloads"] / top)} for d, v in sorted(days.items())]}


@bp.route("/links/<uid>/edit", methods=["POST"])
@login_required
def edit(uid: str):
    """Cambia un enlace (desde la ventana de la columna «Compartido»): cuánto dura desde ahora (``days``; ``keep``:
    como estaba), una contraseña nueva o quitarla, el límite de descargas y el mensaje. JSON."""
    form = request.form
    days, limit = form.get("days", "keep"), form.get("max_downloads")        # lo que no se manda, como estaba
    pw = form.get("pw")                      # la contraseña como Mantener / Cambiar / Quitar (sin él: el campo manda)
    try:
        link = links.update(get_db(), settings(), uid, g.user, admin=is_admin(g.user),
                            days=None if days in ("", "keep") else int(days),
                            password=form.get("password", "") if pw in (None, "set") else "",
                            clear_password=form.get("clear_password") == "1" or pw == "clear",
                            max_downloads=links.KEEP if limit is None else (int(limit) if limit.strip() else None),
                            note=form.get("note", links.KEEP))
    except ValueError:
        return jsonify(error=_("Write whole numbers for the days and the downloads.")), 400
    except links.LinkError as exc:
        return jsonify(error=exc.message), 400
    detail = ", ".join(filter(None, [f"{days}d" if days not in ("", "keep") else None,
                                     "password" if form.get("password") else
                                     ("no-password" if form.get("clear_password") == "1" else None),
                                     f"max={link['max_downloads']}" if link["max_downloads"] else None])) or None
    audit_event("link_changed", f"{link['root']}:/{link['rel']}", detail)
    _record(link, "changed", detail=f"{g.user['username']}: {detail or ''}".strip())
    return jsonify(message=_("Link changed."))


# --------------------------------------------------------------------------- las páginas públicas

def _gone(code: int = 404):
    return render_template("link_gone.html", current_user=None, code=code), code


QUARANTINE_REF = "Q423"      # lo que enseña un enlace a algo en cuarentena: genérico, con esta referencia interna


def _blocked(link, root, rel: str, folder: bool):
    """Si lo que se pide del enlace está en cuarentena (Integridad; una carpeta, si lleva algo dentro), la página de
    «no está disponible» genérica, sin decir por qué (solo la referencia :data:`QUARANTINE_REF`, para quien lo
    administra), y queda en la actividad del enlace. ``None`` si no."""
    from ...core import integrity  # noqa: PLC0415
    try:
        integrity.refuse(get_db(), settings(), None, root, rel, folder=folder, ip=client_ip(),
                         attempt=f"link:{(request.endpoint or '').rsplit('.', 1)[-1]}")
    except integrity.Blocked:
        _record(link, "refused", path=rel, detail="integrity")
        return render_template("link_gone.html", current_user=None, code=404, ref=QUARANTINE_REF), 404
    return None


def _open(token: str):
    """``(enlace, dueño, carpeta, permisos)`` o una respuesta de error (no existe, caducó, ya no funciona)."""
    link = links.find(get_db(), token)
    if link is None:
        ipban.offense(get_db(), settings(), client_ip(), "bad_token")
        return None, _gone(404)
    state = links.state(link)
    if state != "ok":
        _record(link, "refused", detail=state)
        return None, _gone(410)
    if not links.enabled(settings()):
        _record(link, "refused", detail="off")
        return None, _gone(404)
    try:
        owner, root, perms = links.resolve(get_db(), settings(), link)
    except links.LinkError:
        _record(link, "refused", detail="unavailable")
        return None, _gone(404)
    return (link, owner, root, perms), None


def _record(link, event: str, *, path: str | None = None, detail: str | None = None) -> None:
    """Apunta el suceso con la IP y el navegador de esta petición (la trazabilidad del enlace)."""
    links.record(get_db(), link, event, path=path, ip=client_ip(), user_agent=request.user_agent.string,
                 detail=detail)


def _unlocked(link) -> bool:
    if not link["password_hash"]:
        return True
    until = (session.get(_SESSION_KEY) or {}).get(link["uid"], 0)
    return until > time.time()


def _unlock(link) -> None:
    opened = {k: v for k, v in (session.get(_SESSION_KEY) or {}).items() if v > time.time()}
    opened[link["uid"]] = time.time() + UNLOCK_SECONDS
    session[_SESSION_KEY] = opened


def _target(link, root, sub: str) -> tuple[str, object]:
    """La ruta en la carpeta de StorageWeb y su ``Entry``; 404 si sale de lo compartido, está oculta o no existe."""
    try:
        rel = links.inside(link, sub)
    except links.LinkError:
        abort(404)
    if storage.is_hidden(settings(), rel):
        abort(404)
    try:
        entry = root["backend"].stat(rel)
    except backends.BackendError as exc:
        abort(502, description=exc.message)
    if entry is None:
        abort(404)
    return rel, entry


def _audit(action: str, link, root: dict, rel: str, detail: str = "") -> None:
    audit_event(action, f"{root['name']}:/{rel}",
                " ".join(filter(None, [f"link={link['uid'][:8]}", f"owner={link['owner']}", detail])))


def listing_context(rows: list, session_key: str, owner_id: int | None = None) -> tuple[list, dict]:
    """La lista de enlaces de *Mi perfil* (``owner_id``: los de esa cuenta) o de *Acceso → Enlaces para compartir*
    (todos): el
    filtro recordado en ``session_key``, los enlaces de la pestaña elegida y lo que usan las plantillas
    (``_link_filter.html``)."""
    show = remembered("show", session_key, links.BUCKETS, "active")
    deleted = links.deleted_history(get_db(), owner_id)
    shown, counts = links.split(rows, show, len(deleted))
    return shown, {"link_show": show, "link_counts": counts, "deleted_links": deleted if show == "deleted" else [],
                   "BUCKETS": links.BUCKETS, "bucket_label": links.bucket_label, "MODE_LABELS": links.MODE_LABELS,
                   "STATE_LABELS": links.STATE_LABELS,
                   "link_activity": links.activity(get_db(), [r["uid"] for r in shown])}


@bp.route("/s/<token>", methods=["GET", "POST"])
def public(token: str):
    opened, error = _open(token)
    if error:
        return error
    link, owner, root, _perms = opened
    if request.method == "POST" and link["password_hash"] and not _unlocked(link):
        return _try_password(token, link, root)
    if not _unlocked(link):
        if request.method == "GET":
            _record(link, "opened", detail="password")
        return render_template("share.html", current_user=None, state="locked", link=link, token=token,
                               owner=owner, **_bars(link), **_look())
    cfg = settings()
    context = dict(current_user=None, state="open", link=link, token=token, owner=owner,
                   expires=format_datetime(link["expires_at"]) if link["expires_at"] else "",
                   left=(link["max_downloads"] - link["downloads"]) if link["max_downloads"] else None,
                   **_bars(link), **_look())
    if link["mode"] == "upload":
        _record(link, "opened")
        context.update(max_upload_mb=boot_config()["server"]["max_upload_mb"],
                       max_file_size_mb=cfg["storage"]["max_file_size_mb"])
        return render_template("share.html", **context)
    sub = request.args.get("p", "")
    rel, entry = _target(link, root, sub)
    if not entry.is_dir and (refused := _blocked(link, root, rel, False)) is not None:
        return refused
    _record(link, "opened", path=rel)
    if not entry.is_dir:
        links.touch(get_db(), link["id"])
        name = backends.name_of(rel)
        context.update(file={"name": name, "size": format_size(entry.size), "ext": preview.extension(name).upper(),
                             "mtime": format_datetime(datetime.fromtimestamp(entry.mtime, timezone.utc))},
                       sub=sub, fingerprint=_fingerprint(root, rel, entry))
        return render_template("share.html", **context)
    try:
        listing = storage.list_directory(root, rel, cfg["storage"]["show_hidden"], hidden=patterns.of(cfg))
    except (PermissionError, backends.BackendError):
        abort(502)
    size = cfg["storage"]["page_size"]
    here = sub.strip("/")
    crumbs = [("", link["rel"].split("/")[-1] if link["rel"] else root["label"])]
    acc = []
    for part in [p for p in here.split("/") if p]:
        acc.append(part)
        crumbs.append(("/".join(acc), part))
    rows = [{"name": e["name"], "is_dir": e["is_dir"], "size": e["size"], "mtime": e["mtime"],
             "p": backends.join_rel(here, e["name"]) if here else e["name"]} for e in listing]
    context.update(rows=rows[:size], more=max(0, len(rows) - size), crumbs=crumbs, sub=here,
                   parent=("/".join(here.split("/")[:-1]) if here else None))
    links.touch(get_db(), link["id"])
    return render_template("share.html", **context)


def _look() -> dict:
    """Cómo se ve la página (Sistema → Apariencia): su fondo (``share_bg``: la imagen subida o una ilustración; de los
    elegidos, uno al azar en cada visita) y su texto (``share_layout``: brand, who o none). Siempre en el tema oscuro
    (``current_theme``, por encima del de quien la abre): está pensada sobre el fondo oscuro de la imagen."""
    from ...core import branding  # noqa: PLC0415
    cfg = settings()
    return {"share_bg": branding.pick_share_art(cfg),
            "share_layout": cfg["branding"].get("share_layout") or "brand",
            "share_panel": cfg["branding"].get("share_panel") or "card", "current_theme": "dark"}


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
    from ...core.finder import duplicates  # noqa: PLC0415
    try:
        return duplicates.fingerprint(get_db(), root, rel, entry)
    except Exception:  # noqa: BLE001 (sin índice o sin poder leerlo: la página sale igual, sin huella)
        return None


def _try_password(token: str, link, root):
    cfg = settings()
    ip = client_ip()
    limiter = login_limiter()
    if limiter.is_blocked(ip, link["uid"], scope="link"):
        _record(link, "refused", detail="locked")
        flash(_("Too many failed attempts. Wait a few minutes."), "error")
    elif links.check_password(link, request.form.get("password", "")):
        limiter.success(ip, link["uid"], scope="link")
        _unlock(link)
        _record(link, "unlocked")
        return redirect(url_for("links.public", token=token))
    else:
        limiter.failure(ip, link["uid"], scope="link")
        ipban.offense(get_db(), cfg, ip, "login_failed")
        _audit("link_password_failed", link, root, link["rel"])
        _record(link, "password_failed")
        flash(_("Wrong password."), "error")
    return redirect(url_for("links.public", token=token))


def _counted(link) -> bool:
    """Suma la descarga; False (y nada que descargar) si ya no quedaban."""
    return links.count_download(get_db(), link["id"])


def _for_download(token: str, folder: bool):
    """Lo común de descargar un archivo (``folder=False``) o una carpeta como ZIP desde un enlace: el enlace abierto
    y de descarga, lo pedido (``?p=``) del tipo que toca y una descarga más contada. Devuelve
    ``((link, root, rel, entry), None)`` o ``(None, respuesta)`` (la página del enlace que ya no vale, o 410 si se
    gastaron las descargas)."""
    opened, error = _open(token)
    if error:
        return None, error
    link, _owner, root, _perms = opened
    if link["mode"] != "download" or not _unlocked(link) or (folder and not link["is_dir"]):
        abort(404)
    rel, entry = _target(link, root, request.args.get("p", ""))
    if entry.is_dir != folder:
        abort(404)
    if (refused := _blocked(link, root, rel, folder)) is not None:
        return None, refused
    if not _counted(link):
        _record(link, "refused", path=rel, detail="used_up")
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

    def cut(why: str) -> None:
        _audit("download_cut", link, root, rel, why)
        _record(link, "refused", path=rel, detail=f"cut:{why}")

    return TransferGuard(check, cut)


@bp.route("/s/<token>/download")
def public_download(token: str):
    found, error = _for_download(token, folder=False)
    if error:
        return error
    link, root, rel, entry = found
    _audit("link_download", link, root, rel)
    _record(link, "download", path=rel, detail=str(entry.size))
    metrics.inc("storageweb_link_downloads_total")
    return send_entry(root, rel, entry, guard=_link_guard(link, root, rel))


@bp.route("/s/<token>/zip")
def public_zip(token: str):
    found, error = _for_download(token, folder=True)
    if error:
        return error
    link, root, rel, _entry = found
    _audit("link_download", link, root, rel, "zip")
    _record(link, "zip", path=rel)
    return zip_response(settings(), [(root, rel)], guard=_link_guard(link, root, rel))


@bp.route("/s/<token>/upload", methods=["POST"])
def public_upload(token: str):
    opened, error = _open(token)
    if error:
        return error
    link, _owner, root, _perms = opened
    if link["mode"] != "upload" or not _unlocked(link):
        abort(404)
    rel, entry = _target(link, root, "")
    if not entry.is_dir:
        abort(404)
    cfg = settings()
    limit = int(cfg["storage"]["max_file_size_mb"] or 0) * 1024 * 1024
    saved, errors = [], []
    for item in request.files.getlist("files"):
        if not item or not item.filename:
            continue
        try:
            final, size = files_core.receive(cfg, root, rel, item.filename, item.save, max_bytes=limit)
        except files_core.UploadRefused as exc:
            # A quien sube por un enlace no se le cuentan detalles del servidor
            reason = _("write error") if exc.reason == "write" else exc.message
            errors.append(f"{exc.name}: {reason}")
            if exc.reason in ("quota", "too_large"):
                _record(link, "refused", path=backends.join_rel(rel, exc.name), detail=exc.reason)
            continue
        quota.record(root, size)
        links.count_upload(get_db(), link["id"])
        saved.append(backends.name_of(final))
        _audit("link_upload", link, root, final, str(size))
        _record(link, "upload", path=final, detail=str(size))
    flash_outcome(ngettext("%(num)d file uploaded.", "%(num)d files uploaded.", len(saved)) if saved else None,
                  errors)
    return redirect(url_for("links.public", token=token))


# --------------------------------------------------------------------------- actividad (con sesión)

def _own_link(uid: str):
    """El enlace ``uid`` si es de quien pregunta o si es administrador; si no, 404. Uno que la limpieza ya borró
    se reconstruye desde su historial (:func:`links.history_link`) y es de la cuenta que figura como dueña en él, por
    su id (no por el nombre: otra cuenta creada después con el mismo nombre no es su dueña)."""
    link = links.get(get_db(), uid)
    if link is None:
        link = links.history_link(get_db(), uid)
        if link is None or ((link["user_id"] is None or link["user_id"] != g.user["id"]) and not is_admin(g.user)):
            abort(404)
        return link
    if link["user_id"] != g.user["id"] and not is_admin(g.user):
        abort(404)
    return link


@bp.route("/links/<uid>/activity")
@login_required
def activity(uid: str):
    """Todo lo que ha pasado con un enlace: cuándo, qué, desde qué IP y con qué navegador."""
    link = _own_link(uid)
    events = links.events(get_db(), uid)
    summary = links.activity(get_db(), [uid]).get(uid, {"opened": 0, "downloads": 0, "uploads": 0, "refused": 0,
                                                       "last": ""})
    return render_template("link_activity.html", link=link, events=events, summary=summary,
                           state=links.state(link), STATE_LABELS=links.STATE_LABELS, MODE_LABELS=links.MODE_LABELS,
                           EVENT_LABELS=links.EVENT_LABELS, REFUSED_LABELS=links.REFUSED_LABELS,
                           back=next_url(url_for("profile.section", section="links",
                                                 show="deleted" if link.get("deleted") else None))
                           if isinstance(link, dict) else url_for("profile.section", section="links"))


@bp.route("/links/<uid>/activity.csv")
@login_required
def activity_csv(uid: str):
    """El historial en CSV (para guardarlo o cruzarlo con otros registros)."""
    link = _own_link(uid)
    rows = [[e["at"], e["event"], e["path"] or "", e["ip"] or "", e["user_agent"] or "", e["detail"] or "",
             e["link_uid"], e["owner"] or "", e["target"] or ""] for e in links.events(get_db(), uid)]
    audit_event("link_activity_exported", f"{link['root']}:/{link['rel']}", f"owner={link['owner']}")
    return csv_response(["at", "event", "path", "ip", "user_agent", "detail", "link", "owner", "target"], rows,
                        f"link-{uid[:8]}.csv")
