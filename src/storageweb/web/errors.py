"""Páginas de error traducidas (las descripciones de Werkzeug están en inglés)."""
from __future__ import annotations

from urllib.parse import urlsplit

from flask import Flask, Response, g, jsonify, render_template, request
from werkzeug.exceptions import BadGateway, HTTPException, ServiceUnavailable

from .. import metrics
from ..core.backends import BackendError, UnreachableError
from ..core.files import LockedError
from ..core.safe_paths import PathError
from ..core.storage import RootNotFound
from ..db.connection import BusyDatabaseError
from ..i18n import _, _l
from ..core.audit.details import detail_of


class InsufficientStorage(HTTPException):
    """507 (RFC 4918): no cabe, en la cuota o en el disco. Werkzeug no la trae: :func:`register_error_handlers` la
    añade para que valga ``abort(507)``."""
    code = 507
    name = "Insufficient Storage"
    description = "Not enough space for this request."


class ServerBusy(ServiceUnavailable):
    """503 porque ahora mismo no hay sitio para más (con ``Retry-After``), y no por estar en mantenimiento."""
    title = _l("The server is busy")


class StorageDown(ServerBusy):
    """503 porque la ubicación de esa carpeta no responde: el resto de StorageWeb sigue igual."""
    title = _l("This folder is not available right now")


BUSY_RETRY_SECONDS = 5


def storage_failed(exc: Exception, description: str | None = None) -> HTTPException:
    """Con qué se contesta a un fallo del almacenamiento (para lanzarlo): 503 con ``Retry-After`` si no responde o está
    ocupado; 502 si es otra cosa. Nunca 404: a quien sincroniza le parecería que se ha borrado. ``description``: el
    texto, en vez del suyo."""
    text = description or getattr(exc, "message", None)
    if isinstance(exc, UnreachableError):
        g.deny_reason = "location_unreachable"
        return StorageDown(text, retry_after=exc.retry_after)
    if getattr(exc, "status", 502) == 503:
        return ServerBusy(text, retry_after=BUSY_RETRY_SECONDS)
    return BadGateway(text)


ERROR_NAMES = {
    400: _l("Bad request"),
    401: _l("Not signed in"),
    403: _l("Forbidden"),
    404: _l("Not found"),
    405: _l("Method not allowed"),
    413: _l("Request too large"),
    423: _l("In quarantine"),
    500: _l("Internal server error"),
}
# El título de la tarjeta (más claro que el nombre del código, que va abajo junto al número)
ERROR_TITLES = {
    400: _l("This request is not valid"),
    401: _l("You need to sign in"),
    403: _l("You cannot open this"),
    404: _l("We cannot find this page"),
    405: _l("This cannot be done here"),
    413: _l("This is too large"),
    423: _l("This file is in quarantine"),
    429: _l("Too many attempts"),
    500: _l("Something went wrong"),
    503: _l("Under maintenance"),
}
# El dibujo de cada código (templates/_ui.html, art); los demás, «server» (algo ha fallado)
ERROR_ART = {400: "bad", 401: "key", 403: "lock", 404: "lost", 405: "bad", 413: "big", 423: "lock", 429: "wait",
             503: "repair"}
ERROR_DESCRIPTIONS = {
    404: _l("The requested page or file does not exist."),
    405: _l("This operation is not allowed here."),
    413: _l("The request exceeds the maximum size allowed by the server."),
    500: _l("Something went wrong on the server. Try again later."),
}


def _tips(code: int, signed_in: bool, busy: bool) -> list[tuple[str, str]]:
    """«Qué puedes hacer» con cada error: (icono, texto)."""
    if code == 404:
        return [("search", _("Check that the address is written correctly.")),
                ("home", _("Look for it from the start: it may have been moved or renamed.") if signed_in
                 else _("Sign in with your account and look for it from the start."))]
    if code in (401, 403):
        tips = [] if signed_in else [("user", _("Sign in with an account that has access."))]
        return tips + [("users", _("If you need it, ask an administrator for access."))]
    if code in (400, 405):
        return [("chevron-left", _("Go back and try again from the page."))]
    if code == 413:
        return [("upload", _("Send smaller files, or fewer at once."))]
    if code == 423:
        return [("clock", _("Wait until it is closed there, or ask that person to close it."))] if busy else [
                ("shield", _("It changed outside StorageWeb: it cannot be opened until an administrator checks it.")),
                ("users", _("If you need it, ask an administrator to review it in Security → Integrity."))]
    if code in (429, 503):
        return [("clock", _("Wait a few minutes before trying again."))]
    return [("sync", _("Try again in a few minutes.")),
            ("comment", _("If it keeps happening, tell the administrator when it happened: the server log has the "
                          "details."))]


def error_page(code: int, name, description: str | None, *, busy: bool = False) -> str:
    """La página de un error con la tarjeta de estado (templates/_status_frame.html): sin sesión, con el marco del
    inicio de sesión; con sesión, dentro de la aplicación."""
    signed_in = g.get("user") is not None
    return render_template("error.html", code=code, name=name, description=description,
                           title=name if busy else ERROR_TITLES.get(code, name),
                           art_kind="wait" if busy else ERROR_ART.get(code, "server"),
                           tips=_tips(code, signed_in, busy), back=_back_url())


def _back_url() -> str | None:
    """Adónde lleva «Atrás»: la página de la que se venía, solo si es de este mismo servidor y no es esta (sin
    JavaScript: la CSP no deja ``history.back()`` en línea)."""
    referrer = request.referrer or ""
    if not referrer or referrer.split("#", 1)[0] == request.url:
        return None
    parts, here = urlsplit(referrer), urlsplit(request.host_url)
    if parts.scheme not in ("http", "https") or parts.netloc != here.netloc:
        return None
    return referrer


def _render_error(code: int, name, description: str | None):
    return error_page(code, name, description), code


def _audit_denied(exc: HTTPException) -> None:
    """Un 403 de alguien con sesión (sin permiso, carpeta de solo lectura, sin acceso a la administración) queda
    en la auditoría como ``access_denied``. Los de una IP bloqueada no: ya consta el bloqueo y serían miles."""
    if exc.code != 403 or g.get("user") is None:
        return
    from .guards import audit_event  # noqa: PLC0415 (guards importa de aquí)
    try:
        audit_event("access_denied", request.path, detail_of(http_method=request.method, error=str(exc.description or "")[:200]))
    except Exception:  # noqa: BLE001 (la página de error sale igual)
        pass


def _from_program() -> bool:
    """La petición la hace un programa con un token de API (``Authorization: Bearer``), valga o no."""
    return g.get("api_token") is not None or request.headers.get("Authorization", "")[:7].lower() == "bearer "


def register_error_handlers(app: Flask) -> None:
    """Cómo se contesta a un error: la página, en el idioma de quien la pide; a un programa con su token, JSON; por
    WebDAV, texto. También apunta en la auditoría los accesos denegados."""
    app.aborter.mapping[InsufficientStorage.code] = InsufficientStorage

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException):
        if request.blueprint == "dav":  # WebDAV: el código en texto, sin la página (los clientes no la muestran)
            body = f"{exc.code} {exc.name}"
            if exc.description and exc.description != type(exc).description:
                body += f"\n{exc.description}"  # p. ej. por qué no cabe en la cuota (lo muestra la extensión)
            wait = {"Retry-After": str(exc.retry_after)} if isinstance(exc, ServerBusy) else None
            return Response(body, exc.code, mimetype="text/plain", headers=wait)
        _audit_denied(exc)
        # Si la descripción es la genérica de Werkzeug (en inglés), se usa la traducida
        description = exc.description
        if description == type(exc).description:
            description = ERROR_DESCRIPTIONS.get(exc.code, description)
        if _from_program():  # un programa con su token (bueno o no): el error en JSON, no la página
            headers = {k: v for k, v in exc.get_headers() if k.lower() != "content-type"}  # Retry-After, Allow…
            return jsonify(error=str(description)), exc.code, headers
        if isinstance(exc, ServerBusy):
            page = error_page(exc.code, exc.title, description, busy=True)
            return page, exc.code, {"Retry-After": str(exc.retry_after)}
        return _render_error(exc.code, ERROR_NAMES.get(exc.code, exc.name), description)

    @app.errorhandler(BackendError)
    def handle_storage_error(exc: BackendError):
        return handle_http_error(storage_failed(exc))

    @app.errorhandler(BusyDatabaseError)
    def handle_busy_database(exc: BusyDatabaseError):
        app.logger.warning("The database was busy for too long: %s %s", request.method, request.endpoint)
        metrics.inc("storageweb_no_room_total", kind="database")
        return app.handle_http_exception(ServerBusy(
            _("Too much is being saved at once. Try again in a few seconds."), retry_after=BUSY_RETRY_SECONDS))

    @app.errorhandler(LockedError)
    def handle_locked(exc: LockedError):
        g.deny_reason = "in_use"
        if request.blueprint == "dav":
            from .views.dav import locked_response  # noqa: PLC0415 (las vistas importan de aquí)
            return locked_response(exc)
        if _from_program() or request.accept_mimetypes.best == "application/json":
            return jsonify(error=exc.message), exc.status
        return error_page(exc.status, _("In use"), exc.message, busy=True), exc.status

    @app.errorhandler(PathError)
    @app.errorhandler(RootNotFound)
    def handle_not_found(exc):
        if request.blueprint == "dav":  # como los demás errores de WebDAV: en texto
            return Response("404 Not Found", 404, mimetype="text/plain")
        if _from_program():
            return jsonify(error=_("The requested path does not exist.")), 404
        message = getattr(exc, "message", "") or _("The requested path does not exist.")
        return _render_error(404, ERROR_NAMES[404], message)
