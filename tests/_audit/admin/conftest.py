"""Piezas comunes de la auditoría de autorización vertical (no forman parte de la suite normal)."""
from __future__ import annotations

import json

import pytest

from tests.helpers import add_user, api_token, signed_in

ADMIN_BLUEPRINTS = {"admin", "access", "roles", "groups", "settings", "locations", "api_v1_admin"}
VOLATILE = {"sessions": {"last_seen_at", "ip"}, "api_tokens": {"last_used_at", "last_ip", "last_user_agent"}}   # al usarse
# Quién y cuándo (001_initial.sql): cambian con cualquier escritura, también al usar una sesión o un token
STAMPS = {"updated_at", "updated_by", "updated_by_id"}
SKIP_TABLES = {"audit_log", "ip_offenses", "sqlite_sequence"}


def snapshot(app) -> dict:
    """Todas las tablas (menos auditoría/infracciones y columnas que cambian solas al usarse)."""
    from storageweb.web.context import get_db
    out = {}
    with app.app_context():
        conn = get_db()
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            if t in SKIP_TABLES:
                continue
            rows = conn.execute(f"SELECT * FROM {t}").fetchall()  # noqa: S608
            drop = VOLATILE.get(t, set()) | STAMPS
            out[t] = sorted(json.dumps({k: r[k] for k in r.keys() if k not in drop}, sort_keys=True, default=str)
                            for r in rows)
    return out


def diff(before: dict, after: dict) -> dict:
    changed = {}
    for t in set(before) | set(after):
        b, a = set(before.get(t, [])), set(after.get(t, []))
        if a != b:
            changed[t] = {"added": sorted(a - b)[:5], "removed": sorted(b - a)[:5]}
    return changed


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def world(make_app):
    """Servidor con: root (admin), root2 (admin), ana (user), pepe (rol propio con todos los permisos y grupo con
    rol), tokens de todos los alcances. Todo lo que hace falta para la matriz."""
    from storageweb.core import groups as group_core, roles
    from storageweb.db.repositories import groups as group_repo, users
    from storageweb.web.context import get_db

    app = make_app({"security": {"admin_tokens_enabled": True, "api_tokens_enabled": True}})
    add_user(app, "root2", role="admin")
    with app.app_context():
        conn = get_db()
        roles.create(conn, "Poder", permissions=["upload", "download", "mkdir", "rename", "delete", "edit", "share_links",
                                                  "view_trash"], key="poder")
        group_id = group_core.create_group(conn, label="Equipo")
        group_core.set_role(conn, group_repo.get_by_id(conn, group_id), "poder")
    root_client, root_csrf = signed_in(app, "root", role="admin")
    ana_client, ana_csrf = signed_in(app, "ana")
    pepe_client, pepe_csrf = signed_in(app, "pepe", role="poder")
    with app.app_context():
        conn = get_db()
        group_core.add_member(conn, group_repo.get_by_id(conn, group_id),
                              users.get_by_username(conn, "pepe"))
    w = type("World", (), {})()
    w.app = app
    w.root, w.root_csrf = root_client, root_csrf
    w.ana, w.ana_csrf = ana_client, ana_csrf
    w.pepe, w.pepe_csrf = pepe_client, pepe_csrf
    w.tokens = {
        "ana_read": api_token(app, "ana", scope="read", name="r"),
        "ana_write": api_token(app, "ana", scope="write", name="w"),
        "root_read": api_token(app, "root", scope="read", name="r"),
        "root_write": api_token(app, "root", scope="write", name="w"),
        "root_admin": api_token(app, "root", scope="admin", name="a", days=30),
    }
    with app.app_context():
        conn = get_db()
        w.uid = {u["username"]: u["uid"] for u in conn.execute("SELECT username, uid FROM users")}
        w.id = {u["username"]: u["id"] for u in conn.execute("SELECT username, id FROM users")}
        w.group_uid = group_repo.get_by_id(conn, group_id)["uid"]
        w.root_sid = conn.execute("SELECT id FROM sessions WHERE user_id=?", (w.id["root"],)).fetchone()[0]
        w.root_token_id = conn.execute("SELECT id FROM api_tokens WHERE user_id=? AND scope='admin'",
                                       (w.id["root"],)).fetchone()[0]
    return w
