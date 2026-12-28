"""Quién puede entrar en una vista: ``login_required``, ``admin_required``, sin sesión (``needs_login``: 401 en JSON
o vuelta al login con la página), ``next`` seguro, una persona por su uid y si se aceptan tokens.
"""
from __future__ import annotations

from functools import wraps
from urllib.parse import urlsplit

from flask import abort, g, jsonify, redirect, request, url_for

from ...core import people
from ...core.permissions import is_admin
from ...i18n import _
from ..context import get_db, settings
from .common import deny, wants_json


def needs_login():
    """Sin sesión (nunca la hubo, caducó, la cerró un admin, la cuenta se desactivó): a la página de inicio de sesión. Si
    lo pide el JavaScript de una página (JSON o con la cabecera CSRF), un 401 con el aviso y dónde entrar, que
    common.js (SW.fetch) enseña antes de llevar allí: si no, recibiría la página de inicio de sesión como respuesta."""
    if wants_json() or request.headers.get("X-CSRF-Token") or request.headers.get("X-Requested-With") == "fetch":
        g.deny_reason = "signed_out"
        return jsonify(error=_("Your session has ended. Sign in again."), login=url_for("auth.login")), 401
    return redirect(url_for("auth.login", next=_back_after_login()))


def _back_after_login() -> str | None:
    """A dónde volver tras entrar: la página pedida; si era un envío (guardar, borrar…), la página desde la que se
    hizo (``Referer``, solo del propio sitio), que es la que se puede volver a abrir."""
    if request.method in ("GET", "HEAD"):
        return request.full_path
    ref = urlsplit(request.referrer or "")
    if ref.netloc and ref.netloc != request.host:
        return None
    path = ref.path + (f"?{ref.query}" if ref.query else "")
    return path if path and safe_next(path) == path else None


def login_required(view):
    """Decorador: la vista pide haber entrado. Si no, :func:`needs_login`."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.get("user") is None:
            return needs_login()
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    """Decorador: la vista es solo para la administración. Sin entrar, como :func:`login_required`; los demás,
    ``403``."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.get("user") is None:
            return needs_login()
        if not is_admin(g.user):
            abort(403, description=_("This section is for administrators only."))
        return view(*args, **kwargs)
    return wrapper


def safe_next(url: str | None) -> str:
    """Evita open-redirects: solo se aceptan rutas relativas del propio sitio. Sin caracteres de control ni espacios
    en los extremos: el navegador quita los tabuladores y saltos de línea de una dirección, así que «/<TAB>/otro.sitio»
    llegaría como «//otro.sitio» (otro servidor)."""
    if (not url or not url.startswith("/") or url.startswith("//") or "\\" in url
            or url != url.strip() or any(ord(c) < 0x20 or ord(c) == 0x7F for c in url)):
        return url_for("files.index")
    return url


def require_write() -> None:
    """Lo que cambia algo: con un token, que no sea de solo lectura (``token_read_only``)."""
    token = g.get("api_token")
    if token is not None and token["scope"] == "read":
        deny(403, "token_read_only", _("This API token can only read."))


def require_api_tokens() -> None:
    """403 si los tokens de API están desactivados (``security.api_tokens_enabled``)."""
    if not settings()["security"]["api_tokens_enabled"]:
        abort(403, description=_("API tokens are turned off."))


def user_or_404(user_uid: str):
    """La cuenta por su identificador público (el de las direcciones); 404 si no existe."""
    user = people.get_by_uid(get_db(), user_uid)
    if user is None:
        abort(404)
    return user


def to_login():
    """A la página de inicio de sesión con el formulario de usuario y contraseña a la vista (``show_page=1``)."""
    return redirect(url_for("auth.login", show_page=1))
