"""Quién y cuándo en la administración: cuatro columnas ocultas de serie en las tablas (Usuarios, Grupos, Roles,
Bloqueos, Sesiones y tokens, Enlaces) y una línea en la ficha de lo que va en tarjetas (carpeta compartida,
ubicación)."""
from __future__ import annotations

import re

from tests.helpers import S, visible


def test_users_list_has_hidden_who_and_when_columns(app, admin):
    client, token = admin
    client.post("/admin/users/new", data={"_csrf": token, "username": "nuria", "password": "contraseña-segura-1",
                                          "password2": "contraseña-segura-1", "role": "user"})
    html = client.get("/admin/users/list?view=list").get_data(as_text=True)
    heads = re.findall(r"<th data-hidden[^>]*>([^<]+)</th>", html)
    assert heads[:4] == ["Creado", "Creado por", "Modificado", "Modificado por"]
    body = html[html.index("<tbody"):]
    row = body[body.index("nuria"):]
    row = row[:row.index("</tr>")]
    assert "root" in visible(row)                      # la creó el administrador (su nombre visible)


def test_shared_folder_says_who_created_it(app, admin, tmp_path):
    client, token = admin
    folder = tmp_path / "equipo"
    folder.mkdir()
    form = {"_csrf": token, "address": "equipo", "label": "Equipo", "path": str(folder), "location_uid": "",
            "add_kind": "all", "add_ref": "*", "add_access_level": "write"}
    created = client.post("/admin/access/shares/new", data=form)          # a su ficha, por su uid (uno nuevo)
    page = re.sub(r"<[^>]+>", "", client.get(created.location).get_data(as_text=True))
    assert re.search(r"Creado [^·]+· root", page) and re.search(r"Modificado [^·]+· root", page)
