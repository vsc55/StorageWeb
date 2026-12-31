"""Eliminar, mover y copiar varios en segundo plano (core/jobs.py, web/views/jobs.py). En los tests la tarea se hace
de una vez dentro de la petición (``SW_SYNC_JOBS``, el de serie con ``app.testing``)."""
from __future__ import annotations

import re

import pytest

from storageweb.clock import now_iso
from storageweb.core import jobs, storage
from storageweb.core.audit import details
from storageweb.core.safe_paths import TRASH_DIR
from storageweb.db.repositories import users
from storageweb.web.context import get_db, settings
from tests.helpers import S, last_audit, signed_in, update_settings
from tests.sso_helpers import entraid_auth

SHARE = "equipo"


@pytest.fixture(autouse=True)
def clean_jobs():
    jobs.clear_cache()
    yield
    jobs.clear_cache()


@pytest.fixture
def app(make_app, tmp_path):
    (tmp_path / "compartida").mkdir()
    return make_app({"storage": {"shares": [{"uid": S(SHARE), "address": SHARE, "label": "Equipo", "path": str(tmp_path / "compartida"),
                                             "users": ["*"]}]}})


def _start(client, token, **payload):
    return client.post("/jobs", json=payload, headers={"X-CSRF-Token": token})


def test_delete_many_in_the_background(app, logged, home):
    client, token = logged
    for name in ("a.txt", "b.txt"):
        (home / name).write_text(name)
    (home / "dir").mkdir()
    resp = _start(client, token, action="delete", address="home", items=["a.txt", "b.txt", "dir", "no-existe.txt"])
    assert resp.status_code == 202
    job = resp.get_json()
    assert job["state"] == "done" and job["total"] == 4 and job["done"] == 3 and job["trashed"] == 3
    assert job["failed"] == 1 and job["errors"][0]["name"] == "no-existe.txt" and job["percent"] == 100
    assert sorted(p.name for p in home.iterdir()) == [TRASH_DIR]
    assert last_audit(app, "delete")["detail"] == "mode=trash"
    # Se puede volver a ver (otra página, otra pestaña) hasta que se da por visto
    assert client.get(f"/jobs/{job['id']}").get_json()["done"] == 3
    assert [j["id"] for j in client.get("/jobs").get_json()["jobs"]] == [job["id"]]
    assert client.post(f"/jobs/{job['id']}/dismiss", headers={"X-CSRF-Token": token}).status_code == 200
    assert client.get("/jobs").get_json()["jobs"] == []


def test_a_job_is_not_forgotten_while_it_ends(logged, home, monkeypatch):
    """Ya está terminado, pero aún no se sabe cuándo acabó."""
    client, token = logged
    (home / "a.txt").write_text("a")

    def now_while_someone_looks() -> str:
        jobs.registry._mine()
        return now_iso()

    monkeypatch.setattr(jobs.items, "now_iso", now_while_someone_looks)
    monkeypatch.setattr(jobs.registry, "KEEP_SECONDS", 1)
    job = _start(client, token, action="delete", address="home", items=["a.txt"]).get_json()
    assert client.get(f"/jobs/{job['id']}").get_json()["state"] == "done"


def test_move_and_copy_many(app, logged, home, tmp_path):
    client, token = logged
    (home / "a.txt").write_text("a")
    (home / "b.txt").write_text("b")
    (home / "destino").mkdir()
    moved = _start(client, token, action="move", address="home", items=["a.txt"], dest_address="home", dest_path="destino")
    assert moved.get_json()["done"] == 1 and (home / "destino" / "a.txt").exists() and not (home / "a.txt").exists()
    copied = _start(client, token, action="copy", address="home", items=["b.txt", "destino/a.txt"], dest_address=SHARE,
                    dest_path="").get_json()
    assert copied["done"] == 2 and copied["destination_label"] == "Equipo"
    assert (tmp_path / "compartida" / "b.txt").read_text() == "b" and (home / "b.txt").exists()
    # Nunca sobrescribe: el que ya está se apunta como fallido
    again = _start(client, token, action="copy", address="home", items=["b.txt"], dest_address=SHARE, dest_path="").get_json()
    assert again["done"] == 0 and again["failed"] == 1
    copied = last_audit(app, "copy")                  # la copia nueva, y de dónde viene
    assert copied["target"].startswith(f"{SHARE}:/") and details.value_of(copied["detail"], "from").startswith("home:/")
    assert last_audit(app, "move")["detail"] == 'to="home:/destino/a.txt"'


def test_the_same_permissions_as_one_by_one(make_app, tmp_path):
    app = make_app({"permissions": {"user": {"delete": False, "rename": False}}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "a.txt").write_text("a")
    (home / "d").mkdir()
    assert _start(client, token, action="delete", address="home", items=["a.txt"]).status_code == 403
    assert _start(client, token, action="move", address="home", items=["a.txt"], dest_address="home",
                  dest_path="d").status_code == 403
    assert (home / "a.txt").exists()


def test_what_is_refused(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    assert _start(client, token, action="borrar", address="home", items=["a.txt"]).status_code == 400
    assert _start(client, token, action="delete", address="home", items=[]).status_code == 400
    assert _start(client, token, action="delete", address="otra", items=["a.txt"]).status_code == 404
    assert _start(client, token, action="copy", address="home", items=["a.txt"], dest_address="home",
                  dest_path=TRASH_DIR).status_code == 404
    assert _start(client, token, action="delete", address="home",
                  items=[f"x{i}" for i in range(jobs.MAX_ITEMS + 1)]).status_code == 400
    assert client.post("/jobs", json={"action": "delete", "address": "home", "items": ["a.txt"]}).status_code in (400, 403)
    resp = _start(client, token, action="delete", address="home", items=[f"{TRASH_DIR}/x", "../../etc/passwd"]).get_json()
    assert resp["done"] == 0 and resp["failed"] == 2
    assert (home / "a.txt").exists()


def test_only_the_owner_sees_a_job(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    job = _start(client, token, action="delete", address="home", items=["a.txt"]).get_json()
    other, other_token = signed_in(app, "luis")
    assert other.get(f"/jobs/{job['id']}").status_code == 404
    assert other.post(f"/jobs/{job['id']}/cancel", headers={"X-CSRF-Token": other_token}).status_code == 404
    assert other.get("/jobs").get_json()["jobs"] == []


def _core_job(app, username, action, items, *, dst=None, dst_dir=""):
    """Una tarea reservada pero sin hacer (para cancelarla o cambiar algo antes)."""
    with app.test_request_context():
        user = users.get_by_username(get_db(), username)
        src = storage.root_at(user, settings(), "home")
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
    assert job.state == "stopped" and "desactivada" in job.reason and (home / "a.txt").exists()


def test_not_too_many_at_once(app, logged, home):
    client, token = logged
    for _n in range(jobs.MAX_RUNNING):
        _core_job(app, "ana", "delete", ["x"])                 # reservadas, «en marcha»
    (home / "a.txt").write_text("a")
    resp = _start(client, token, action="delete", address="home", items=["a.txt"])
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
    assert job.state == "done" and text in job.errors[0]["error"]


def _wait_all(app, seconds=30.0):
    import time
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with jobs._LOCK:
            if not any(j.state == "running" for j in jobs._JOBS.values()):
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
        delete = _start(client, token, action="delete", address="home", items=[f"{name}-{i:02d}.txt" for i in range(15)])
        move = _start(client, token, action="move", address="home", items=[f"{name}-{i:02d}.txt" for i in range(15, 25)],
                      dest_address="home", dest_path="destino")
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
            rows = db.execute("SELECT * FROM trash_items WHERE owner_id = ?", (uid,)).fetchall()
            assert len(rows) == 15 and {r["deleted_by"] for r in rows} == {name}
            assert all(r["name"].startswith(name) for r in rows)
            for row in rows:
                assert (home / TRASH_DIR / row["stored_rel"] / row["name"]).exists()
            audited = db.execute("SELECT username, target FROM audit_log WHERE action IN ('delete', 'move') "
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
    workers = [threading.Thread(target=_start, args=(c, t), kwargs={"action": "delete", "address": SHARE, "items": names})
               for c, t in clients]
    for w in workers:
        w.start()
    for w in workers:
        w.join(30)
    _wait_all(app)
    with app.app_context():
        rows = get_db().execute("SELECT * FROM trash_items WHERE root_key = ? AND state = 'trash'", (S(SHARE),)).fetchall()
    assert sorted(r["name"] for r in rows) == names                     # cada uno, una vez
    for row in rows:
        assert (shared / TRASH_DIR / row["stored_rel"] / row["name"]).read_text() == row["name"]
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


# --------------------------------------------------------------------------- mantenimiento («Ejecutar ahora»)

def _orphan(home, uid: str):
    """Algo en ``.sw-trash`` sin fila (un borrado a medias de hace tiempo, o una copia restaurada): se recupera."""
    import os
    import time
    where = home / TRASH_DIR / uid[:2] / uid
    where.mkdir(parents=True)
    (where / "viejo.txt").write_text("x", encoding="utf-8")
    stamp = time.time() - 7200
    for p in [where, *where.rglob("*")]:
        os.utime(p, (stamp, stamp))


def test_run_a_maintenance_task_now(app, admin, tmp_path):
    """«Ejecutar ahora» es una tarea más: la vuelta entera aunque la programada ya hiciera una hace poco, lo que
    encontró en el resultado, en *Sistema → Mantenimiento* y en la auditoría (``task=… clave=valor``)."""
    from storageweb.clock import now_iso
    from storageweb.core import maintenance, trash
    client, token = admin
    uid = "ab" + "c" * 30
    _orphan(tmp_path / "data" / "homes" / "root", uid)
    with app.app_context():
        maintenance.put_state(get_db(), trash.CHECK_CURSOR_KEY, {"cursor": None, "done": now_iso()})
    job = _start(client, token, action="maintenance", task="trash_check").get_json()
    assert job["state"] == "done" and job["cancellable"] and job["source_label"] == "Comprobar la papelera"
    assert job["percent"] == 100 and job["duration_seconds"] >= 0
    result = job["result"]                          # lo que pinta jobs.js: titular, tono y cifras con su tipo
    assert result["headline"] == "1 cambio hecho" and result["tone"] == "ok"
    figures = {f["key"]: f for f in result["figures"]}
    assert figures["adopted"]["value"] == 1 and figures["adopted"]["kind"] == "fixed"
    assert figures["adopted"]["label"] == "Huérfanos recuperados" and figures["checked"]["kind"] == "info"
    # Dónde verlo: la página del detalle y, la cifra con casos, la auditoría de esos casos (la de 0, sin enlace)
    assert result["details"]["label"] == "Papelera" and result["details"]["url"].endswith("/admin/settings/trash")
    assert figures["adopted"]["url"].endswith("/admin/settings/audit?action=trash_adopted#audit-log") and "url" not in figures["missing"]
    assert "Huérfanos recuperados: 1" in job["summary"]
    row = last_audit(app, "maintenance_ran")
    assert row["username"] == "root" and row["detail"].startswith("task=trash_check checked=")
    assert " adopted=1 " in row["detail"] and " missing=0 " in row["detail"]
    with app.app_context():
        assert get_db().execute("SELECT state FROM trash_items WHERE uid = ?", (uid,)).fetchone()["state"] == "trash"
        result = maintenance.state(get_db())[maintenance.RESULTS_KEY]["trash_check"]
    assert {f["key"]: f["value"] for f in result["figures"]}["adopted"] == 1
    assert result["created_by"] == "root" and not result["error"]
    html = client.get("/admin/settings/maintenance?tab=tasks").get_data(as_text=True)
    assert "Huérfanos recuperados: <a href=\"/admin/settings/audit?action=trash_adopted#audit-log\"><b>1</b></a>" in html
    assert "1 cambio hecho" in html and "por root" in html


def test_maintenance_task_that_fails_or_is_running(app, admin, monkeypatch):
    import dataclasses

    from storageweb.core import maintenance
    client, token = admin
    broken = dataclasses.replace(maintenance.find_task("session_cleanup"), run=lambda conn, cfg, run: 1 / 0)
    monkeypatch.setitem(maintenance._TASKS, "session_cleanup", broken)
    job = _start(client, token, action="maintenance", task="session_cleanup").get_json()
    assert job["state"] == "failed" and "division by zero" in job["reason"] and not job["cancellable"]
    assert job["result"]["headline"] == "Falló" and job["result"]["tone"] == "bad"
    assert job["result"]["notes"] == ["division by zero"]
    row = last_audit(app, "maintenance_failed")
    assert row["level"] == "error" and row["detail"] == 'task=session_cleanup error="division by zero"'

    with maintenance.holding("ip_ban_cleanup") as held:  # ya en marcha: la programada
        assert held
        resp = _start(client, token, action="maintenance", task="ip_ban_cleanup")
        assert resp.status_code == 409 and "ya está en marcha" in resp.get_json()["error"]
    assert _start(client, token, action="maintenance", task="nada").status_code == 404


def test_maintenance_tasks_are_for_admins(app, logged):
    client, token = logged
    assert _start(client, token, action="maintenance", task="session_cleanup").status_code == 403


def test_maintenance_headline_from_the_figures(app):
    """El titular sale de las cifras y su tipo: lo arreglado son cambios, lo raro «para revisar», los problemas
    aparte; sin nada de eso, «Todo en orden»."""
    from storageweb.core import maintenance
    from storageweb.i18n import N_
    run = maintenance.Run("x")
    run.figure("checked", 1240, N_("Items checked"))
    assert maintenance.describe(run.result())["headline"] == "Todo en orden"
    run.figure("missing", 3, N_("Leftovers deleted"), "fixed")
    run.figure("adopted", 1, N_("Orphans brought back"), "fixed")
    run.figure("skipped", 1, N_("Places that did not answer"), "bad")
    shown = maintenance.describe(run.result())
    assert shown["headline"] == "4 cambios hechos, 1 problema" and shown["tone"] == "bad"
    assert shown["figures"][0]["text"] == "1240" or shown["figures"][0]["text"] == "1.240"
    assert run.detail() == "task=x checked=1240 missing=3 adopted=1 skipped=1"
    with pytest.raises(ValueError):
        run.figure("raro", 1, N_("Items checked"), "otro")


def test_run_several_maintenance_tasks_at_once(app, admin, monkeypatch):
    """Las elegidas (o todas las activas) van en una sola tarea, una detrás de otra y en el orden de la página: cada
    una con su entrada de auditoría y, al acabar, una línea por tarea; si una falla, las demás siguen."""
    import dataclasses

    from storageweb.core import maintenance
    from storageweb.db.repositories import audit
    client, token = admin
    job = _start(client, token, action="maintenance", items=["ip_ban_cleanup", "session_cleanup"]).get_json()
    assert job["state"] == "done" and job["source_label"] == "2 tareas de mantenimiento" and job["percent"] == 100
    assert job["tasks"] == ["session_cleanup", "ip_ban_cleanup"]                    # en el orden de la página
    result = job["result"]
    assert result["headline"] == "Todo en orden" and result["detail"] == "2 tareas ejecutadas"
    assert [t["label"] for t in result["tasks"]] == ["Cerrar las sesiones caducadas", "Bloqueos de IP caducados"]
    with app.app_context():
        details = [r["detail"] for r in audit.recent(get_db(), action="maintenance_ran")]
    assert "task=session_cleanup closed=0" in details and "task=ip_ban_cleanup removed=0" in details

    # Una que falla no para las demás
    original = maintenance.find_task("session_cleanup")
    broken = dataclasses.replace(original, run=lambda conn, cfg, run: 1 / 0)
    monkeypatch.setitem(maintenance._TASKS, "session_cleanup", broken)
    job = _start(client, token, action="maintenance", items=["session_cleanup", "ip_ban_cleanup"]).get_json()
    assert job["state"] == "done" and job["result"]["tone"] == "bad"
    assert job["result"]["headline"] == "1 tarea falló"
    assert [t["headline"] for t in job["result"]["tasks"]] == ["Falló", "Todo en orden"]

    # Todas las activas: las que tienen intervalo (la de vulnerabilidades, a 0 en los tests, no)
    monkeypatch.setitem(maintenance._TASKS, "session_cleanup", original)
    job = _start(client, token, action="maintenance", all=True).get_json()
    assert job["state"] == "done" and "session_cleanup" in job["tasks"] and "trash_check" in job["tasks"]
    assert "vulnerability_check" not in job["tasks"]

    assert _start(client, token, action="maintenance", items=["session_cleanup", "nada"]).status_code == 404
    assert _start(client, token, action="maintenance", items=[]).status_code == 400


def test_run_several_without_javascript(app, admin):
    client, token = admin
    html = client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": ["session_cleanup", "ip_ban_cleanup"]},
                       follow_redirects=True).get_data(as_text=True)
    assert "Hecho: Todo en orden. 2 tareas ejecutadas" in html
    assert "Cerrar las sesiones caducadas: Todo en orden" in html
    html = client.post("/admin/settings/maintenance/run", data={"_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "No hay nada elegido." in html


# --------------------------------------------------------------------------- programación e historial

@pytest.fixture
def elsewhere_task(monkeypatch):
    """Una tarea que se programa en otra página (``every``, con el ajuste de esa página): hoy ninguna real va así,
    pero la pestaña Programación lo sabe enseñar («Se programa en …» con el enlace al campo)."""
    from storageweb.core import maintenance
    task = maintenance.Task("elsewhere", lambda cfg: 0, lambda conn, cfg: None, order=99, label="De otra página",
                            page="backups", field="maintenance.backup_keep_count")
    monkeypatch.setitem(maintenance._TASKS, "elsewhere", task)
    return task


def test_schedule_each_task_from_the_page(app, admin, elsewhere_task):
    """Pestaña *Programación*: cada cuánto, en minutos; solo se guarda lo que no va como de serie, y la tarea lo
    sigue (también «Nunca»). Las que dependen de otra página no se programan aquí."""
    from storageweb.core import maintenance
    from storageweb.web.context import settings as current
    from tests.helpers import stored_settings
    client, token = admin
    html = client.get("/admin/settings/maintenance?tab=schedule").get_data(as_text=True)
    assert 'name="schedule_session_cleanup"' in html and 'name="schedule_backup"' in html     # la copia, una más
    assert 'name="schedule_elsewhere"' not in html and "Se programa en" in html     # la de otra página, ahí
    resp = client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_session_cleanup": "0",
                                                            "schedule_trash_check": "360", "schedule_ip_ban_cleanup": "60"})
    assert resp.status_code == 302
    assert stored_settings(app)["maintenance"]["schedule"] == {"session_cleanup": 0, "trash_check": 360, "vulnerability_check": 0}   # (esta, del conftest)
    with app.test_request_context():
        cfg = current()
        assert maintenance.find_task("session_cleanup").hours(cfg) == 0
        assert maintenance.find_task("trash_check").hours(cfg) == 6
        assert maintenance.find_task("ip_ban_cleanup").hours(cfg) == 1
    html = client.get("/admin/settings/maintenance?tab=schedule").get_data(as_text=True)
    assert "Nunca (solo a mano)" in html
    # Lo que no vale, junto al campo y sin guardar nada
    html = client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_session_cleanup": "3"},
                       follow_redirects=True).get_data(as_text=True)
    assert "minutos de 5 a 43200" in html
    assert stored_settings(app)["maintenance"]["schedule"] == {"session_cleanup": 0, "trash_check": 360, "vulnerability_check": 0}


def test_history_of_a_task(app, admin):
    """Cada ejecución (la programada y a mano) queda en el historial de su tarea: cuándo, quién, cuánto tardó y lo
    que encontró. JSON para la ventana; sin JavaScript, la página con él."""
    from storageweb.core import maintenance
    from storageweb.db.repositories import maintenance_runs
    client, token = admin
    _start(client, token, action="maintenance", task="ip_ban_cleanup")
    with app.app_context():
        maintenance.run_task(get_db(), settings(), maintenance.find_task("ip_ban_cleanup"))     # la programada
        runs = maintenance.history(get_db(), "ip_ban_cleanup")
    assert len(runs) == 2 and runs[0]["created_by"] == "system" and runs[1]["created_by"] == "root" and runs[1]["by_hand"]
    assert runs[0]["result"]["figures"][0]["label"] == "Bloqueos de IP caducados quitados"
    data = client.get("/admin/settings/maintenance/history/ip_ban_cleanup", headers={"Accept": "application/json"}).get_json()
    assert data["label"] == "Bloqueos de IP caducados" and [r["created_by_name"] for r in data["runs"]] == ["Programada", "root"]
    assert data["runs"][0]["result"]["headline"] == "Todo en orden" and data["runs"][0]["duration_text"].endswith(" s")
    resp = client.get("/admin/settings/maintenance/history/ip_ban_cleanup")
    assert resp.status_code == 302 and "task=ip_ban_cleanup" in resp.location
    html = client.get(resp.location).get_data(as_text=True)
    assert "Historial de «Bloqueos de IP caducados»" in html and "Programada" in html
    assert client.get("/admin/settings/maintenance/history/nada").status_code == 404
    # Se guardan las últimas de cada tarea
    with app.app_context():
        for _ in range(maintenance_runs.RUNS_KEPT + 5):
            maintenance_runs.add(get_db(), "ip_ban_cleanup", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:01+00:00",
                                 1, "system", False, {})
        assert maintenance_runs.count(get_db(), "ip_ban_cleanup") == maintenance_runs.RUNS_KEPT


def test_the_scheduler_runs_the_due_tasks_without_requests(app, monkeypatch):
    """El programador del servicio: un hilo que mira cada poco qué tareas tocan, sin esperar a que llegue una
    petición; se arranca una sola vez y se para."""
    import threading

    from storageweb.core import maintenance
    from storageweb.web import background
    seen = threading.Event()
    monkeypatch.setattr(background, "FIRST_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(maintenance, "run_due", lambda conn, cfg: seen.set() or [])
    thread = background.start_scheduler(app, every=0.05)
    try:
        assert thread is not None and seen.wait(5)
        assert background.start_scheduler(app) is None            # una sola vez por aplicación
    finally:
        background.stop_scheduler(app)
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_every_view_of_the_task_list(app, admin):
    """Las vistas de prueba de la lista de tareas (?view=, se recuerda): todas pintan cada tarea con su casilla,
    «Ejecutar ahora» y su historial, y la que está en marcha lo dice."""
    from storageweb.core import maintenance
    from storageweb.web.views.settings.maintenance import VIEWS
    client, token = admin
    _start(client, token, action="maintenance", task="session_cleanup")
    with maintenance.holding("trash_check") as held:  # una en marcha
        assert held
        for key, _label, _icon in VIEWS:
            html = client.get(f"/admin/settings/maintenance?view={key}").get_data(as_text=True)
            assert 'value="session_cleanup"' in html and 'value="trash_check"' in html, key      # sus casillas
            if key == "panels":                                     # en Paneles, el historial de la elegida
                assert "view=panels&amp;task=session_cleanup" in html, key
            else:
                assert "/admin/settings/maintenance/history/session_cleanup" in html, key       # su historial
            assert "En marcha" in html, key
            assert "Sesiones caducadas cerradas" in html or "Todo en orden" in html, key
        # Se recuerda la última elegida (también si llega una que no existe)
        last = VIEWS[-1][0]
        assert f'data-view="{last}"' in client.get("/admin/settings/maintenance").get_data(as_text=True)
        assert f'data-view="{last}"' in client.get("/admin/settings/maintenance?view=nada").get_data(as_text=True)
        html = client.get("/admin/settings/maintenance?view=panels&task=session_cleanup").get_data(as_text=True)
        assert "Cerrar las sesiones caducadas" in html and "Historial" in html
        assert "Ver el detalle en Sesiones y tokens" in html and 'href="#f-schedule-session_cleanup"' in html    # y «Cambiar»
        detail = html[html.index('class="mt-view-pdetail"'):]
        assert "mt-task-history" not in detail                       # el historial ya está en el panel


def test_the_background_tab(app, admin):
    """*En segundo plano*: el programador (en los tests no se arranca: parado), las tareas de todas las personas con
    quién y cómo acabaron, y los hilos del servicio con lo que hacen."""
    from storageweb.web import background
    client, token = admin
    _start(client, token, action="maintenance", task="session_cleanup")
    html = client.get("/admin/settings/maintenance?tab=background").get_data(as_text=True)
    assert "En segundo plano" in html and "Programador" in html and "Parado" in html and "Vueltas del programador" in html
    tab = html[html.index('id="jobs-title"'):html.index('id="threads-title"')]
    assert "Cerrar las sesiones caducadas" in tab and "root" in tab and "Hecho" in tab and "Todo en orden" in tab
    # Con el programador en marcha: desde cuándo y la próxima vuelta
    thread = background.start_scheduler(app, every=3600)
    try:
        html = client.get("/admin/settings/maintenance?tab=background").get_data(as_text=True)
        assert "mira cada 3600 segundos" in html and "Programador de tareas" in html and "storageweb-scheduler" in html
    finally:
        background.stop_scheduler(app)
    thread.join(timeout=5)


def test_how_often_the_scheduler_looks(app, admin, monkeypatch):
    """``maintenance.scheduler_seconds`` (Programación): de 10 a 300; el programador lo lee en cada vuelta."""
    import threading

    from storageweb.core import maintenance
    from storageweb.web import background
    from tests.helpers import stored_settings
    client, token = admin
    client.post("/admin/settings/maintenance", data={"_csrf": token, "maintenance_scheduler_seconds": "30"})
    assert stored_settings(app)["maintenance"]["scheduler_seconds"] == 30
    html = client.post("/admin/settings/maintenance", data={"_csrf": token, "maintenance_scheduler_seconds": "5"},
                       follow_redirects=True).get_data(as_text=True)
    assert "maintenance.scheduler_seconds" in html and stored_settings(app)["maintenance"]["scheduler_seconds"] == 30
    ran = threading.Event()
    monkeypatch.setattr(background, "FIRST_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(maintenance, "run_due", lambda conn, cfg: ran.set() or [])
    thread = background.start_scheduler(app)
    try:
        assert ran.wait(5)
        state = app.extensions["storageweb.maintenance"]
        for _ in range(50):
            if state["interval_seconds"] == 30:
                break
            threading.Event().wait(0.05)
        assert state["interval_seconds"] == 30 and background.scheduler_status(app)["interval_seconds"] == 30
    finally:
        background.stop_scheduler(app)
    thread.join(timeout=5)


def test_every_schedule_design(app, admin, elsewhere_task):
    """Los diseños de prueba de Programación (?schedule_view=): todos se pintan, y guardan lo que traen: minutos, número y
    unidad («Otra», el interruptor) o el interruptor apagado (nunca); las tareas que no traen se quedan como estaban."""
    from storageweb.web.views.settings.maintenance import SCHEDULE_VIEWS
    from tests.helpers import stored_settings
    client, token = admin
    for key, _label, _icon in SCHEDULE_VIEWS:
        html = client.get(f"/admin/settings/maintenance?schedule_view={key}").get_data(as_text=True)
        assert f'data-schedule-view="{key}"' in html and "schedule_" in html, key
    # Otra: 2 horas
    client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_session_cleanup": "custom",
                                                     "schedule_session_cleanup_amount": "2", "schedule_session_cleanup_unit": "hours"})
    assert stored_settings(app)["maintenance"]["schedule"]["session_cleanup"] == 120
    # Nunca, y otra con 3 días; la que no viene en el formulario, como estaba
    client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_ip_ban_cleanup": "0"})
    schedule = stored_settings(app)["maintenance"]["schedule"]
    assert schedule["ip_ban_cleanup"] == 0 and schedule["session_cleanup"] == 120
    client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_ip_ban_cleanup": "custom",
                                                     "schedule_ip_ban_cleanup_amount": "3", "schedule_ip_ban_cleanup_unit": "days"})
    assert stored_settings(app)["maintenance"]["schedule"]["ip_ban_cleanup"] == 4320
    # Volver a la de serie la quita de lo guardado
    client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_session_cleanup": "60"})
    assert "session_cleanup" not in stored_settings(app)["maintenance"]["schedule"]
    html = client.get("/admin/settings/maintenance?schedule_view=panels&schedule_task=trash_check").get_data(as_text=True)
    assert 'id="f-schedule-trash_check"' in html and "Ayer, hoy y mañana" in html and "mt-schedule-tl-mark is-next" in html
    # Una que se programa en otra página: su etiqueta con el enlace, no los botones
    html = client.get("/admin/settings/maintenance?schedule_view=panels&schedule_task=elsewhere").get_data(as_text=True)
    detail = html[html.index('class="mt-schedule-pdetail"'):]
    assert "Se programa en" in detail and "mt-schedule-seg" not in detail
    html = client.get("/admin/settings/maintenance?schedule_view=groups").get_data(as_text=True)
    assert "Se programa en" in html and "Copias de seguridad" in html


def test_the_link_goes_to_the_setting_it_depends_on(admin, elsewhere_task):
    """«Se programa en …» / «Apagada ahora: … en …» llevan al campo (#f-…), que está en su página (aunque sea en una
    pestaña)."""
    from storageweb.core import maintenance
    from storageweb.web.views.settings.maintenance import _page_of

    client, _ = admin
    with client.application.test_request_context():
        cfg = settings()
        # (la página, el ancla, si la tabla lo enlaza ahora: las de otra página y las apagadas por falta de algo)
        linked = {t.name: (_page_of(t.page).url(), "f-" + t.field_of(cfg).replace(".", "-"),
                           not t.configurable or not t.available(cfg))
                  for t in maintenance.tasks() if t.field_of(cfg)}
    assert {"elsewhere", "audit_cleanup", "monitoring_measure", "thumbnail_cleanup", "common_passwords"} <= set(linked)
    html = client.get("/admin/settings/maintenance?schedule_view=table").get_data(as_text=True)
    assert linked["elsewhere"][2] and linked["monitoring_measure"][2]        # de otra página; apagada (sin métricas)
    for name, (url, anchor, shown) in linked.items():
        assert not shown or f'href="{url}#{anchor}"' in html, name
        # (en Mantenimiento, en una pestaña aún sin pintar: la que dice tenerla, data-tab-anchors, se abre)
        page = client.get(url).get_data(as_text=True)
        assert f'id="{anchor}"' in page or re.search(rf'data-tab-anchors="[^"]*\b{anchor}\b', page), name


def test_check_the_accounts_is_scheduled_in_maintenance(app, admin):
    """La revisión de las cuentas no tiene un ajuste propio en la tarjeta de su método: la tarjeta (la de un Entra ID
    dado de alta) enlaza con la tarea (en cualquier diseño de Programación tiene su ancla)."""
    client, _ = admin
    update_settings(app, auth=entraid_auth())
    page = client.get("/admin/settings/auth").get_data(as_text=True)
    assert "directory_sync_minutes" not in page
    assert '/admin/settings/maintenance?schedule_task=directory_sync#f-schedule-directory_sync' in page
    for view in ("table", "groups", "panels"):
        html = client.get(f"/admin/settings/maintenance?schedule_view={view}&schedule_task=directory_sync").get_data(as_text=True)
        assert 'id="f-schedule-directory_sync"' in html, view


def test_what_the_scheduler_runs_is_audited_as_system(app, monkeypatch):
    """Cada ejecución programada queda en la auditoría como «system»: «info» si cambió algo, «debug» si todo estaba
    en orden; si falla, ``maintenance_failed``."""
    from storageweb.core import maintenance

    def tidy(conn, cfg, run):
        run.figure("seen", 3, "Seen")

    def busy(conn, cfg, run):
        run.figure("fixed", 2, "Fixed", "fixed")

    def broken(conn, cfg, run):
        raise RuntimeError("roto")

    with app.test_request_context():
        conn, cfg = get_db(), settings()
        for name, fn, level in (("tidy", tidy, "debug"), ("busy", busy, "info")):
            maintenance.run_task(conn, cfg, maintenance.Task(name, None, fn, takes_run=True, minutes=60))
            row = last_audit(app, "maintenance_scheduled")
            assert (row["username"], row["level"], row["detail"].split()[0]) == ("system", level, f"task={name}")
        maintenance.run_task(conn, cfg, maintenance.Task("broken", None, broken, takes_run=True, minutes=60))
    row = last_audit(app, "maintenance_failed")
    assert row["username"] == "system" and "task=broken" in row["detail"] and 'error="roto"' in row["detail"]


def test_panels_shows_yesterday_today_and_tomorrow(app, admin, elsewhere_task):
    """Paneles de Programación: la línea de 48 h con las hechas (del color de cómo fueron, del historial) y las que
    tocan; y la última con lo que encontró."""
    from storageweb.core import maintenance

    client, _ = admin
    with app.test_request_context():
        maintenance.run_task(get_db(), settings(), maintenance.find_task("session_cleanup"))
    html = client.get("/admin/settings/maintenance?schedule_view=panels&schedule_task=session_cleanup").get_data(as_text=True)
    detail = html[html.index('class="mt-schedule-pdetail"'):]
    assert detail.count('class="mt-schedule-tl-mark is-ok"') == 1            # la de ahora mismo, bien
    assert detail.count("mt-schedule-tl-mark is-next") == 24                 # cada hora: las de las próximas 24 h
    assert 'class="mt-schedule-tl is-dense"' in detail and "Ayer, hoy y mañana" in detail
    assert "La última:" in detail and "Todo en orden" in detail and "Sesiones caducadas cerradas" in detail
    strip = detail[detail.index("mt-schedule-bars"):]
    strip = strip[:strip.index("</span>")]
    assert strip.count('<i class="tone-none">') == 11 and strip.count('<i class="tone-ok">') == 1   # las últimas 12
    # Una que no se programa aquí: sin próximas, y dónde se programa
    html = client.get("/admin/settings/maintenance?schedule_view=panels&schedule_task=elsewhere").get_data(as_text=True)
    detail = html[html.index('class="mt-schedule-pdetail"'):]
    assert "mt-schedule-tl-mark is-next" not in detail and "Se programa en" in detail


def test_a_task_at_a_time_from_the_page(app, admin):
    """Paneles: «Cada cierto tiempo» o «A una hora»: todos los días, unos días de la semana o del mes, a una o varias
    horas. Tabla y Por tema lo enseñan y lo dejan como está; elegir otra frecuencia lo pasa a cada cierto tiempo."""
    from tests.helpers import stored_settings
    client, token = admin

    def post(**form):
        return client.post("/admin/settings/maintenance", data={"_csrf": token, **form},
                           follow_redirects=True).get_data(as_text=True)

    html = client.get("/admin/settings/maintenance?schedule_view=panels&schedule_task=backup").get_data(as_text=True)
    assert 'name="schedule_backup_mode" value="at"' in html and "Unos días de la semana" in html
    # Lunes, miércoles y viernes a las 03:00 (la copia, de serie «Nunca», queda activa)
    post(schedule_backup_mode="at", schedule_backup_calendar="weekly", schedule_backup_week_days=["1", "3", "5"],
         schedule_backup_times="03:00", schedule_backup="0")
    stored = stored_settings(app)["maintenance"]
    assert stored["schedule_at"] == {"backup": "1,3,5 03:00"} and stored["schedule"]["backup"] == 1440
    # Tabla y Por tema: el mismo editor (el modo, los días y la hora), con lo guardado
    for view in ("table", "groups"):
        html = client.get(f"/admin/settings/maintenance?schedule_view={view}").get_data(as_text=True)
        assert 'name="schedule_backup_mode" value="at" aria-label="A una hora" checked' in html, view
        assert 'name="schedule_backup_week_days" value="3" checked' in html and 'value="03:00"' in html, view
    assert "Lunes, miércoles y viernes a las 03:00" in client.get("/admin/settings/maintenance?tab=tasks").get_data(as_text=True)
    # Cada mes, los días 1 y 15, a dos horas
    post(schedule_backup_mode="at", schedule_backup_calendar="monthly", schedule_backup_month_days="1, 15",
         schedule_backup_times="04:30, 16:00")
    assert stored_settings(app)["maintenance"]["schedule_at"] == {"backup": "m1,15 04:30,16:00"}
    assert "Cada mes, los días 1 y 15 a las 04:30 y 16:00" in client.get("/admin/settings/maintenance?tab=tasks").get_data(as_text=True)
    # Sin hora, o por días sin ninguno: el error y nada cambia
    html = post(schedule_backup_mode="at", schedule_backup_calendar="weekly", schedule_backup_times="03:00")
    assert "a una hora: di a qué hora" in html
    assert stored_settings(app)["maintenance"]["schedule_at"] == {"backup": "m1,15 04:30,16:00"}
    # Volver a cada cierto tiempo (Paneles, o elegirlo en la Tabla): ya no a una hora
    post(schedule_backup_mode="every", schedule_backup="360")
    assert stored_settings(app)["maintenance"].get("schedule_at", {}) == {}         # (como de serie: no se guarda)
    assert stored_settings(app)["maintenance"]["schedule"]["backup"] == 360
    # La zona: en Sistema → General (como el idioma), un nombre IANA; mal escrito, el error y no se guarda
    from tests.helpers import settings_form
    form = settings_form(client, "general")
    assert "Las horas fijas van con la zona horaria UTC" in client.get("/admin/settings/maintenance").get_data(as_text=True)
    client.post("/admin/settings/general", data={**form, "timezone": "America/Mexico_City"})
    assert stored_settings(app)["timezone"] == "America/Mexico_City"
    html = client.post("/admin/settings/general", data={**form, "timezone": "Marte/Olympus"},
                       follow_redirects=True).get_data(as_text=True)
    assert "no es una zona horaria" in html and stored_settings(app)["timezone"] == "America/Mexico_City"
    page = client.get("/admin/settings/maintenance").get_data(as_text=True)
    assert "Las horas fijas van con la zona horaria America/Mexico_City" in page and "/admin/settings/general#f-timezone" in page


def test_what_to_do_when_it_already_exists(app, logged, home, tmp_path):
    """Si ya hay uno con ese nombre en el destino, se pregunta antes (/transfer/conflicts) y se hace lo elegido para
    cada uno: reemplazar (el de antes, a la papelera), conservar los dos (otro nombre) u omitir."""
    client, token = logged
    share = tmp_path / "compartida"
    for name in ("a.txt", "b.txt", "c.txt", "nuevo.txt"):
        (home / name).write_text("nuevo " + name)
    for name in ("a.txt", "b.txt", "c.txt"):
        (share / name).write_text("viejo " + name)
    asked = client.post("/transfer/conflicts", json={"action": "copy", "address": "home", "items": [
        "a.txt", "b.txt", "c.txt", "nuevo.txt"], "dest_address": SHARE, "dest_path": ""}, headers={"X-CSRF-Token": token})
    found = asked.get_json()
    assert asked.status_code == 200 and found["can_replace"] and found["to_trash"]
    assert sorted(c["name"] for c in found["conflicts"]) == ["a.txt", "b.txt", "c.txt"]
    assert not any(c["itself"] for c in found["conflicts"])
    job = _start(client, token, action="copy", address="home", items=["a.txt", "b.txt", "c.txt", "nuevo.txt"],
                 dest_address=SHARE, dest_path="", conflicts={"a.txt": "replace", "b.txt": "keep", "c.txt": "skip"}).get_json()
    assert job["state"] == "done" and job["done"] == 4 and job["skipped"] == 1 and job["failed"] == 0
    assert (share / "a.txt").read_text() == "nuevo a.txt"                    # reemplazado (el viejo, a la papelera)
    assert (share / "b.txt").read_text() == "viejo b.txt" and (share / "b (1).txt").read_text() == "nuevo b.txt"
    assert (share / "c.txt").read_text() == "viejo c.txt" and (share / "nuevo.txt").exists()
    assert any(p.name == "a.txt" for p in (share / TRASH_DIR).rglob("a.txt"))
    assert last_audit(app, "delete")["detail"] == "reason=replaced action=copy"
    # Copiarlo en su misma carpeta choca consigo mismo: «conservar los dos» (reemplazarse no tiene sentido)
    itself = client.post("/transfer/conflicts", json={"action": "copy", "address": "home", "items": ["nuevo.txt"],
                                                      "dest_address": "home", "dest_path": ""},
                         headers={"X-CSRF-Token": token}).get_json()["conflicts"]
    assert itself[0]["itself"]
    _start(client, token, action="copy", address="home", items=["nuevo.txt"], dest_address="home", dest_path="",
           on_conflict="replace")
    assert (home / "nuevo (1).txt").exists() and (home / "nuevo.txt").exists()
    assert _start(client, token, action="copy", address="home", items=["a.txt"], dest_address=SHARE, dest_path="",
                  on_conflict="otra").status_code == 400


def test_replacing_needs_deleting_in_the_destination(make_app, tmp_path):
    app = make_app({"permissions": {"user": {"delete": False}}})
    client, token = signed_in(app, "ana")
    home = tmp_path / "data" / "homes" / "ana"
    (home / "d").mkdir(parents=True)
    (home / "a.txt").write_text("a")
    (home / "d" / "a.txt").write_text("viejo")
    found = client.post("/transfer/conflicts", json={"action": "copy", "address": "home", "items": ["a.txt"],
                                                     "dest_address": "home", "dest_path": "d"},
                        headers={"X-CSRF-Token": token}).get_json()
    assert found["can_replace"] is False
    assert _start(client, token, action="copy", address="home", items=["a.txt"], dest_address="home", dest_path="d",
                  conflicts={"a.txt": "replace"}).status_code == 403
    assert (home / "d" / "a.txt").read_text() == "viejo"


def test_the_question_says_when_there_is_no_trash(app, logged, home, tmp_path):
    """Reemplazar en una carpeta sin papelera elimina para siempre: se sabe antes de elegir."""
    share = tmp_path / "compartida"
    update_settings(app, storage={"shares": [{"uid": S(SHARE), "address": SHARE, "label": "Equipo", "path": str(share),
                                              "users": ["*"], "trash_enabled": False}]})
    client, token = logged
    (home / "a.txt").write_text("nuevo")
    (share / "a.txt").write_text("viejo")
    found = client.post("/transfer/conflicts", json={"action": "copy", "address": "home", "items": ["a.txt"],
                                                     "dest_address": SHARE, "dest_path": ""},
                        headers={"X-CSRF-Token": token}).get_json()
    assert found["can_replace"] and found["to_trash"] is False
    _start(client, token, action="copy", address="home", items=["a.txt"], dest_address=SHARE, dest_path="",
           conflicts={"a.txt": "replace"})
    assert (share / "a.txt").read_text() == "nuevo" and [p.name for p in share.iterdir()] == ["a.txt"]
