"""Auditoría de aislamiento entre usuarios (IDOR/BOLA): un escenario común.

- ``ana``, ``luis`` y ``eve`` (rol ``user`` con TODOS los permisos de archivo: lo que se prueba es el aislamiento por
  carpeta, no el rol), cada uno con su carpeta personal.
- ``equipo``: compartida de escritura para ana y luis.
- ``lectura``: compartida, ana escribe; luis solo lectura (``read_only_users``).
- ``privada``: solo ana.
- eve no entra en ninguna compartida.
"""
from __future__ import annotations

import pytest

from tests.helpers import PU, S, add_user, api_token, basic_auth, get_csrf, login

ALL = {p: True for p in ("upload", "download", "mkdir", "rename", "delete", "edit", "share_links", "view_trash")}


class World:
    def __init__(self, app, tmp_path):
        self.app = app
        self.tmp = tmp_path
        self.homes = tmp_path / "data" / "homes"
        self.equipo = tmp_path / "equipo"
        self.lectura = tmp_path / "lectura"
        self.privada = tmp_path / "privada"
        self._clients = {}

    def home(self, user: str):
        path = self.homes / user
        path.mkdir(parents=True, exist_ok=True)
        return path

    def client(self, user: str):
        """(cliente con sesión, token CSRF)."""
        if user not in self._clients:
            c = self.app.test_client()
            assert login(c, user).status_code == 302
            self._clients[user] = (c, get_csrf(c, "/f/home/"))
        return self._clients[user]

    def token(self, user: str, scope: str = "write") -> dict:
        return {"Authorization": f"Bearer {api_token(self.app, user, scope=scope, name=f'{user}-{scope}')}"}

    def dav(self, user: str, scope: str = "write") -> dict:
        return basic_auth(user, api_token(self.app, user, scope=scope, name=f"dav-{user}-{scope}"))

    def db(self):
        from storageweb.web.context import get_db
        return get_db()


@pytest.fixture
def world(make_app, tmp_path):
    for d in ("equipo", "lectura", "privada"):
        (tmp_path / d).mkdir()
    app = make_app({
        "permissions": {"user": ALL},
        "storage": {"create_shares": True, "shares": [
            {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(tmp_path / "equipo"), "users": [PU("ana"), PU("luis")]},
            {"uid": S("lectura"), "address": "lectura", "label": "Lectura", "path": str(tmp_path / "lectura"), "users": [PU("ana"), PU("luis")],
             "read_only_users": [PU("luis")]},
            {"uid": S("privada"), "address": "privada", "label": "Privada", "path": str(tmp_path / "privada"), "users": [PU("ana")]},
        ]},
    })
    for name in ("ana", "luis", "eve"):
        add_user(app, name)
    w = World(app, tmp_path)
    # Contenido conocido
    (w.home("ana") / "secreto.txt").write_text("ANA-SECRETO", encoding="utf-8")
    (w.home("ana") / "docs").mkdir()
    (w.home("ana") / "docs" / "nota.md").write_text("# nota de ana", encoding="utf-8")
    (w.home("luis") / "luis.txt").write_text("LUIS", encoding="utf-8")
    w.home("eve")
    (w.equipo / "comun.txt").write_text("COMUN", encoding="utf-8")
    (w.lectura / "solo.txt").write_text("SOLO-LECTURA", encoding="utf-8")
    (w.privada / "p.txt").write_text("PRIVADA", encoding="utf-8")
    return w
