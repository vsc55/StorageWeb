"""Eliminar, mover y copiar varios en segundo plano (core/jobs.py, web/views/jobs.py). En los tests la tarea se hace
de una vez dentro de la petición (``SW_SYNC_JOBS``, el de serie con ``app.testing``)."""
from __future__ import annotations

import pytest

from storageweb.core import jobs, storage
from storageweb.core.security import TRASH_DIR
from storageweb.db.repositories import users
from storageweb.web.context import get_db, settings
from tests.helpers import last_audit, signed_in

SHARE = "equipo"


@pytest.fixture(autouse=True)
def clean_jobs():
    jobs.clear()
    yield
    jobs.clear()


@pytest.fixture
def app(make_app, tmp_path):
    (tmp_path / "compartida").mkdir()
    return make_app({"storage": {"shares": [{"name": SHARE, "label": "Equipo", "path": str(tmp_path / "compartida"),
                                             "users": ["*"]}]}})


def _start(client, token, **payload):
    return client.post("/jobs", json=payload, headers={"X-CSRF-Token": token})


def test_delete_many_in_the_background(app, logged, home):
    client, token = logged
    for name in ("a.txt", "b.txt"):
        (home / name).write_text(name)
    (home / "dir").mkdir()
    resp = _start(client, token, action="delete", root="home", items=["a.txt", "b.txt", "dir", "no-existe.txt"])
    assert resp.status_code == 202
    job = resp.get_json()
    assert job["state"] == "done" and job["total"] == 4 and job["done"] == 3 and job["trashed"] == 3
    assert job["failed"] == 1 and "no-existe.txt" in job["errors"][0] and job["percent"] == 100
    assert sorted(p.name for p in home.iterdir()) == [TRASH_DIR]
    assert last_audit(app, "delete")["detail"] == "trash"
    # Se puede volver a ver (otra página, otra pestaña) hasta que se da por visto
    assert client.get(f"/jobs/{job['id']}").get_json()["done"] == 3
    assert [j["id"] for j in client.get("/jobs").get_json()["jobs"]] == [job["id"]]
    assert client.post(f"/jobs/{job['id']}/dismiss", headers={"X-CSRF-Token": token}).status_code == 200
    assert client.get("/jobs").get_json()["jobs"] == []


def test_move_and_copy_many(app, logged, home, tmp_path):
    client, token = logged
    (home / "a.txt").write_text("a")
    (home / "b.txt").write_text("b")
    (home / "destino").mkdir()
    moved = _start(client, token, action="move", root="home", items=["a.txt"], dest_root="home", dest_path="destino")
    assert moved.get_json()["done"] == 1 and (home / "destino" / "a.txt").exists() and not (home / "a.txt").exists()
    copied = _start(client, token, action="copy", root="home", items=["b.txt", "destino/a.txt"], dest_root=SHARE,
                    dest_path="").get_json()
    assert copied["done"] == 2 and copied["destination"] == "Equipo"
    assert (tmp_path / "compartida" / "b.txt").read_text() == "b" and (home / "b.txt").exists()
    # Nunca sobrescribe: el que ya está se apunta como fallido
    again = _start(client, token, action="copy", root="home", items=["b.txt"], dest_root=SHARE, dest_path="").get_json()
    assert again["done"] == 0 and again["failed"] == 1
    assert last_audit(app, "upload")["detail"].startswith("copy:")


def test_the_same_permissions_as_one_by_one(make_app, tmp_path):
    app = make_app({"permissions": {"user": {"delete": False, "rename": False}}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "a.txt").write_text("a")
    (home / "d").mkdir()
    assert _start(client, token, action="delete", root="home", items=["a.txt"]).status_code == 403
    assert _start(client, token, action="move", root="home", items=["a.txt"], dest_root="home",
                  dest_path="d").status_code == 403
    assert (home / "a.txt").exists()


def test_what_is_refused(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    assert _start(client, token, action="borrar", root="home", items=["a.txt"]).status_code == 400
    assert _start(client, token, action="delete", root="home", items=[]).status_code == 400
    assert _start(client, token, action="delete", root="otra", items=["a.txt"]).status_code == 404
    assert _start(client, token, action="copy", root="home", items=["a.txt"], dest_root="home",
                  dest_path=TRASH_DIR).status_code == 404
    assert _start(client, token, action="delete", root="home",
                  items=[f"x{i}" for i in range(jobs.MAX_ITEMS + 1)]).status_code == 400
    assert client.post("/jobs", json={"action": "delete", "root": "home", "items": ["a.txt"]}).status_code in (400, 403)
    resp = _start(client, token, action="delete", root="home", items=[f"{TRASH_DIR}/x", "../../etc/passwd"]).get_json()
    assert resp["done"] == 0 and resp["failed"] == 2
    assert (home / "a.txt").exists()


def test_only_the_owner_sees_a_job(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    job = _start(client, token, action="delete", root="home", items=["a.txt"]).get_json()
    other, other_token = signed_in(app, "luis")
    assert other.get(f"/jobs/{job['id']}").status_code == 404
    assert other.post(f"/jobs/{job['id']}/cancel", headers={"X-CSRF-Token": other_token}).status_code == 404
    assert other.get("/jobs").get_json()["jobs"] == []


def _core_job(app, username, action, items, *, dst=None, dst_dir=""):
    """Una tarea reservada pero sin hacer (para cancelarla o cambiar algo antes)."""
    with app.test_request_context():
        user = users.get_by_username(get_db(), username)
        src = storage.find_root(user, settings(), "home")
        job = jobs.create(user, action, items, "Mi carpeta")
        return job, settings(), src


def test_cancel_stops_before_the_next_one(app, logged, home):
    (home / "a.txt").write_text("a")
    job, cfg, src = _core_job(app, "ana", "delete", ["a.txt"])
    jobs.cancel(job.id, job.user_id)
    jobs.run(job, _database(app), cfg, src, ["a.txt"])
    assert job.state == "cancelled" and job.done == 0 and (home / "a.txt").exists()


def test_a_disabled_account_stops_the_job(app, logged, home):
    (home / "a.txt").write_text("a")
    job, cfg, src = _core_job(app, "ana", "delete", ["a.txt"])
    with app.app_context():
        user = users.get_by_username(get_db(), "ana")
        users.update(get_db(), user["id"], enabled=0)
    jobs.run(job, _database(app), cfg, src, ["a.txt"])
    assert job.state == "stopped" and "deshabilitada" in job.reason and (home / "a.txt").exists()


def test_not_too_many_at_once(app, logged, home):
    client, token = logged
    for _n in range(jobs.MAX_RUNNING):
        _core_job(app, "ana", "delete", ["x"])                 # reservadas, «en marcha»
    (home / "a.txt").write_text("a")
    resp = _start(client, token, action="delete", root="home", items=["a.txt"])
    assert resp.status_code == 429 and "en marcha" in resp.get_json()["error"]


def test_the_page_loads_the_script(logged):
    client, _token = logged
    page = client.get("/f/home/").get_data(as_text=True)
    assert 'id="jobs-config"' in page and "js/jobs.js" in page


def _database(app) -> str:
    from storageweb.web.context import boot_config
    with app.app_context():
        return boot_config()["database"]


@pytest.mark.parametrize("locale,text", [("es", "ya no existe"), ("en", "no longer exists")])
def test_the_reasons_are_in_the_language_of_who_started_it(app, logged, locale, text):
    """La tarea va en otro hilo, que empieza con el idioma de serie: hereda el de quien la empezó."""
    import threading
    job, cfg, src = _core_job(app, "ana", "delete", ["no-existe.txt"])
    worker = threading.Thread(target=jobs.run, args=(job, _database(app), cfg, src, ["no-existe.txt"]),
                              kwargs={"locale": locale})
    worker.start()
    worker.join(10)
    assert job.state == "done" and text in job.errors[0]


def _wait_all(app, seconds=30.0):
    import time
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with jobs._LOCK:                                                   # noqa: SLF001
            if not any(j.state == "running" for j in jobs._JOBS.values()):   # noqa: SLF001
                return
        time.sleep(0.05)
    raise AssertionError("las tareas no acabaron a tiempo")


@pytest.fixture
def threaded(app, monkeypatch):
    """Tareas en su hilo, como de verdad, y cada elemento algo lento para que se entremezclen."""
    import time
    from storageweb.core import files as files_core, trash as trash_core
    app.config["SW_SYNC_JOBS"] = False
    real_delete, real_transfer = trash_core.delete_item, files_core.transfer_item

    def slow_delete(*args, **kwargs):
        time.sleep(0.01)
        return real_delete(*args, **kwargs)

    def slow_transfer(*args, **kwargs):
        time.sleep(0.01)
        return real_transfer(*args, **kwargs)
    monkeypatch.setattr(trash_core, "delete_item", slow_delete)
    monkeypatch.setattr(files_core, "transfer_item", slow_transfer)
    return app


def test_two_people_at_once_never_mix(threaded, tmp_path):
    """Ana y Luis borran y mueven a la vez, cada uno en lo suyo: cada elemento queda a nombre de quien lo hizo, en su
    carpeta, y cada uno solo ve su tarea."""
    import threading
    app = threaded
    people = {}
    for name in ("ana", "luis"):
        client, token = signed_in(app, name)
        home = tmp_path / "data" / "homes" / name
        (home / "destino").mkdir(parents=True, exist_ok=True)
        for i in range(25):
            (home / f"{name}-{i:02d}.txt").write_text(name)
        people[name] = (client, token, home)
    started = {}

    def work(name):
        client, token, _home = people[name]
        delete = _start(client, token, action="delete", root="home", items=[f"{name}-{i:02d}.txt" for i in range(15)])
        move = _start(client, token, action="move", root="home", items=[f"{name}-{i:02d}.txt" for i in range(15, 25)],
                      dest_root="home", dest_path="destino")
        started[name] = (delete.get_json()["id"], move.get_json()["id"])
    workers = [threading.Thread(target=work, args=(n,)) for n in people]
    for w in workers:
        w.start()
    for w in workers:
        w.join(30)
    _wait_all(app)
    with app.app_context():
        db = get_db()
        for name, (client, _token, home) in people.items():
            other = "luis" if name == "ana" else "ana"
            uid = users.get_by_username(db, name)["id"]
            # Lo suyo, en su sitio: 15 en su papelera y 10 en su «destino»; nada del otro
            assert sorted(p.name for p in (home / "destino").iterdir()) == [f"{name}-{i:02d}.txt" for i in range(15, 25)]
            assert not [p for p in home.rglob("*") if p.is_file() and other in p.name]
            rows = db.execute("SELECT * FROM trash WHERE owner_id = ?", (uid,)).fetchall()
            assert len(rows) == 15 and {r["deleted_by"] for r in rows} == {name}
            assert all(r["name"].startswith(name) for r in rows)
            for row in rows:
                assert (home / TRASH_DIR / row["folder"] / row["name"]).exists()
            audited = db.execute("SELECT username, target FROM audit_log WHERE action IN ('delete', 'rename') "
                                 "AND target LIKE ?", (f"home:/{name}-%",)).fetchall()
            assert len(audited) == 25 and {a["username"] for a in audited} == {name}
            # Cada uno ve solo sus dos tareas, acabadas
            listed = client.get("/jobs").get_json()["jobs"]
            assert {j["id"] for j in listed} == set(started[name])
            assert all(j["state"] == "done" and j["failed"] == 0 for j in listed)


def test_two_people_deleting_the_same_shared_files(threaded, tmp_path):
    """Los dos a la vez sobre los mismos archivos de una carpeta compartida: cada archivo acaba una sola vez en la
    papelera, a nombre de quien llegó antes; al otro le sale como que ya no estaba. No se pierde nada."""
    import threading
    app = threaded
    shared = tmp_path / "compartida"
    names = [f"f{i:02d}.txt" for i in range(20)]
    for n in names:
        (shared / n).write_text(n)
    clients = [signed_in(app, who) for who in ("ana", "luis")]
    workers = [threading.Thread(target=_start, args=(c, t), kwargs={"action": "delete", "root": SHARE, "items": names})
               for c, t in clients]
    for w in workers:
        w.start()
    for w in workers:
        w.join(30)
    _wait_all(app)
    with app.app_context():
        rows = get_db().execute("SELECT * FROM trash WHERE root = ? AND state = 'trash'", (SHARE,)).fetchall()
    assert sorted(r["name"] for r in rows) == names                     # cada uno, una vez
    for row in rows:
        assert (shared / TRASH_DIR / row["folder"] / row["name"]).read_text() == row["name"]
    assert not [p for p in shared.iterdir() if p.name != TRASH_DIR]
    listed = [j for c, _t in clients for j in c.get("/jobs").get_json()["jobs"]]
    assert sum(j["done"] for j in listed) == 20 and sum(j["failed"] for j in listed) == 20
    # Y ninguna carpeta de la papelera vacía (la de quien llegó tarde se quita)
    assert all(any(d.iterdir()) for shard in (shared / TRASH_DIR).iterdir() for d in shard.iterdir())


def test_losing_the_permission_stops_the_job(app, logged, home):
    (home / "a.txt").write_text("a")
    job, cfg, src = _core_job(app, "ana", "delete", ["a.txt"])
    with app.app_context():
        users.update(get_db(), users.get_by_username(get_db(), "ana")["id"], role="none")    # sin permisos
    jobs.run(job, _database(app), cfg, src, ["a.txt"])
    assert job.state == "stopped" and "Ya no puedes" in job.reason and (home / "a.txt").exists()
