"""Seguridad → Inicio de sesión: lo de la página que no es el formulario de cada método (web/views/settings/
auth_forms.py): los datos de la banda, *Ahora*, *Formas de entrar*, la verificación en dos pasos y las pestañas de
usuarios locales y PAM (core/auth_page) y *Probar una cuenta*, común a los métodos que lo publican
(``AuthMethod.can_test``, ``accounts.try_password``)."""
from __future__ import annotations

from flask import jsonify, render_template, request, url_for

from .... import providers
from ....core import accounts, auth_page
from ....core.permissions import default_role
from ....i18n import _
from ...context import get_db, login_limiter, settings
from ...forms import remembered
from ...guards import admin_required, audit_event, client_ip
from . import bp


def context(cfg: dict, ctx: dict) -> dict:
    """Lo de la página que se suma al contexto de los métodos (``ctx``: el de auth_forms, con ``secret_days`` de
    Entra ID si lo tiene)."""
    conn = get_db()
    days = int(remembered("lperiod", "signin_period", tuple(str(p) for p in auth_page.PERIODS), str(auth_page.DAYS)))
    data = auth_page.overview(conn, cfg, days)
    factors = auth_page.two_step(conn, cfg)
    accounts = auth_page.accounts(conn)
    ways = auth_page.ways(cfg, data, accounts)
    return {"signin": data, "signin_accounts": accounts, "two_step": factors, "signin_ways": ways,
            "signin_way": {r["key"]: r for g in ways for r in g["rows"]},
            "signin_upcoming": providers.in_order(providers.upcoming(), cfg["security"].get("login_order") or []),
            # El orden de serie (sin security.login_order), para que volver a él a mano guarde «vacío»
            "signin_default_order": [r["key"] for g in auth_page.ways(_without_order(cfg), data, accounts)
                                     for r in g["rows"]],
            "signin_band": auth_page.band(cfg, data, factors, ctx.get("secret_days")),
            "signin_periods": auth_page.PERIODS, "method_of": auth_page.method_of,
            "failure_reason": auth_page.failure_reason, "default_role_key": default_role(cfg),
            "signin_testable": providers.testable(), "signin_group_roles": group_roles(cfg)}


def group_roles(cfg: dict) -> dict:
    """La tabla de grupos y roles (admin/group-picker.js, modo ``plain``: grupos por nombre) de cada método con
    ``role_mappings`` y directorio de grupos que no tenga la suya (Entra ID tiene la suya, con App Roles): ``{clave:
    configuración}`` con la búsqueda (groups.directory_search), lo que se sabe de los grupos ya puestos (cuántas
    cuentas) y los textos."""
    out = {}
    for m in providers.methods():
        section = cfg["auth"].get(m.key, {})
        if m.key == "entraid" or "role_mappings" not in section:
            continue
        directory = m.directory(section)
        found = (directory.search("", limit=10000) if directory is not None else None) or []
        wanted = {str(g).lower() for g in (*section.get("allowed_groups", []), *section.get("role_mappings", {}))}
        out[m.key] = {
            "plain": True, "directory": directory is not None,
            "search": url_for("groups.directory_search", method=m.key) if directory is not None else "",
            "known": {g["id"]: {"name": g["name"], "kind": "group", "count": g.get("count")}
                      for g in found if g["id"].lower() in wanted},
            "text": {"column": _("Group"), "type": _("Group"), "add": _("Add a group…"), "any": _("Any account"),
                     "groups": _("Groups"), "missing": _("Not found"), "unreadable": _("The groups cannot be read."),
                     "useAs": _("A group that is not there (yet)"), "noteAny": _("Any account gets in."),
                     "emptyAny": _("No groups: any account gets in, with the role of whoever is in no group with a role."),
                     "emptyOnly": _("Add the groups whose members can sign in."),
                     "unfinished": _("Tick «Can sign in» in at least one row: with none, any account would get in.")}}
    return out


def _without_order(cfg: dict) -> dict:
    """Los ajustes como si no se hubiera elegido el orden de las formas de entrar (el de serie)."""
    return {**cfg, "security": {**cfg["security"], "login_order": []}}


@bp.post("/auth/test")
@admin_required
def auth_test():
    """*Probar una cuenta* (su pestaña; admin/signin.js): ``{"method", "username", "password"}`` → ``{"ok", "html"}``
    con el resultado ya pintado (auth/_test_result.html). ``method`` vacío = como en la página de entrada (el mismo
    camino que ella), o uno de los que se pueden probar (``AuthMethod.can_test``). Sin entrar ni crear nada
    (``accounts.try_password``). Un usuario o una contraseña que no valen cuentan en el freno de entradas, como en la
    entrada: adivinar contraseñas desde aquí no sale gratis. Auditoría ``login_tested`` (``<método o login>:<resultado>``,
    nunca la contraseña)."""
    body = request.get_json(silent=True) or {}
    username = str(body.get("username") or "").strip()[:64]
    password = str(body.get("password") or "")
    method = str(body.get("method") or "").strip()[:40]
    if not username or not password:
        return jsonify(ok=False, message=_("Write a user name and its password.")), 400
    limiter, ip = login_limiter(), client_ip()
    if limiter.wait(ip, username):
        return jsonify(ok=False, message=_("Too many failed attempts: wait a moment and try again.")), 429
    found = accounts.try_password(get_db(), settings(), username, password, method)
    if found["reason"] in ("bad_password", "no_user"):
        limiter.failure(ip, username)
    audit_event("login_tested", username, f"{method or 'login'}:{'ok' if found['ok'] else found['reason']}")
    return jsonify(ok=found["ok"], html=render_template("admin/settings/auth/_test_result.html", t=found,
                                                        method=method))
