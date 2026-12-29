"""Restaurar encima de lo que hay (*Reemplazar*) y borrar a la papelera, cuando algo falla: lo que había se queda en su
sitio, y nada se pierde."""
from __future__ import annotations

import pytest

from storageweb.core import quota, storage, trash
from storageweb.core.backends import BackendError
from storageweb.core.backends.local import LocalBackend
from storageweb.core.backends.s3 import S3Backend
from storageweb.core.files import finish_pending
from storageweb.core.safe_paths import TRASH_DIR
from storageweb.db.repositories import trash as repo
from storageweb.web.context import get_db, settings
from tests.helpers import L, S, signed_in, update_settings

MB = 1024 * 1024


@pytest.fixture
def app(make_app):
    return make_app({"permissions": {"user": {"view_trash": True}}})


@pytest.fixture
def ana(app, tmp_path):
    quota.clear_cache()
    client, token = signed_in(app, "ana")
    yield client, token, tmp_path / "data" / "homes" / "ana"
    quota.clear_cache()


def _items(app, state="trash"):
    with app.app_context():
        return get_db().execute("SELECT * FROM trash_items WHERE state = ? ORDER BY id", (state,)).fetchall()


def _delete(client, token, rel, address="home"):
    return client.post(f"/delete/{address}/{rel}", data={"_csrf": token})


def _restore_over(client, token, item):
    return client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token, "on_conflict": "replace"},
                       follow_redirects=True)


def _hidden(home):
    """Lo que haya apartado o a medias, fuera de la papelera."""
    return [p.name for p in home.iterdir() if p.name.startswith(".sw-upload-")]


def _kept(home, item, name):
    return home / TRASH_DIR / item["stored_rel"] / name


@pytest.fixture(params=[True, False], ids=["trash", "no-trash"])
def replacing(request, app, ana):
    """En la papelera, ``a.txt`` («viejo»); en su sitio, otro («nuevo»). Con la papelera de la carpeta encendida o ya
    apagada. ``(cliente, csrf, carpeta, elemento)``."""
    client, token, home = ana
    (home / "a.txt").write_text("viejo")
    _delete(client, token, "a.txt")
    (home / "a.txt").write_text("nuevo")
    update_settings(app, trash={"home_enabled": request.param})
    [item] = _items(app)
    return client, token, home, item


def _nothing_changed(app, home, item):
    assert (home / "a.txt").read_text() == "nuevo"
    assert _kept(home, item, "a.txt").read_text() == "viejo"
    assert [i["uid"] for i in _items(app)] == [item["uid"]] and not _hidden(home)
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM pending_operations").fetchone()[0] == 0


def test_replacing_works(app, replacing):
    client, token, home, item = replacing
    _restore_over(client, token, item)
    assert (home / "a.txt").read_text() == "viejo" and not _hidden(home)
    with app.app_context():
        kept = trash.enabled_for(settings(), {"key": "home"})
    now = _items(app)
    assert [_kept(home, i, "a.txt").read_text() for i in now] == (["nuevo"] if kept else [])


def test_without_room_in_the_quota(app, replacing):
    client, token, home, item = replacing
    with app.app_context():
        get_db().execute("UPDATE trash_items SET size = ?", (5 * MB,))
        get_db().commit()
    update_settings(app, quotas={"home_quota_mb": 1})
    quota.clear_cache()
    assert "cuota" in _restore_over(client, token, item).get_data(as_text=True).lower()
    _nothing_changed(app, home, item)


def test_the_room_of_what_is_replaced_counts(app, ana):
    """Cambiar 700 KB por otros 700 KB cabe en 1 MB: antes de mandar lo que hay a la papelera ya se sabe."""
    client, token, home = ana
    (home / "a.bin").write_bytes(b"v" * 700_000)
    _delete(client, token, "a.bin")
    (home / "a.bin").write_bytes(b"n" * 700_000)
    update_settings(app, quotas={"home_quota_mb": 1})
    quota.clear_cache()
    _restore_over(client, token, _items(app)[0])
    assert (home / "a.bin").read_bytes()[:1] == b"v"
    with app.test_request_context():
        user = get_db().execute("SELECT * FROM users WHERE username = 'ana'").fetchone()
        root = next(r for r in storage.available_roots(user, settings()) if r["key"] == "home")
        counted = quota.usage(root)[0]
        quota.clear_cache()
        assert counted == quota.usage(root)[0] == 700_000


@pytest.mark.parametrize("error", [OSError(28, "No space left on device"), BackendError("no"), PermissionError(13, "no"),
                                   FileNotFoundError(2, "no")], ids=["space", "storage", "permission", "vanished"])
def test_the_restoring_itself_fails(app, replacing, monkeypatch, error):
    client, token, home, item = replacing
    move = LocalBackend.move

    def fails(self, rel, new_rel):
        if new_rel == "a.txt" and TRASH_DIR in rel and item["stored_rel"] in rel:
            raise error
        return move(self, rel, new_rel)
    monkeypatch.setattr(LocalBackend, "move", fails)
    _restore_over(client, token, item)
    _nothing_changed(app, home, item)


def test_what_is_there_cannot_be_moved(app, replacing, monkeypatch):
    client, token, home, item = replacing
    move = LocalBackend.move

    def fails(self, rel, new_rel):
        if rel == "a.txt":
            raise PermissionError(13, "en uso")
        return move(self, rel, new_rel)
    monkeypatch.setattr(LocalBackend, "move", fails)
    _restore_over(client, token, item)
    _nothing_changed(app, home, item)


def test_what_was_there_cannot_be_deleted(app, ana, monkeypatch):
    """Sin papelera y con lo nuevo ya puesto: se ha restaurado, y lo de antes queda al lado, a la vista."""
    client, token, home = ana
    (home / "a.txt").write_text("viejo")
    _delete(client, token, "a.txt")
    (home / "a.txt").write_text("nuevo")
    update_settings(app, trash={"home_enabled": False})
    delete = LocalBackend.delete

    def fails(self, rel):
        if rel.startswith(".sw-upload-"):
            raise PermissionError(13, "en uso")
        return delete(self, rel)
    monkeypatch.setattr(LocalBackend, "delete", fails)
    _restore_over(client, token, _items(app)[0])
    assert (home / "a.txt").read_text() == "viejo" and not _items(app) and not _hidden(home)
    assert sorted(p.read_text() for p in home.iterdir() if p.is_file()) == ["nuevo", "viejo"]


def test_a_folder_goes_back_whole(app, ana, monkeypatch):
    client, token, home = ana
    (home / "docs").mkdir()
    (home / "docs" / "a.txt").write_text("viejo")
    _delete(client, token, "docs")
    (home / "docs").mkdir()
    (home / "docs" / "b.txt").write_text("nuevo")
    [item] = _items(app)
    move = LocalBackend.move
    monkeypatch.setattr(LocalBackend, "move", lambda self, rel, new_rel: move(self, rel, new_rel)
                        if item["stored_rel"] not in rel else (_ for _ in ()).throw(OSError(5, "E/S")))
    _restore_over(client, token, item)
    assert [p.name for p in (home / "docs").iterdir()] == ["b.txt"]
    assert (_kept(home, item, "docs") / "a.txt").read_text() == "viejo"


def test_the_limit_of_the_trash_does_not_take_what_is_being_restored(app, ana):
    """Lo que se restaura es lo más antiguo de la papelera, y lo de ahora la llena: no se purga a mitad."""
    client, token, home = ana
    (home / "a.bin").write_bytes(b"v" * 600_000)
    _delete(client, token, "a.bin")
    (home / "a.bin").write_bytes(b"n" * 600_000)
    update_settings(app, trash={"max_mb": 1, "keep_days": 0})
    [item] = _items(app)
    _restore_over(client, token, item)
    assert (home / "a.bin").read_bytes()[:1] == b"v"
    [now] = _items(app)
    assert _kept(home, now, "a.bin").read_bytes()[:1] == b"n" and not _items(app, repo.PURGED)


def test_a_cut_while_it_is_set_aside(app, ana, monkeypatch):
    """Sin papelera, lo de antes se aparta mientras tanto: si el servidor se corta ahí, vuelve a su sitio. Y si lo nuevo
    ya estaba puesto, quedan los dos a la vista."""
    client, token, home = ana
    for new_was_there in (False, True):
        (home / ".sw-upload-0123456789abcdef.part").write_text("lo de antes")
        if new_was_there:
            (home / "a.txt").write_text("lo restaurado")
        with app.test_request_context():
            conn = get_db()
            user = conn.execute("SELECT id FROM users WHERE username = 'ana'").fetchone()
            conn.execute("INSERT INTO pending_operations (action, user_id, root_key, rel, aside_rel, created_at) VALUES "
                         "('delete', ?, 'home', 'a.txt', '.sw-upload-0123456789abcdef.part', '2026-01-01T00:00:00+00:00')",
                         (user["id"],))
            conn.commit()
            assert finish_pending(conn, settings()) == 1
        assert not _hidden(home)
        texts = sorted(p.read_text() for p in home.iterdir() if p.is_file())
        assert texts == (["lo de antes", "lo restaurado"] if new_was_there else ["lo de antes"])
        (home / "a.txt").unlink()


# --------------------------------------------------------------------------- S3 y Azure: una carpeta, archivo a archivo

@pytest.fixture
def cloud(make_app, s3):
    app = make_app({"permissions": {"user": {"view_trash": True}}, "storage": {
        "locations": [{"uid": L("nube"), "label": "nube", "type": "s3", "bucket": "bucket", "prefix": "",
                       "access_key": "AK", "secret_key": "S"}],
        "shares": [{"uid": S("s3"), "address": "s3", "label": "S3", "location_uid": L("nube"), "path": "datos",
                    "users": ["*"]}]}})
    client, token = signed_in(app, "ana")
    return app, client, token, s3


def _fail_at(monkeypatch, number: int, forever: bool):
    """Falla al mover el archivo ``number``; ``forever``: y todo lo que se mueva después."""
    done, move = [], S3Backend._move_object

    def fails(self, src, dst, overwrite=False):
        done.append(src)
        if len(done) == number or (forever and len(done) > number):
            raise ConnectionResetError("se ha cortado")
        return move(self, src, dst, overwrite)
    monkeypatch.setattr(S3Backend, "_move_object", fails)


def _files(s3):
    return sorted(key.rsplit("/", 1)[-1] for key in s3.objects if key.endswith(".txt"))


@pytest.mark.parametrize("forever", [False, True], ids=["once", "down"])
def test_a_cut_while_a_folder_goes_to_the_trash(cloud, monkeypatch, forever):
    app, client, token, s3 = cloud
    for name in "abcd":
        s3.put(f"datos/dir/{name}.txt", name.encode())
    _fail_at(monkeypatch, 3, forever)
    _delete(client, token, "dir", "s3")
    assert _files(s3) == ["a.txt", "b.txt", "c.txt", "d.txt"]
    if forever:                                        # no se ha podido devolver: lo movido se ve en la papelera
        assert [i["name"] for i in _items(app)] == ["dir"]
    else:
        assert all(f"datos/dir/{name}.txt" in s3.objects for name in "abcd") and not _items(app)


def test_a_cut_while_a_folder_is_restored_over_another(cloud, monkeypatch):
    app, client, token, s3 = cloud
    for name in "abc":
        s3.put(f"datos/dir/{name}.txt", b"viejo")
    _delete(client, token, "dir", "s3")
    s3.put("datos/dir/nuevo.txt", b"nuevo")
    [item] = _items(app)
    _fail_at(monkeypatch, 3, False)                    # el 1.º, apartar lo de ahora; el 2.º, un archivo restaurado
    _restore_over(client, token, item)
    assert "datos/dir/nuevo.txt" in s3.objects and "datos/dir/a.txt" not in s3.objects
    assert _files(s3) == ["a.txt", "b.txt", "c.txt", "nuevo.txt"] and [i["uid"] for i in _items(app)] == [item["uid"]]
