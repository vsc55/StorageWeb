"""Matriz: TODAS las rutas de la administración web y de /api/v1/admin, con cada método, rechazan a quien no es
administrador (sesión de un usuario normal, de uno con un rol propio con todos los permisos de archivos y un grupo con
rol) y a los tokens read/write (también los de un administrador), y no cambian nada en la base de datos."""
from __future__ import annotations

import json
import re

from tests._audit.admin.conftest import ADMIN_BLUEPRINTS, bearer, diff, snapshot

# Un cuerpo «malicioso» para cada petición: intenta hacerse administrador y cambiar cosas
FORM = {"role": "admin", "enabled": "1", "action": "role", "value": "admin", "ids": [], "label": "X",
        "permissions": ["download"], "name": "x", "username": "evil", "password": "Contraseña-muy-larga-123",
        "repeat_password": "Contraseña-muy-larga-123", "kind": "ban", "network": "10.0.0.0/8", "days": "1"}
JS = {"role": "admin", "enabled": True, "label": "X", "permissions": ["download"], "username": "evil",
      "password": "Contraseña-muy-larga-123", "kind": "ban", "network": "10.0.0.0/8", "tasks": ["link_cleanup"],
      "security": {"admin_tokens_enabled": False}, "members": ["ana"], "default_role": "admin"}


def _fill(rule, w) -> str:
    values = {"user_uid": w.uid["ana"], "group_uid": w.group_uid, "name": "general", "key": "poder",
              "session_id": w.root_sid, "token_id": str(w.root_token_id), "rule_id": "1", "offer_id": "1", "uid": w.uid["ana"],
              "job_id": "x"}
    url = rule.rule
    for arg in rule.arguments:
        url = re.sub(r"<(?:[a-z]+(?:\([^)]*\))?:)?" + arg + ">", values.get(arg, "x"), url)
    return url


def _admin_rules(app):
    for rule in app.url_map.iter_rules():
        bp = rule.endpoint.rsplit(".", 1)[0] if "." in rule.endpoint else None
        if bp in ADMIN_BLUEPRINTS or rule.rule.startswith("/admin") or rule.rule.startswith("/api/v1/admin"):
            for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
                yield rule, method


def _send(client, method, url, *, csrf=None, headers=None, api=False):
    headers = dict(headers or {})
    if csrf:
        headers["X-CSRF-Token"] = csrf
    if api or method in ("PATCH", "PUT", "DELETE"):
        return client.open(url, method=method, headers=headers, data=json.dumps(JS), content_type="application/json")
    if method == "GET":
        return client.open(url, method=method, headers=headers, query_string={"role": "admin"})
    form = {**FORM, "_csrf": csrf} if csrf else dict(FORM)
    return client.open(url, method=method, headers=headers, data=form)


def test_every_admin_route_refuses_non_admins_and_changes_nothing(world):
    w = world
    rules = list(_admin_rules(w.app))
    assert len(rules) > 120, len(rules)    # que de verdad se recorre todo
    before = snapshot(w.app)
    problems = []
    callers = [("ana-sesion", w.ana, w.ana_csrf, {}), ("pepe-sesion", w.pepe, w.pepe_csrf, {})]
    for label, token in w.tokens.items():
        callers.append((f"token-{label}", w.app.test_client(), None, bearer(token)))
    for rule, method in rules:
        url = _fill(rule, w)
        api = url.startswith("/api/")
        for label, client, csrf, headers in callers:
            if label == "token-root_admin" and api:
                continue     # un token de administración de un admin SÍ entra en /api/v1/admin (positivo aparte)
            try:
                resp = _send(client, method, url, csrf=csrf, headers=headers, api=api)
                code = resp.status_code
            except Exception as exc:  # noqa: BLE001
                problems.append((label, method, url, f"EXC {type(exc).__name__}: {exc}"))
                continue
            if code not in (401, 403):
                problems.append((label, method, url, code, resp.get_data(as_text=True)[:150]))
    after = snapshot(w.app)
    assert not problems, "\n".join(map(str, problems))
    assert not diff(before, after), diff(before, after)


def test_anonymous_never_reaches_admin(world):
    w = world
    anon = w.app.test_client()
    before = snapshot(w.app)
    problems = []
    for rule, method in _admin_rules(w.app):
        url = _fill(rule, w)
        resp = _send(anon, method, url, api=url.startswith("/api/"))
        ok = resp.status_code in (400, 401, 403) or (resp.status_code == 302 and "/login" in resp.location)
        if not ok:
            problems.append((method, url, resp.status_code))
    assert not problems, problems
    assert not diff(before, snapshot(w.app))


def test_admin_routes_do_answer_admins(world):
    """Control positivo: el admin entra (no 401/403) en las GET de la administración y en la API con su token."""
    w = world
    refused = []
    for rule, method in _admin_rules(w.app):
        if method != "GET" or rule.arguments:
            continue
        url = _fill(rule, w)
        if url.startswith("/api/"):
            resp = w.app.test_client().get(url, headers=bearer(w.tokens["root_admin"]))
        else:
            resp = w.root.get(url, headers={"X-CSRF-Token": w.root_csrf})
        if resp.status_code in (401, 403):
            refused.append((url, resp.status_code))
    assert not refused, refused
