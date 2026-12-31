"""Muchas escrituras a la vez en una carpeta con cuota, por cada vía: entre todas no la pasan, y lo que se apunta es lo
que hay. Guardar tarda a propósito, para que todas hayan mirado la cuota antes de que ninguna acabe."""
from __future__ import annotations

import io
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import quota, quota_ledger
from storageweb.core.backends.local import LocalBackend

from tests.helpers import S, add_user, api_token, basic_auth, signed_in

SIZE = 300 * 1024            # en 1 MB caben tres
AT_ONCE = 8


def _slowly(save):
    def slow(*args, **kwargs):
        time.sleep(0.3)
        return save(*args, **kwargs)
    return slow


@pytest.fixture
def team(make_app, tmp_path, monkeypatch):
    quota.clear_cache()
    folder = tmp_path / "team"
    folder.mkdir()
    app = make_app({"storage": {"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(folder), "users": ["*"],
         "quota_mb": 1}]}})
    add_user(app, "ana")
    for name in ("save", "save_new"):
        monkeypatch.setattr(LocalBackend, name, _slowly(getattr(LocalBackend, name)))
    yield app, folder
    quota.clear_cache()


def _all(action) -> list:
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(action, range(AT_ONCE)))


def any_held() -> bool:
    return any(folder.held for folder in quota_ledger._folders.values())


def _check(folder) -> None:
    sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
    assert sizes == [SIZE] * 3
    assert [hit.used for hit in quota_ledger.usages().values()] == [3 * SIZE] and not any_held()


@pytest.mark.parametrize("path", ["/dav/equipo/{}.bin", "/api/v1/content/equipo/{}.bin"])
def test_put(team, path):
    app, folder = team
    token = api_token(app, "ana")
    headers = basic_auth("ana", token) if path.startswith("/dav/") else {"Authorization": f"Bearer {token}"}
    found = _all(lambda n: app.test_client().put(path.format(n), data=b"x" * SIZE, headers=headers).status_code)
    assert sorted(found) == [201] * 3 + [507] * 5
    _check(folder)


def test_the_upload_form(team):
    app, folder = team
    people = [signed_in(app, "ana", create=False) for _ in range(AT_ONCE)]      # ocho pestañas

    def send(n):
        client, token = people[n]
        return client.post("/upload/equipo/", data={"files": [(io.BytesIO(b"x" * SIZE), f"{n}.bin")]},
                          headers={"X-CSRF-Token": token, "Accept": "application/json"},
                          content_type="multipart/form-data").status_code
    found = _all(send)
    assert sorted(found) == [200] * 3 + [400] * 5
    _check(folder)


def test_uploads_in_parts(team):
    """Las de otras personas que están subiendo cuentan al empezar; al acabar, entran las que caben."""
    app, folder = team
    auth = {"Authorization": f"Bearer {api_token(app, 'ana')}"}

    def start(headers, name):
        return app.test_client().post("/api/uploads", headers=headers, json={
            "address": "equipo", "path": "", "name": name, "size": SIZE})
    begun = [start(auth, f"{n}.bin") for n in range(4)]
    assert [r.status_code for r in begun] == [201] * 3 + [507]
    add_user(app, "luis")
    assert start({"Authorization": f"Bearer {api_token(app, 'luis')}"}, "otro.bin").status_code == 507
    for each in begun[:3]:
        url = f"/api/uploads/{each.get_json()['upload_id']}"
        assert app.test_client().put(f"{url}?offset=0", data=b"x" * SIZE, headers=auth).status_code == 200
        assert app.test_client().post(f"{url}/complete", headers=auth).status_code == 200
    _check(folder)


def test_copies(team):
    app, folder = team
    headers = basic_auth("ana", api_token(app, "ana"))
    assert app.test_client().put("/dav/equipo/a.bin", data=b"x" * SIZE, headers=headers).status_code == 201

    def copy(n):
        return app.test_client().open("/dav/equipo/a.bin", method="COPY", headers={
            **headers, "Destination": f"/dav/equipo/copia-{n}.bin"}).status_code
    found = _all(copy)
    assert sorted(found) == [201] * 2 + [507] * 6
    _check(folder)
