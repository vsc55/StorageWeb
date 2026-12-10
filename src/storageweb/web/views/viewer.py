"""Visor y editor de archivos: ``/view``, ``/inline`` (imágenes, PDF, vídeo y audio en línea), ``/thumb``
(miniaturas), ``/diagram-frame`` (el marco aislado de Mermaid) y ``/edit``.

Son rutas del blueprint ``files`` (``files.view``, ``files.edit``…), que este módulo amplía: ``files.py`` lo
importa al final. Los ayudantes comunes del explorador (la raíz, los permisos, la auditoría) vienen de allí.
"""
from __future__ import annotations

from urllib.parse import unquote, urlsplit

from flask import (Response, abort, current_app, flash, make_response, redirect, render_template, request, send_file,
                   url_for)
from markupsafe import Markup, escape

from ... import patterns
from ...core import backends, preview, quota, storage
from ...core.preview import markdown
from ...core.preview import thumbnails
from ...i18n import _, format_size
from ..context import settings
from ..downloads import SANDBOX, etag, send_entry
from ..guards import login_required, safe_next, transfer_guard
from .files import _audit, _file, _perms, bp

_reason = backends.error_text


def _read_text(r: dict, rel: str, entry, limit: int) -> preview.Content:
    """El texto del archivo para el visor o el editor (``preview.read_text``): 404 si ya no está, 502 si el
    almacenamiento falla."""
    try:
        return preview.read_text(r["backend"], rel, entry.size, limit=limit)
    except FileNotFoundError:
        abort(404)
    except backends.BackendError as exc:
        abort(502, description=exc.message)


def _lang_label(name: str) -> str:
    """El nombre del lenguaje del archivo para la etiqueta del visor y del editor («Python»), o ``""``."""
    lang = preview.language_of(name)
    return preview.language_label(lang) if lang else ""


# --------------------------------------------------------------------------- visor

def _md_link(root: dict, rel: str):
    """Dirección de un enlace del documento: http(s) y mailto tal cual; una ruta de la misma raíz, al visor o
    a la descarga; cualquier otra cosa (``javascript:``, ``data:``, otro servidor sin esquema, fuera de la
    raíz, oculto), ``None``: se ve el texto sin enlace."""
    def link(url: str) -> str | None:
        parts = urlsplit(url)
        if parts.scheme.lower() in ("http", "https", "mailto"):
            return url
        if parts.scheme or url.startswith("//"):
            return None
        target = preview.resolve(rel, url)
        if target is None or storage.is_hidden(settings(), target):
            return None
        kind = preview.kind_of(target, settings()["preview"])
        if kind is None:
            return url_for("files.download", root=root["name"], sub=target)
        anchor = f"#{markdown.HEADING_PREFIX}{markdown.slug(unquote(parts.fragment))}" \
            if parts.fragment and kind == "markdown" else ""
        return url_for("files.view", root=root["name"], sub=target) + anchor
    return link


def _md_image(root: dict, rel: str):
    """Solo imágenes de la misma raíz: las de fuera no se cargan (dirían a un tercero quién lee el documento)."""
    def image(url: str) -> str | None:
        parts = urlsplit(url)
        if parts.scheme or url.startswith("//"):
            return None
        target = preview.resolve(rel, url)
        if target is None or not preview.is_image(target) or storage.is_hidden(settings(), target):
            return None
        return url_for("files.download", root=root["name"], sub=target)
    return image


@bp.route("/diagram-frame")
def diagram_frame():
    """La página del marco aislado donde Mermaid dibuja un diagrama del visor. No lleva datos (el código llega
    por postMessage) ni necesita sesión. Su CSP la convierte en un origen opaco (``sandbox allow-scripts``):
    un fallo de Mermaid no alcanzaría las cookies ni la página. ``'self'`` y el origen explícito porque en un
    documento aislado algunos navegadores no casan ``'self'``."""
    options = settings()["preview"]
    if not (options["enabled"] and options["diagrams"]):
        abort(404)    # desactivados: Mermaid no llega al navegador
    origin = request.host_url.rstrip("/")
    rv = make_response(render_template("diagram_frame.html", dark=request.args.get("dark") == "1"))
    rv.headers["Content-Security-Policy"] = (
        f"sandbox allow-scripts; default-src 'none'; script-src 'self' {origin}; style-src 'unsafe-inline'; "
        f"img-src data:; font-src 'none'; connect-src 'none'; form-action 'none'; base-uri 'none'; "
        f"frame-ancestors 'self' {origin}")
    rv.headers["X-Frame-Options"] = "SAMEORIGIN"
    return rv


def _neighbours(r: dict, rel: str, options: dict) -> tuple[dict | None, dict | None]:
    """El archivo que se puede ver anterior y siguiente en su carpeta (las flechas del visor)."""
    try:
        siblings = storage.list_directory(r, backends.parent_rel(rel), settings()["storage"]["show_hidden"],
                                          hidden=patterns.of(settings()))
    except (PermissionError, backends.BackendError):
        siblings = []
    return preview.neighbours(siblings, rel, options)


# Cómo se sirve cada tipo en línea: siempre aislado (``sandbox``, un origen opaco), por si alguien abre la dirección
# suelta; dentro de un <img>, <video> o <audio> la política del archivo no cuenta. El PDF va en un marco del visor, así
# que además solo se puede enmarcar desde aquí; los visores de PDF de Edge/Chrome y Firefox lo abren aislado (probado
# con los dos). El tipo lo fija el servidor y va con ``nosniff``: el navegador nunca lo trata como una página.
_INLINE_CSP = {"pdf": f"{SANDBOX}; default-src 'none'; frame-ancestors 'self'"}


@bp.route("/inline/<root>/<path:sub>")
@login_required
def inline(root, sub):
    """El contenido de una imagen, un PDF, un vídeo o un audio para el visor, en línea y con rangos (saltar en un
    vídeo). Solo lo que el visor abre con los ajustes de ahora (``preview.*``) y con el tipo de
    ``preview.MEDIA_TYPES``; cualquier otra cosa, 404 (los demás archivos se descargan, como adjunto)."""
    r, rel, entry = _file(root, sub)
    name = backends.name_of(rel)
    kind = preview.kind_of(name, settings()["preview"])
    if kind not in preview.MEDIA_SETTINGS:
        abort(404)
    # Una vez por vista: el reproductor pide el vídeo por trozos (y al saltar, otros); solo cuenta la primera petición
    first = request.range is None or not request.range.ranges or request.range.ranges[0][0] == 0
    if first and request.method != "HEAD":
        _audit("download", r, rel, "view")
    rv = send_entry(r, rel, entry, mimetype=preview.mime_of(name), csp=_INLINE_CSP.get(kind, SANDBOX),
                    guard=transfer_guard([(r, rel)]))
    if kind == "pdf":
        rv.headers["X-Frame-Options"] = "SAMEORIGIN"     # el visor lo pone en un marco (el resto: DENY)
    rv.headers["Cross-Origin-Resource-Policy"] = "same-origin"   # ninguna otra web lo incrusta
    return rv


@bp.route("/thumb/<root>/<path:sub>")
@login_required
def thumbnail(root, sub):
    """La miniatura de una imagen (``core/preview/thumbnails``) para el explorador. Con permiso de descargar, como el archivo.
    La dirección lleva la fecha del archivo (``?v=``): cambia con él, así que el navegador la puede guardar días.
    No se audita (al abrir una carpeta se piden decenas); si no puede haberla, 404 y el explorador deja el icono."""
    r, rel, entry = _file(root, sub)
    try:
        path = thumbnails.get(settings(), r, rel, entry)
    except thumbnails.ThumbnailError as exc:
        if exc.busy:
            return Response(exc.message, 503, mimetype="text/plain", headers={"Retry-After": "5"})
        abort(404)
    rv = send_file(path, mimetype=thumbnails.mimetype(), conditional=True, etag=True, max_age=7 * 86400)
    rv.headers["Cache-Control"] = "private, max-age=604800"
    rv.headers["Content-Security-Policy"] = SANDBOX
    rv.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return rv


@bp.route("/view/<root>/<path:sub>")
@login_required
def view(root, sub):
    """El archivo en el navegador: Markdown renderizado (o su código), texto con números de línea, y la página que
    pone una imagen, un PDF, un vídeo o un audio en su elemento (el contenido llega de :func:`inline`). Nunca HTML del
    usuario: el Markdown pasa por ``core/preview/markdown.py`` y el HTML y el SVG se ven como código."""
    r, rel, entry = _file(root, sub)
    options = settings()["preview"]
    name = backends.name_of(rel)
    kind = preview.kind_of(name, options)
    back, read_only = _back(), request.args.get("ro") == "1"
    stay = _stay(back, read_only)
    if kind is None:     # visor desactivado, extensión fuera de la lista o bloqueada: se descarga
        return redirect(url_for("files.download", root=root, sub=rel))
    if kind not in preview.TEXT_KINDS:
        # Imagen, PDF, vídeo o audio: la página solo los pone en su sitio; el contenido lo sirve files.inline
        previous, following = _neighbours(r, rel, options) if not back else (None, None)
        return render_template(
            "view.html", root=r, rel=rel, name=name, parent=backends.parent_rel(rel),
            crumbs=storage.breadcrumbs(backends.parent_rel(rel)), kind=kind, media=kind,
            ext=preview.extension(name), size=format_size(entry.size),
            mtime=storage.mtime_text(entry.mtime),
            content=None, source=False, lines=[], html=None, toc=[], diagrams=0, lang="", lang_label="",
            highlight_md=False, previous=previous, following=following, window=None, can_edit=False,
            inline_url=url_for("files.inline", root=r["name"], sub=rel), back=back, stay=stay)
    source = kind != "markdown" or request.args.get("source") == "1"
    content = _read_text(r, rel, entry, options["max_mb"] * 1024 * 1024)
    window = None
    scroll_end = False
    first_line = 1
    if content.reason == "too_large" and kind != "markdown":
        # Texto grande: se ve por trozos. Un registro, de entrada por el final (lo último es lo que interesa); lo demás
        # (código, traducciones…), por el principio. ``?from=end`` (el botón Final) va al final, y solo entonces se baja
        # hasta la última línea; el Markdown necesita el documento entero
        asked = request.args.get("from", "")
        to_end = asked == "end" or (not asked and preview.is_log(name))
        start = None if to_end else (int(asked) if asked.isdigit() else 0)
        scroll_end = to_end
        limit = options["max_mb"] * 1024 * 1024
        before = request.args.get("before", "")
        if before.isdigit() and 0 < int(before) <= entry.size:
            # La parte que acaba justo donde empieza lo que el visor ya tiene (viewer.js, al subir)
            start = max(0, int(before) - limit)
            limit = int(before) - start
        try:
            window = preview.read_window(r["backend"], rel, entry.size, start, limit=limit)
            first_line = preview.line_at(r["backend"], rel, window.start)
        except (backends.BackendError, OSError) as exc:
            abort(502, description=getattr(exc, "message", None) or _reason(exc))
        if request.args.get("part") == "1":
            return _part(window, name, first_line)
        content = preview.Content(text=window.text, encoding=window.encoding, reason=window.reason)
    rendered = None
    if content.text is not None:
        _audit("download", r, rel, "view")
        if not source:
            try:
                rendered = markdown.render(content.text, link=_md_link(r, rel), image=_md_image(r, rel))
            except Exception:  # noqa: BLE001 — un documento raro no puede romper el visor: se ve su código
                current_app.logger.exception("Could not render %s:/%s as Markdown", r["name"], rel)
                source = True
    parent = backends.parent_rel(rel)
    previous, following = _neighbours(r, rel, options) if not back else (None, None)
    is_log = preview.extension(name) in preview.LOG
    # Colores del código (highlight.js en el navegador): no en los logs (tienen los suyos), ni por partes, ni en
    # archivos grandes (colorear varios MB bloquea la página un buen rato)
    lang = (preview.language_of(name) if options["highlight"] and source and window is None and not is_log
            and entry.size <= preview.HIGHLIGHT_MAX_BYTES else "")
    lines = content.lines if source else []
    lines_html = _lines_html(lines, is_log)
    return render_template(
        "view.html", root=r, rel=rel, name=name, parent=parent, crumbs=storage.breadcrumbs(parent), kind=kind,
        ext=preview.extension(name), size=format_size(entry.size),
        mtime=storage.mtime_text(entry.mtime),
        content=content, source=source, lines=lines, lines_html=lines_html,
        html=Markup(rendered.html) if rendered else None,   # seguro: lo genera core/preview/markdown (todo escapado)
        toc=rendered.toc if rendered else [],
        diagrams=rendered.diagrams if rendered and options["diagrams"] else 0,   # desactivados: se ve el código
        lang=lang, lang_label=_lang_label(name),
        highlight_md=bool(rendered and options["highlight"] and 'class="language-' in rendered.html),
        extra_languages=sorted(preview.EXTRA_LANGUAGES), needs_extra=lang in preview.EXTRA_LANGUAGES,
        previous=previous, following=following, max_mb=options["max_mb"], window=window, scroll_end=scroll_end,
        window_step=options["max_mb"] * 1024 * 1024, first_line=first_line if window else 1,
        window_label=_window_label(window.start, window.end, window.size) if window else "",
        loaded_max=preview.LOADED_MAX,
        can_edit=not read_only and window is None and _editable(content) and "edit" in _perms(r), back=back,
        stay=stay)


def view_url(root_name: str, rel: str, *, back: str | None = None, read_only: bool = False) -> str:
    """El enlace al visor desde otra página: ``back`` = a dónde vuelve su botón de la izquierda (esa página, con su
    consulta; sin él, la carpeta del archivo) y ``read_only`` = solo ver, sin *Editar* (p. ej. desde Buscar →
    Duplicados). Es un modo de la página, no un permiso: el editor sigue su propio permiso ``edit``."""
    return url_for("files.view", root=root_name, sub=rel, back=back or None, ro=1 if read_only else None)


def _stay(back: str, read_only: bool) -> dict:
    """Lo que el visor conserva al pasar de una parte a otra o entre Vista y Código: de dónde se vino y el modo."""
    return {k: v for k, v in (("back", back), ("ro", "1" if read_only else "")) if v}


def _back() -> str:
    """A dónde vuelve el botón de la izquierda si se llegó desde otra página que no es la carpeta (``?back=``, p. ej.
    Buscar → Duplicados): solo una ruta del propio sitio. Entonces no hay anterior/siguiente: se ve este archivo."""
    back = request.args.get("back", "")
    return back if back and safe_next(back) == back else ""


def _lines_html(lines: list[str], is_log: bool) -> Markup:
    """Las líneas, ya escapadas, en Python (un bucle de la plantilla por línea es varias veces más lento); las de un
    registro, con su nivel (avisos y errores en color)."""
    return Markup("".join(
        f'<li class="lvl-{level}">{escape(line)}</li>' if (level := preview.log_level(line) if is_log else "")
        else f"<li>{escape(line)}</li>" for line in lines))


def _window_label(start: int, end: int, size: int) -> str:
    if start <= 0 and end >= size:
        return _("Large file: you see all of it (%(size)s).", size=format_size(size))
    return _("Large file: you see a part of it, from %(start)s to %(end)s of %(size)s.",
             start=format_size(start), end=format_size(end), size=format_size(size))


def _part(window: preview.Window, name: str, first_line: int | None):
    """Una parte sola (``?part=1``), para que el visor la añada al bajar o al subir (viewer.js): sus líneas en HTML,
    dónde empieza y acaba, el número de su primera línea y el texto del rango que se verá con ella (``seen=S-E``: lo
    que la página ya tiene). No cuenta otra vez en la auditoría: es el mismo archivo que la página ya abrió."""
    if window.text is None:
        abort(415)
    seen = request.args.get("seen", "").split("-")
    start, end = window.start, window.end
    if len(seen) == 2 and all(x.isdigit() for x in seen):
        start, end = min(start, int(seen[0])), max(end, int(seen[1]))
    return {"html": str(_lines_html(window.lines, preview.extension(name) in preview.LOG)),
            "start": window.start, "end": window.end, "size": window.size, "line": first_line,
            "label": _window_label(start, end, window.size)}


def _editable(content: preview.Content) -> bool:
    """Solo texto en UTF-8 y entero: el Windows-1252 se lee con sustituciones y guardarlo lo estropearía."""
    return content.text is not None and content.encoding == "utf-8"


@bp.route("/edit/<root>/<path:sub>", methods=["GET", "POST"])
@login_required
def edit(root, sub):
    """Editar un archivo de texto en el navegador (permiso ``edit``; nunca en una carpeta de solo lectura ni con
    un token de lectura). Se guarda solo si nadie lo cambió desde que se abrió (su ETag, como WebDAV); si cambió,
    se avisa y se conserva lo escrito. Se guarda en UTF-8 con los finales de línea, el salto final y el BOM del
    original."""
    r, rel, entry = _file(root, sub, "edit")
    options = settings()["preview"]
    name = backends.name_of(rel)
    view_url = url_for("files.view", root=root, sub=rel)
    if preview.kind_of(name, options) not in preview.TEXT_KINDS:     # no se abre, o no es texto (una imagen…)
        return redirect(view_url)
    limit = options["max_mb"] * 1024 * 1024
    content = _read_text(r, rel, entry, limit)
    if not _editable(content):
        flash(_("This file cannot be edited here: it is too large, it is not text or it is not in UTF-8."), "error")
        return redirect(view_url)
    version = etag(entry)
    text, conflict, status = content.text, False, 200
    if request.method == "POST":
        text = request.form.get("text", "")
        if request.form.get("version") != version:
            conflict, status = True, 409   # otro lo cambió (la web, la unidad de red, VS Code) desde que se abrió
        else:
            # Los finales de línea, los del original salvo que se cambien en la barra de estado (LF / CRLF)
            crlf = {"crlf": True, "lf": False}.get(request.form.get("eol", ""), content.crlf)
            data = preview.encode_text(text, crlf=crlf, final_newline=content.final_newline, bom=content.bom)
            error = _save_text(r, rel, data, entry.size, limit)
            if error is None:
                _audit("edit", r, rel, str(len(data)))
                flash(_("Changes saved."), "info")
                return redirect(view_url)
            flash(error, "error")
            status = 400
    parent = backends.parent_rel(rel)
    lang = (preview.language_of(name) if options["highlight"] and entry.size <= preview.EDITOR_HIGHLIGHT_MAX_BYTES
            else "")
    return render_template(
        "edit.html", root=r, rel=rel, name=name, parent=parent, crumbs=storage.breadcrumbs(parent), text=text,
        version=version, conflict=conflict, view_url=view_url, crlf=content.crlf, lang=lang,
        lang_label=_lang_label(name),
        needs_extra=lang in preview.EXTRA_LANGUAGES, is_markdown=preview.kind_of(name, options) == "markdown",
        comment=preview.COMMENTS.get(preview.language_of(name), ("", ""))), status


def _save_text(root: dict, rel: str, data: bytes, old_size: int, limit: int) -> str | None:
    """Escribe el archivo editado (por un temporal, como las subidas). El motivo si no se pudo; si no, ``None``."""
    if len(data) > limit:
        return _("It is too large to save from here (more than %(num)s MB).", num=limit // (1024 * 1024))
    try:
        quota.check(root, settings(), len(data), freed=old_size)   # se sustituye: libera lo que ocupaba
    except quota.QuotaExceeded as exc:
        _audit("quota_exceeded", root, rel, f"edit:{len(data)}")
        return exc.message
    backend = root["backend"]
    tmp = backend.staging_file(backends.parent_rel(rel))
    try:
        tmp.write_bytes(data)
        backend.store(tmp, rel)
    except (OSError, backends.BackendError) as exc:
        current_app.logger.exception("Error saving %s:/%s", root["name"], rel)
        return _reason(exc) or _("write error")
    finally:
        tmp.unlink(missing_ok=True)
    quota.record(root, len(data) - old_size)
    return None
