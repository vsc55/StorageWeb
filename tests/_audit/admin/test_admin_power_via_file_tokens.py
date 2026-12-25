"""¿Lleva un token de lectura/escritura de un ADMINISTRADOR poderes de administración fuera de /api/v1/admin?

La documentación (docs/uso/api.md, core/tokens.py, ADR 0020) dice que un token de lectura o escritura nunca da la
administración, y que GET /api/v1/trash «lista lo que has borrado (lo de tu carpeta personal y lo que borraste en las
compartidas)». Los tokens de administración tienen controles propios (security.admin_tokens_enabled, redes permitidas,
30 días como mucho, prueba del segundo paso al crearlos) que un token read/write no tiene."""
from __future__ import annotations

import io
import json

import pytest

from tests._audit.admin.conftest import bearer, snapshot
from tests.helpers import add_user, api_token

V1 = "/api/v1"


@pytest.fixture
def setup(make_app, tmp_path):
    app = make_app({"permissions": {"user": {"upload": True, "download": True, "mkdir": True, "rename": True,
                                             "delete": True, "view_trash": True}},
                    # los tokens de administración, APAGADOS: los read/write del admin no deberían administrar
                    "security": {"admin_tokens_enabled": False, "admin_token_allowed_networks": ["10.9.9.0/24"]}})
    add_user(app, "ana")
    add_user(app, "root", role="admin")
    client = app.test_client()
    ana = api_token(app, "ana", scope="write")
    root_read = api_token(app, "root", scope="read", name="lectura")
    root_write = api_token(app, "root", scope="write", name="escritura")
    # ana borra un archivo privado de SU carpeta personal: va a la papelera
    client.post(f"{V1}/files/home/", headers=bearer(ana), data={"files": [(io.BytesIO(b"nomina secreta"),
                                                                          "nomina.txt")]},
                content_type="multipart/form-data")
    assert client.delete(f"{V1}/files/home/nomina.txt", headers=bearer(ana)).get_json()["trashed"] is True
    return app, client, ana, root_read, root_write


def test_control_admin_read_token_does_not_reach_admin_api(setup):
    app, client, _ana, root_read, _root_write = setup
    assert client.get("/api/v1/admin/users", headers=bearer(root_read)).status_code == 403
    # ...ni ve la carpeta personal de ana por la API de archivos (solo la suya)
    roots = client.get(f"{V1}/roots", headers=bearer(root_read)).get_json()
    assert all(r.get("name") != "home" or r.get("owner", "root") in ("root", None) for r in roots.get("roots", []))


def test_admin_read_token_cannot_read_others_trash(setup):
    _app, client, _ana, root_read, _root_write = setup
    items = client.get(f"{V1}/trash", headers=bearer(root_read)).get_json()["items"]
    leaked = [i for i in items if i["name"] == "nomina.txt"]
    if leaked:
        body = client.get(f"{V1}/trash/{leaked[0]['uid']}/content", headers=bearer(root_read)).data
        print("DESCARGADO con token read de admin:", body)
    assert leaked == []


def test_admin_write_token_cannot_purge_or_steal_others_trash(setup):
    app, client, ana, _root_read, root_write = setup
    uid = client.get(f"{V1}/trash", headers=bearer(ana)).get_json()["items"][0]["uid"]
    before = snapshot(app)["trash_items"]
    # «restaurar» el archivo de ana en la carpeta personal del admin
    resp = client.post(f"{V1}/trash/{uid}/restore", headers=bearer(root_write),
                       data=json.dumps({"destination": {"address": "home", "path": ""}}), content_type="application/json")
    print("restore-to (admin write token):", resp.status_code, resp.get_data(as_text=True)[:200])
    stolen = client.get(f"{V1}/content/home/nomina.txt", headers=bearer(root_write))
    print("contenido en el home del admin:", stolen.status_code, stolen.data[:40])
    assert resp.status_code in (403, 404)
    assert snapshot(app)["trash_items"] == before


def test_admin_write_token_cannot_empty_everyones_trash(setup):
    app, client, ana, _root_read, root_write = setup
    before = client.get(f"{V1}/trash", headers=bearer(ana)).get_json()["items"]
    assert before
    resp = client.post(f"{V1}/trash/empty", headers=bearer(root_write), json={})
    print("empty con token write de admin:", resp.status_code, resp.get_data(as_text=True)[:200])
    after = client.get(f"{V1}/trash", headers=bearer(ana)).get_json()["items"]
    print("papelera de ana antes/después:", len(before), len(after))
    assert len(after) == len(before)
