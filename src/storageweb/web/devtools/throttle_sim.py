"""Frenos simulados (``/_dev/throttle``): direcciones y cuentas frenadas por el límite de intentos
(``core/throttle.LoginThrottle``, el de ``web/context.login_limiter``) sin tener que fallar de verdad, para probar
*Seguridad → Bloqueos → Ahora* («Direcciones frenadas ahora», «Cuentas frenadas ahora», «Quitar el freno») y los avisos
de los clientes («Demasiados intentos fallidos»). Es una simulación del panel: no escribe en la auditoría, solo los
fallos del limitador (``login_failures``, lo mismo que deja un fallo de verdad).
"""
from __future__ import annotations

from flask import jsonify, request

from .common import bp

# Las entradas del limitador (``scope``): la web (contraseña, código, passkeys), la unidad de red y los enlaces
SCOPES = ("", "webdav", "links")
ACTIONS = ("throttle_ip", "throttle_account", "block_account", "remove", "clear")


def _state(limiter) -> dict:
    return {"addresses": limiter.throttled_addresses(), "accounts": limiter.throttled_accounts(),
            "limits": {"ip_max_failures": limiter.ip_max_failures, "block_seconds": limiter.block_seconds,
                       "account_max_failures": limiter.account_max_failures, "account_free_failures": limiter.account_free_failures,
                       "account_max_wait_seconds": limiter.account_max_wait_seconds}}


@bp.get("/_dev/throttle")
def throttle_state():
    """Lo frenado ahora: las direcciones, las cuentas y los límites con los que se frena."""
    from ..context import login_limiter  # noqa: PLC0415
    return jsonify(_state(login_limiter()))


@bp.post("/_dev/throttle")
def throttle_sim():
    """``{action, ip, username, scope}``: ``throttle_ip`` (la dirección, con ``ip_max_failures`` fallos en esa entrada; con o
    sin cuenta), ``throttle_account`` (la cuenta esperando lo más que espera sin bloquearse: ``account_max_wait_seconds``; con
    ``account_free_failures + 1`` fallos esperaría 1 s y no daría tiempo a verlo), ``block_account`` (la cuenta
    bloqueada: ``account_max_failures`` fallos), ``remove`` (lo de esa dirección o cuenta) y ``clear`` (todo)."""
    from ..context import login_limiter  # noqa: PLC0415
    body = request.get_json(silent=True) or {}
    action = str(body.get("action") or "")
    ip = str(body.get("ip") or "").strip()
    username = str(body.get("username") or "").strip()
    scope = str(body.get("scope") or "")
    if action not in ACTIONS:
        return jsonify(error=f"acción desconocida: {action or '(ninguna)'}"), 400
    if scope not in SCOPES:
        return jsonify(error=f"entrada desconocida: {scope} (vale «», «dav» o «link»)"), 400
    limiter = login_limiter()
    if action == "clear":
        limiter.clear()
        return jsonify(_state(limiter))
    if action == "remove":
        if not ip and not username:
            return jsonify(error="falta la dirección o la cuenta"), 400
        if ip:
            limiter.remove(ip=ip)
        if username:
            limiter.remove(username=username)
        return jsonify(_state(limiter))
    if action == "throttle_ip":
        if not ip:
            return jsonify(error="falta la dirección"), 400
        for _ in range(limiter.ip_max_failures):
            limiter.record_failure(ip, username or None, scope)
        return jsonify(_state(limiter))
    if not username:
        return jsonify(error="falta la cuenta"), 400
    # La cuenta: sus fallos desde una dirección de documentación (no la de este equipo: frenaría también la dirección)
    if action == "throttle_account":
        times = limiter.account_free_failures + 1
        while limiter.account_delay(times) < limiter.account_max_wait_seconds and times + 1 < limiter.account_max_failures:
            times += 1
    else:
        times = limiter.account_max_failures
    for n in range(times):
        limiter.record_failure(ip or f"198.51.100.{n % 250 + 1}", username, scope)
    return jsonify(_state(limiter))
