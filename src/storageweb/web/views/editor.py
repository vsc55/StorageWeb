"""El editor de textos (``/edit/<address>/<path>``, ``files.edit``): permiso ``edit``, solo los textos enteros en UTF-8
que abre el visor; guarda con concurrencia optimista (la versión en un campo oculto: si cambió, 409 y el texto se
conserva), por ``backend.save`` y con la cuota comprobada (static/js/files/editor.js).

Es una ruta del blueprint ``files``: ``files.py`` importa este módulo al final; lo que comparte con el visor
(leer el texto, el nombre del lenguaje, la vuelta) viene de ``viewer.py``.
"""
from __future__ import annotations

from flask import current_app, flash, redirect, render_template, request, url_for

from ...core import backends, files, preview, quota, storage
from ...core.audit.details import detail_of
from ...i18n import _
from ..context import get_db, settings
from ..downloads import etag
from ..guards import login_required
from .files import _audit, _file, bp
from .viewer import _editable, _lang_label, _read_text, _reason


@bp.route("/edit/<address>/<path:path>", methods=["GET", "POST"])
@login_required
def edit(address, path):
    """Editar un archivo de texto en el navegador (permiso ``edit``; nunca en una carpeta de solo lectura ni con
    un token de lectura). Se guarda solo si nadie lo cambió desde que se abrió (su ETag, como WebDAV); si cambió,
    se avisa y se conserva lo escrito. Se guarda en UTF-8 con los finales de línea, el salto final y el BOM del
    original."""
    r, rel, entry = _file(address, path, "edit")
    options = settings()["preview"]
    name = backends.name_of(rel)
    view_url = url_for("files.view", address=address, path=rel)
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
            conflict = True                # otro lo cambió (la web, la unidad de red, VS Code) desde que se abrió
        else:
            # Los finales de línea, los del original salvo que se cambien en la barra de estado (LF / CRLF)
            crlf = {"crlf": True, "lf": False}.get(request.form.get("eol", ""), content.crlf)
            data = preview.encode_text(text, crlf=crlf, final_newline=content.final_newline, bom=content.bom)
            try:
                error = _save_text(r, rel, data, entry, limit)
            except _Changed:               # justo ahora, mientras se guardaba
                conflict, error = True, None
            if error is None and not conflict:
                _audit("edit", r, rel, detail_of(size=len(data)))
                flash(_("Changes saved."), "ok")
                return redirect(view_url)
            if error is not None:
                flash(error, "error")
                status = 400
        if conflict:
            status = 409
    parent = backends.parent_rel(rel)
    lang = (preview.language_of(name) if options["highlight"] and entry.size <= preview.MAX_EDITOR_HIGHLIGHT_BYTES
            else "")
    return render_template(
        "files/edit.html", root=r, rel=rel, name=name, parent=parent, crumbs=storage.breadcrumbs(parent), text=text,
        version=version, conflict=conflict, view_url=view_url, crlf=content.crlf, lang=lang,
        lang_label=_lang_label(name),
        needs_extra=lang in preview.EXTRA_LANGUAGES, is_markdown=preview.kind_of(name, options) == "markdown",
        comment=preview.COMMENTS.get(preview.language_of(name), ("", ""))), status


class _Changed(Exception):
    """El archivo ya no es el que se abrió."""


def _save_text(root: dict, rel: str, data: bytes, entry: backends.Entry, limit: int) -> str | None:
    """Escribe el archivo editado (por un temporal, como las subidas) si sigue siendo ``entry``; si no,
    :class:`_Changed`. El motivo si no se pudo; si no, ``None``."""
    if len(data) > limit:
        return _("It is too large to save from here (more than %(num)s MB).", num=limit // (1024 * 1024))
    backend = root["backend"]
    tmp = backend.staging_file(backends.parent_rel(rel))

    def unchanged(current: backends.Entry | None) -> None:
        if current is None or etag(current) != etag(entry):
            raise _Changed
        files.require_free(get_db(), root, rel)
    try:
        with quota.reserve(root, settings(), len(data), freed=entry.size):    # se sustituye: libera lo que ocupaba
            tmp.write_bytes(data)
            backend.save(tmp, rel, check=unchanged)
    except quota.QuotaExceeded as exc:
        _audit("quota_exceeded", root, rel, detail_of(size=len(data), action="edit"))
        return exc.message
    except files.LockedError as exc:            # alguien lo tiene abierto en la unidad de red: el texto no se pierde
        return exc.message
    except (OSError, backends.BackendError) as exc:
        current_app.logger.exception("Error saving %s:/%s", root["address"], rel)
        return _reason(exc) or _("write error")
    finally:
        tmp.unlink(missing_ok=True)
    return None
