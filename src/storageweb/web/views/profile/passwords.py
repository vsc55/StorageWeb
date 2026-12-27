"""El medidor de las contraseñas nuevas (``static/js/auth/password-meter.js``): las reglas mientras se escribe y lo fuerte
que es (:func:`password_check`), y generar una que las cumpla (:func:`password_generate`). Lo usan todos los
formularios de contraseña nueva: *Mi perfil* y los de administración para otra cuenta (``_forms.html``)."""
from __future__ import annotations

from flask import abort, g, jsonify, request

from ....core.permissions import is_admin
from ....i18n import _
from ....providers import local
from ...context import settings
from ...guards import login_required, user_or_404
from .common import bp


def _password_owner() -> str:
    """El nombre de usuario de quien tendrá la contraseña que se comprueba o se genera: el propio o, para un
    administrador, el de ``user_uid`` (el modal de *Cambiar contraseña* de otra cuenta) o ``username`` (el alta de una
    cuenta que aún no existe): la regla del nombre de usuario es la de esa persona."""
    uid = request.form.get("user_uid", "")
    name = request.form.get("username")
    if (uid and uid != g.user["uid"]) or name is not None:
        if not is_admin(g.user):
            abort(403)
        return user_or_404(uid)["username"] if uid else name.strip()[:200]
    return g.user["username"]


@bp.route("/profile/passwords/check", methods=["POST"])
@login_required
def password_check():
    """El medidor de las páginas de contraseña nueva (static/js/auth/password-meter.js): la fortaleza (0–4) y cada regla de
    las que se aplicarán al guardar, para lo escrito. La de las filtraciones no (iría a internet en cada tecla): se
    dice que se comprueba al guardar. No guarda nada ni la apunta en ningún sitio."""
    password = request.form.get("password", "")[:local.MAX_PASSWORD_LENGTH * 8]
    owner = _password_owner()
    rules = local.rules(settings())
    results = list(local.checks(password, username=owner, **{**rules, "breach_check": False}))
    if rules["breach_check"]:
        results.append({"key": "breach", "label": _("Does not appear in known data breaches"), "ok": None,
                        "message": _("It is checked when saving.")})
    return jsonify(**local.verdict(password, results), checks=results)


@bp.route("/profile/passwords/generate", methods=["POST"])
@login_required
def password_generate():
    """Una contraseña aleatoria que cumple las reglas del sistema (el botón «Generar» de las páginas de contraseña)."""
    owner = _password_owner()
    try:
        password = local.generate(username=owner, **local.rules(settings()))
    except local.PasswordRefused as exc:
        return jsonify(error=exc.message), 400
    return jsonify(password=password)
