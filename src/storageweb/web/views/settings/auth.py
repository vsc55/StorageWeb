"""Seguridad → Inicio de sesión: lo de la página que no es el formulario de cada método (web/views/settings/
auth_forms.py): los datos de la banda, *Ahora*, *Métodos de inicio de sesión*, la verificación en dos pasos y las pestañas de
usuarios locales y PAM (core/accounts/page.py), *Probar una cuenta*, común a los métodos que lo publican
(``AuthMethod.can_test``, ``accounts.test_password``), y *Probar SSO*: una entrada de prueba con un proveedor
(SSO) que no abre sesión (``accounts.test_sso``; la vuelta, en web/views/auth.py)."""
from __future__ import annotations

import secrets
import threading
import time

from flask import abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from .... import providers
from ....core import accounts, periods
from ....core.accounts import page as auth_page
from ....core.accounts import login_state
from ....core.audit.details import detail_of
from ....core.permissions import default_role
from ....i18n import _
from ...context import get_db, login_limiter, settings
from ...forms import remembered
from ...guards import admin_required, audit_event, client_ip
from . import bp
from .common import action_done


def context(cfg: dict, ctx: dict) -> dict:
    """Lo de la página que se suma al contexto de los métodos (``ctx``: el de auth_forms, con ``entraid_items``: lo de
    la pestaña de cada Entra ID, también los días de su secreto)."""
    conn = get_db()
    # El periodo de Ahora (24 h, 7 días, 30 días o todo: core/periods), recordado como el de Bloqueos
    data = auth_page.overview(conn, cfg, remembered("period", "login_period", list(periods.PERIODS), periods.DEFAULT_PERIOD))
    factors = auth_page.mfa_overview(conn, cfg)
    accounts = auth_page.accounts(conn)
    ways = auth_page.ways(cfg, data, accounts)
    return {"logins": data, "auth_accounts": accounts, "mfa": factors, "auth_ways": ways,
            "auth_way": {r["key"]: r for g in ways for r in g["rows"]},
            "auth_upcoming": providers.in_order(providers.upcoming(), cfg["security"].get("login_order") or []),
            # El orden de serie (sin security.login_order), para que volver a él a mano guarde «vacío»
            "auth_default_order": [r["key"] for g in auth_page.ways(_without_order(cfg), data, accounts)
                                     for r in g["rows"]],
            "auth_band": auth_page.band(settings(), data, factors, _urgent_secret(settings(), ctx.get("entraid_items") or {})),
            "period_labels": periods.PERIOD_LABELS, "method_of": auth_page.method_of,
            "failure_reason": auth_page.failure_reason, "failure_reasons": auth_page.FAILURE_REASONS,
            "failure_vias": auth_page.FAILURE_VIAS, "default_role_key": default_role(cfg),
            "auth_testable": providers.testable(), "auth_group_roles": group_roles(cfg),
            "sso_testable": [m for m in providers.methods() if m.sso and not m.unavailable()],
            "sso_tests": sso_tests_of(g.user["uid"], request.args.get("test_id", ""))}


def _urgent_secret(cfg: dict, cards: dict) -> int | None:
    """Los días del secreto de Entra ID más urgente: de los encendidos, los que ya avisan (``secret_warn_days``)."""
    found = []
    for key, card in cards.items():
        method = providers.get(key)
        section = method.section(cfg) if method is not None else {}
        days = card.get("secret_days")
        if section.get("enabled") and days is not None and days <= int(section.get("secret_warn_days") or 30):
            found.append(days)
    return min(found) if found else None


def group_roles(cfg: dict) -> dict:
    """La tabla de grupos y roles (admin/group-picker.js, modo ``plain``: grupos por nombre) de cada método con
    ``role_mappings`` y directorio de grupos que no tenga la suya (Entra ID tiene la suya, con App Roles): ``{clave:
    configuración}`` con la búsqueda (groups.directory_search), lo que se sabe de los grupos ya puestos (cuántas
    cuentas) y los textos."""
    out = {}
    for m in providers.methods():
        section = m.section(cfg)
        # Entra ID tiene la suya (con App Roles), también con SAML
        if m.template == "oidc_entraid" or (m.family == "saml" and section.get("preset") == "entraid") \
                or "role_mappings" not in section:
            continue
        directory = m.directory(section)
        wanted = {str(g).lower() for g in (*section.get("allowed_groups", []), *section.get("role_mappings", {}))}
        # Lo que se sabe sin preguntar (un directorio LDAP: su nombre es su identificador) o, si no, buscándolos
        found = None if directory is None else directory.known(wanted)
        if found is None:
            found = (directory.search("", limit=10000) if directory is not None else None) or []
        out[m.key] = {
            "plain": True, "directory": directory is not None,
            "search_url": url_for("groups.directory_search", method=m.key) if directory is not None else "",
            "known_groups": {g["external_id"]: {"label": g["label"], "kind": "group", "count": g.get("count")}
                      for g in found if g["external_id"].lower() in wanted},
            "text": {"column": _("Group"), "type": _("Group"), "add": _("Add a group…"), "any": _("Any account"),
                     "groups": _("Groups"), "missing": _("Not found"), "unreadable": _("The groups cannot be read."),
                     "use_as": _("A group that is not there (yet)"), "note_any": _("Any account gets in."),
                     "empty_any": _("No groups: any account gets in, with the role of whoever is in no group with a role."),
                     "empty_only": _("Add the groups whose members can sign in."),
                     "unfinished": _("Tick «Can sign in» in at least one row: with none, any account would get in.")}}
    return out


def _without_order(cfg: dict) -> dict:
    """Los ajustes como si no se hubiera elegido el orden de los métodos de inicio de sesión (el de serie)."""
    return {**cfg, "security": {**cfg["security"], "login_order": []}}


@bp.post("/auth/test")
@admin_required
def auth_test():
    """*Probar una cuenta* (su pestaña; admin/auth.js): ``{"method", "username", "password"}`` → ``{"ok", "html"}``
    con el resultado ya pintado (auth/_test_result.html). ``method`` vacío = como en la página de inicio de sesión (el mismo
    camino que ella), o uno de los que se pueden probar (``AuthMethod.can_test``). Sin entrar ni crear nada
    (``accounts.test_password``). Un usuario o una contraseña que no valen cuentan en el freno de entradas, como en la
    entrada: adivinar contraseñas desde aquí no sale gratis. Auditoría ``login_tested`` (``<método o login>:<resultado>``,
    nunca la contraseña)."""
    body = request.get_json(silent=True) or {}
    username = str(body.get("username") or "").strip()[:64]
    password = str(body.get("password") or "")
    method = str(body.get("method") or "").strip()[:64]     # oidc-<uid>: 41
    if not username or not password:
        return jsonify(ok=False, message=_("Write a user name and its password."))
    limiter, ip = login_limiter(), client_ip()
    if limiter.wait(ip, username):
        return jsonify(ok=False, message=_("Too many failed attempts: wait a moment and try again."))
    found = accounts.test_password(get_db(), settings(), username, password, method)
    if found["reason"] in ("bad_password", "no_user"):
        limiter.record_failure(ip, username)
    audit_event("login_tested", username, detail_of(method=method, result="ok" if found["ok"] else "failed", reason=None if found["ok"] else found["reason"]))
    return jsonify(ok=found["ok"], html=render_template("admin/settings/auth/_test_result.html", test=found,
                                                        method=method))


# Los resultados de *Probar SSO*, en memoria (la vuelta de SAML no trae la cookie de la sesión): de quién son,
# cuándo y lo que pasaría. Los de cada administrador, los últimos SSO_TESTS_KEPT durante SSO_TESTS_SECONDS
SSO_TESTS: dict[str, dict] = {}
SSO_TESTS_KEPT = 5
SSO_TESTS_SECONDS = 3600
_SSO_TESTS_LOCK = threading.Lock()


def remember_sso_test(user_uid: str, found: dict) -> str:
    """Guarda el resultado de una prueba de ``user_uid`` (el uid del administrador) y devuelve su id."""
    test_id = secrets.token_urlsafe(12)
    now = time.time()
    with _SSO_TESTS_LOCK:
        for key in [k for k, v in SSO_TESTS.items() if now - v["at"] > SSO_TESTS_SECONDS]:
            SSO_TESTS.pop(key, None)
        mine = sorted((k for k, v in SSO_TESTS.items() if v["user_uid"] == user_uid), key=lambda k: SSO_TESTS[k]["at"])
        for key in mine[:max(0, len(mine) - SSO_TESTS_KEPT + 1)]:
            SSO_TESTS.pop(key, None)
        SSO_TESTS[test_id] = {"user_uid": user_uid, "at": now, "result": found}
    return test_id


def sso_tests_of(user_uid: str, latest: str = "") -> dict:
    """Las pruebas de ``user_uid``: ``{"now": la de ``latest`` (la que acaba de volver), "before": las demás}``, de la más
    nueva a la más vieja. Nunca las de otro administrador."""
    now = time.time()
    with _SSO_TESTS_LOCK:
        mine = sorted(((k, v) for k, v in SSO_TESTS.items() if v["user_uid"] == user_uid and now - v["at"] <= SSO_TESTS_SECONDS),
                      key=lambda kv: kv[1]["at"], reverse=True)
    current = next((v["result"] for k, v in mine if k == latest), None)
    return {"now": current, "before": [v["result"] for k, v in mine if k != latest]}


@bp.post("/auth/test-sso")
@admin_required
def auth_test_sso():
    """*Probar SSO*: lleva al proveedor elegido (``method``; también apagado) para una entrada de prueba. Con
    ``fresh``, le pide que pregunte la cuenta otra vez (OIDC ``prompt=login``, SAML ``ForceAuthn``; Entra ID siempre
    deja elegirla) en vez de usar la sesión que el administrador tenga abierta allí. La vuelta (auth.sso_callback) no
    abre sesión: enseña lo que pasaría aquí (``remember_sso_test``)."""
    from ..auth import start_sso  # noqa: PLC0415 (auth importa esta página)
    m = providers.get(str(request.form.get("method") or "")[:64])
    back = url_for("settings.page", page_key="auth") + "#p-test-sso"
    if m is None or not m.sso or m.unavailable():
        flash(_("That method cannot be tested with its provider."), "error")
        return redirect(back)
    section = dict(m.section(settings()))
    if request.form.get("ask_again"):
        section.update(prompt="login", force_authn=True)
    try:
        return start_sso(m, section, {"test": g.user["uid"]})
    except Exception:  # noqa: BLE001 — p. ej. el descubrimiento del proveedor no responde
        current_app.logger.exception("Could not start the SSO test")
        flash(_("Could not contact the identity provider."), "error")
        return redirect(back)


@bp.get("/auth/test-sso/<test_id>/done")
@admin_required
def auth_test_sso_done(test_id: str):
    """El final de *Probar SSO* en su ventana (la abre admin/auth.js para no perder la página si el
    proveedor falla): dice si la prueba salió bien (``test``), avisa a la página que la abrió (``postMessage``: pone el
    detalle en su pestaña) y se cierra sola (js/admin/sso-test-done.js); sin ella (bloqueada, sin JavaScript), va a la
    pestaña con el resultado."""
    full = url_for("settings.page", page_key="auth", test_id=test_id) + "#p-test-sso"
    return render_template("admin/settings/auth/sso_test_done.html", test_id=test_id, full=full,
                           test=sso_tests_of(g.user["uid"], test_id)["now"])


@bp.get("/auth/test-sso/<test_id>")
@admin_required
def auth_test_sso_result(test_id: str):
    """El resultado de una prueba (``{"html"}``), para ponerlo en la pestaña sin recargar. Solo las de quien probó."""
    found = sso_tests_of(g.user["uid"], test_id)["now"]
    if found is None:
        abort(404)
    return jsonify(html=render_template("admin/settings/auth/_test_sso_result.html", test=found))


@bp.post("/auth/<method>/diagnostics/clear")
@admin_required
def login_diagnostics_clear(method: str):
    """*Borrar lo guardado* de la pestaña Diagnóstico de un proveedor de una lista: lo que mandó en su último inicio de sesión
    (``login_state.forget_login_attributes``). Sin recargar la página (``data-quiet``)."""
    found = providers.get(method)
    if found is None or not found.family:
        abort(404)
    login_state.forget_login_attributes(get_db(), method)
    audit_event("login_diagnostics_cleared", None, detail_of(method=method))
    return action_done("auth", f"p-{method}", _("What it sent in its last sign-in was deleted."))
