"""Un corte (se va la luz, se mata el proceso) en cualquier paso de guardar, mover, copiar o borrar: al volver, ningún
enlace ni favorito lleva a nada, no se pierde nada de lo que había y no quedan restos.

En cada paso (justo antes de tocar un archivo o de confirmar en la base de datos) se guarda una copia de todo, que es lo
que encontraría un servidor cortado ahí; después se arranca desde cada una."""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from storageweb.core import backends, files, people, storage, trash
from storageweb.core.backends.local import LocalBackend
from storageweb.core.files import operations
from storageweb.core.trash import checking
from storageweb.databases import SQLITE, engine_of
from storageweb.db import connect, copies
from storageweb.db.connection import server_engine
from storageweb.db.repositories import favorites, share_links
from storageweb.web.context import settings

from tests.helpers import S, add_user, api_token, basic_auth, update_settings

WATCHED = ("os.rename", "os.remove", "os.mkdir", "os.rmdir", "shutil.copyfile", "open")
_on_step = None          # lo que se llama en cada paso; None = nadie mira


def _hook(event: str, args: tuple) -> None:
    if _on_step is None:
        return
    if event in WATCHED and (event != "open" or (args[2] or 0) & (os.O_WRONLY | os.O_RDWR)):
        _on_step(event, str(args[0]))


sys.addaudithook(_hook)


def _watched(connect_):
    """Lo que abre una conexión, que además avisa antes de cada confirmación."""
    def opened(*args, **options):
        conn = connect_(*args, **options)
        conn.set_trace_callback(lambda sql: sql.startswith("COMMIT") and _on_step and _on_step("commit", ""))
        return conn
    return opened


def _copy(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*-shm", "*.log"))


SERVER_FILE = "server.db"       # la base de datos, si está en un servidor: no va con los archivos


@contextmanager
def _photos(world: Path, where: Path, database: str):
    """Las copias de ``world``, con su base de datos, en cada paso de lo que se haga dentro."""
    global _on_step
    taken: list[tuple[str, Path]] = []
    busy = False
    saved: Path | None = None            # la última de la base de un servidor: solo cambia al confirmar

    def photo(to: Path) -> None:
        nonlocal saved
        _copy(world, to)
        if engine_of(database) != SQLITE:
            if saved is None:
                copies.copy(database, to / SERVER_FILE)
            else:
                shutil.copyfile(saved, to / SERVER_FILE)
            saved = to / SERVER_FILE

    def step(event: str, path: str) -> None:
        nonlocal busy, saved
        if busy or (event != "commit" and not path.startswith(str(world))):
            return
        busy = True
        try:
            photo(where / str(len(taken)))
            if event == "commit":
                saved = None
            taken.append((f"{event} {path[len(str(world)):]}", where / str(len(taken))))
        finally:
            busy = False
    _on_step = step
    try:
        yield taken
    finally:
        _on_step = None
    photo(where / "end")
    taken.append(("end", where / "end"))


@pytest.fixture
def world(make_app, tmp_path):
    """Dos carpetas compartidas y la personal de ``ana``, con enlaces y favoritos de lo que hay dentro."""
    root = tmp_path / "data"
    for folder in ("team", "other"):
        (root / folder).mkdir(parents=True)
    share = {"users": ["*"], "trash_enabled": True}
    app = make_app({"permissions": {"user": {"edit": True}}, "storage": {"shares": [
        {"uid": S("team"), "address": "team", "label": "Team", "path": str(root / "team"), **share},
        {"uid": S("other"), "address": "other", "label": "Other", "path": str(root / "other"), **share}]}})
    ana = add_user(app, "ana")
    home = root / "homes" / "ana"
    for base in (root / "team", home):
        (base / "project" / "sub").mkdir(parents=True)
        (base / "project" / "a.txt").write_text("a")
        (base / "project" / "sub" / "b.txt").write_text("b")
        (base / "old").mkdir()
        (base / "old" / "c.txt").write_text("c")
        (base / "one.txt").write_text("one")
    (root / "other" / "old").mkdir()
    (root / "other" / "old" / "d.txt").write_text("d")
    with app.app_context():
        conn = connect(app.config["SW"]["database"])
        for key in (S("team"), "home"):
            for n, rel in enumerate(("project", "project/a.txt", "project/sub/b.txt", "one.txt")):
                is_dir = rel == "project"
                favorites.add(conn, ana, key, rel, is_dir)
                share_links.create(conn, owner_id=ana, token_hash=f"{key}{n}", token_enc="", root_key=key, rel=rel,
                                   is_dir=is_dir, mode="download", password_hash=None, expires_at=None,
                                   max_downloads=None, note=None)
        conn.close()
    return app, root


def _contents(root: Path) -> set[str]:
    return {p.read_text() for folder in ("team", "other", "homes") for p in (root / folder).rglob("*") if p.is_file()}


def _resume(app, root: Path, photo: Path) -> None:
    """Deja el disco y la base de datos como en ``photo`` y hace lo de un servidor que arranca minutos después."""
    app.extensions["storageweb.db_pool"].clear()        # en Windows, un archivo abierto no se puede borrar
    shutil.rmtree(root)
    _copy(photo, root)
    if (photo / SERVER_FILE).exists():
        copies.overwrite(photo / SERVER_FILE, app.config["SW"]["database"])
    conn = connect(app.config["SW"]["database"])
    try:
        conn.execute("UPDATE pending_operations SET created_at = '2026-01-01T00:00:00+00:00', updated_at = NULL")
        conn.commit()
        with app.test_request_context("/"):
            cfg = settings()
        files.finish_pending(conn, cfg)
        trash.check(conn, cfg)
        _nothing_dangles(conn, root)
    finally:
        conn.close()


def _nothing_dangles(conn, root: Path) -> None:
    where = {S("team"): root / "team", S("other"): root / "other", "home": root / "homes" / "ana"}
    assert conn.execute("SELECT COUNT(*) FROM pending_operations").fetchone()[0] == 0
    for table, active in (("favorites", "1 = 1"), ("share_links", "revoked_at IS NULL")):
        for row in conn.execute(f"SELECT root_key, rel FROM {table} WHERE {active}"):
            assert (where[row["root_key"]] / row["rel"]).exists(), f"{table}: {row['rel']}"
    for row in conn.execute("SELECT root_key, stored_rel, name FROM trash_items WHERE state = 'trash'"):
        assert (where[row["root_key"]] / ".sw-trash" / row["stored_rel"] / row["name"]).exists(), row["name"]
    kept = {row["stored_rel"] for row in conn.execute("SELECT stored_rel FROM trash_items WHERE state = 'trash'")}
    for base in where.values():
        for folder in (base / ".sw-trash").glob("*/*"):
            stored = f"{folder.parent.name}/{folder.name}"
            assert not any(folder.iterdir()) or stored in kept, "en la papelera y sin fila"
        assert not [p for p in base.rglob(".sw-upload-*") if p.is_dir()], "una carpeta a medias"


ACTIONS = {
    "save": ("PUT", "/dav/team/new.txt", {}),
    "save-over": ("PUT", "/dav/team/one.txt", {}),
    "rename-file": ("MOVE", "/dav/team/one.txt", {"Destination": "/dav/team/two.txt"}),
    "rename-folder": ("MOVE", "/dav/team/project", {"Destination": "/dav/team/plan"}),
    "rename-at-home": ("MOVE", "/dav/home/project", {"Destination": "/dav/home/plan"}),
    "rename-over-file": ("MOVE", "/dav/team/one.txt", {"Destination": "/dav/team/project/a.txt"}),
    "rename-over-folder": ("MOVE", "/dav/team/project", {"Destination": "/dav/team/old"}),
    "move-file": ("MOVE", "/dav/team/one.txt", {"Destination": "/dav/other/one.txt"}),
    "move-folder": ("MOVE", "/dav/team/project", {"Destination": "/dav/other/project"}),
    "move-over-folder": ("MOVE", "/dav/team/project", {"Destination": "/dav/other/old"}),
    "copy-folder": ("COPY", "/dav/team/project", {"Destination": "/dav/other/project"}),
    "copy-over-folder": ("COPY", "/dav/team/project", {"Destination": "/dav/other/old"}),
    "delete-file": ("DELETE", "/dav/team/one.txt", {}),
    "delete-folder": ("DELETE", "/dav/team/project", {}),
    "delete-at-home": ("DELETE", "/dav/home/project", {}),
}


@pytest.mark.parametrize("bin_on", [True, False], ids=["trash", "no-trash"])
@pytest.mark.parametrize("name", ACTIONS)
def test_a_cut_at_any_step_leaves_nothing_pointing_nowhere(world, tmp_path, monkeypatch, name, bin_on):
    app, root = world
    if not bin_on and name.startswith(("save", "copy-folder", "rename-f", "rename-at", "move-f")):
        pytest.skip("la papelera no interviene")
    update_settings(app, trash={"enabled": bin_on})
    monkeypatch.setattr(checking, "ADOPT_AFTER_SECONDS", 0)
    monkeypatch.setattr(operations, "_start", lambda *_args: None)      # su hilo abriría la base que aquí se cambia
    method, path, headers = ACTIONS[name]
    before = _contents(root)
    auth = basic_auth("ana", api_token(app, "ana"))
    client = app.test_client()
    assert client.open("/dav/team/", method="PROPFIND", headers={**auth, "Depth": "0"}).status_code == 207
    app.extensions["storageweb.db_pool"].clear()        # la que ya estaba abierta no avisa al confirmar
    database = app.config["SW"]["database"]
    with monkeypatch.context() as patch, _photos(root, tmp_path / "photos", database) as photos:
        patch.setattr(sqlite3, "connect", _watched(sqlite3.connect))
        if engine_of(database) != SQLITE:
            engine = server_engine(engine_of(database))
            patch.setattr(engine, "open_connection", _watched(engine.open_connection))
        done = client.open(path, method=method, headers={**auth, **headers}, data=b"nuevo" if method == "PUT" else None)
    assert done.status_code in (201, 204), done.text
    assert len(photos) > (2 if method == "PUT" else 4), photos
    # Lo que la orden dada borra para siempre
    lost = {"DELETE": before if not bin_on else set(), "PUT": {"one"}}.get(method, set())
    if "over" in name:
        lost = lost | ({"a"} if "file" in name else {"c", "d"} if not bin_on else set())
    for step, photo in photos:
        try:
            _resume(app, root, photo)
        except AssertionError as exc:
            raise AssertionError(f"cortado antes de: {step}") from exc
        assert before - lost <= _contents(root), f"se pierde algo cortado antes de: {step}"


CHILD = """
import os, sys
sys.path.insert(0, {root!r})
from storageweb import create_app
app = create_app({config!r})
def hook(event, args):
    if event == "os.rename" and str(args[1 if {after} else 0]).endswith("plan" if {after} else "project"):
        os._exit(9)
if {after}:
    from storageweb.core.files import operations
    operations.path_moved = lambda *a: os._exit(9)
else:
    sys.addaudithook(hook)
app.test_client().open("/dav/team/project", method="MOVE", headers={headers!r})
"""


@pytest.mark.parametrize("after", [False, True], ids=["before-renaming", "after-renaming"])
def test_a_killed_process(world, tmp_path, after):
    """Lo mismo, matando de verdad el proceso: antes de renombrar y entre renombrar y apuntarlo."""
    app, root = world
    headers = {**basic_auth("ana", api_token(app, "ana")), "Destination": "/dav/team/plan"}
    repo_root = str(Path(__file__).resolve().parents[3])
    code = CHILD.format(root=repo_root, config=str(tmp_path / "config.json"), after=after, headers=headers)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(Path(repo_root) / "src"), repo_root])}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=90)
    assert done.returncode == 9, done.stderr[-2000:]
    conn = connect(app.config["SW"]["database"])
    assert conn.execute("SELECT COUNT(*) FROM pending_operations").fetchone()[0] == 1
    conn.close()
    assert (root / "team" / "plan").exists() is after
    _copy(root, tmp_path / "photo")
    _resume(app, root, tmp_path / "photo")
    assert (root / "team" / "plan").exists() is after


@pytest.fixture
def desk(world):
    """La base de datos, los ajustes, la cuenta y la carpeta ``team``, para llamar a ``core/files`` directamente."""
    app, root = world
    conn = connect(app.config["SW"]["database"])
    with app.test_request_context("/"):
        cfg = settings()
    user = people.get_by_username(conn, "ana")
    team = next(r for r in storage.available_roots(user, cfg) if r["key"] == S("team"))
    yield conn, cfg, user, team, root / "team"
    conn.close()


def _pending(conn, user, team, *, action="move", new_rel="plan", incoming=None, aside=None, old=True):
    row = operations.repo.add(conn, action=action, user_id=user["id"], root_key=S("team"), rel="project",
                              new_root_key=S("team") if new_rel else None, new_rel=new_rel, incoming_rel=incoming,
                              aside_rel=aside, place_key=team["backend"].place_key("project"),
                              new_place_key=team["backend"].place_key(new_rel) if new_rel else None)
    if old:
        conn.execute("UPDATE pending_operations SET created_at = '2026-01-01T00:00:00+00:00'")
        conn.commit()
    return row


def _links(conn) -> list[str]:
    rows = conn.execute("SELECT rel FROM share_links WHERE root_key = ? AND revoked_at IS NULL", (S("team"),))
    return sorted(row["rel"] for row in rows)


def test_what_another_server_is_doing_is_left_alone(desk):
    """La fila que alguien ha renovado hace poco no se toca: puede ser de otro servidor con la misma base de datos."""
    conn, cfg, user, team, _folder = desk
    row = _pending(conn, user, team, old=False)
    assert files.finish_pending(conn, cfg) == 0
    conn.execute("UPDATE pending_operations SET created_at = '2026-01-01T00:00:00+00:00'")
    operations.repo.touch(conn, [row["id"]])
    assert files.finish_pending(conn, cfg) == 0
    conn.execute("UPDATE pending_operations SET updated_at = '2026-01-01T00:00:00+00:00'")
    conn.commit()
    assert files.finish_pending(conn, cfg) == 1


def test_a_folder_moved_in_part(desk):
    """En el almacenamiento de objetos cada archivo se mueve por su cuenta: lo que ya se fue, sus enlaces van con él."""
    conn, cfg, user, team, folder = desk
    _pending(conn, user, team)
    (folder / "plan").mkdir()
    (folder / "project" / "a.txt").rename(folder / "plan" / "a.txt")
    assert files.finish_pending(conn, cfg) == 1
    assert _links(conn) == ["one.txt", "plan/a.txt", "project", "project/sub/b.txt"]


def test_a_folder_deleted_in_part(desk):
    conn, cfg, user, team, folder = desk
    _pending(conn, user, team, action="delete", new_rel=None)
    (folder / "project" / "a.txt").unlink()
    assert files.finish_pending(conn, cfg) == 1
    assert _links(conn) == ["one.txt", "project", "project/sub/b.txt"]


def test_what_someone_put_there_meanwhile_is_kept(desk):
    """Lo de antes estaba apartado y alguien ha vuelto a crear la carpeta antes de que se retome: se quedan las dos."""
    conn, cfg, user, team, folder = desk
    aside = team["backend"].beside("old")
    _pending(conn, user, team, new_rel="old", aside=aside, incoming=team["backend"].beside("old"))
    (folder / "old").rename(folder / aside)
    (folder / "old").mkdir()
    (folder / "old" / "mine.txt").write_text("mine")
    assert files.finish_pending(conn, cfg) == 1
    assert (folder / "old" / "mine.txt").exists() and (folder / "old (1)" / "c.txt").exists()
    assert (folder / "project" / "a.txt").exists()


def test_a_location_that_does_not_answer_waits(desk, monkeypatch):
    conn, cfg, user, team, folder = desk
    _pending(conn, user, team)
    (folder / "project").rename(folder / "plan")
    with monkeypatch.context() as patch:
        def silent(*_args):
            raise backends.BackendError("no contesta")
        patch.setattr(LocalBackend, "stat", silent)
        assert files.finish_pending(conn, cfg) == 0
    assert files.finish_pending(conn, cfg) == 1
    assert _links(conn) == ["one.txt", "plan", "plan/a.txt", "plan/sub/b.txt"]


def test_a_failure_after_moving_is_put_right_at_once(desk, monkeypatch):
    """No hace falta que se corte: si falla al apuntarlo, se vuelve a mirar ahí mismo."""
    conn, _cfg, user, team, _folder = desk
    path_moved, calls = operations.path_moved, []

    def fails_once(*args):
        calls.append(args)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        path_moved(*args)
    monkeypatch.setattr(operations, "path_moved", fails_once)
    with pytest.raises(sqlite3.OperationalError):
        with files.relocating(conn, user, team, "project", team, "plan", move=True):
            team["backend"].rename("project", "plan")
    assert _links(conn) == ["one.txt", "plan", "plan/a.txt", "plan/sub/b.txt"]
    assert conn.execute("SELECT COUNT(*) FROM pending_operations").fetchone()[0] == 0


def test_a_long_operation_renews_its_row(desk, monkeypatch):
    conn, cfg, user, team, _folder = desk
    monkeypatch.setattr(operations, "BEAT_SECONDS", 0.05)
    monkeypatch.setattr(operations, "_beat", None)          # el hilo de otra prueba, que duerme más
    with files.relocating(conn, user, team, "project", team, "plan", move=True):
        conn.execute("UPDATE pending_operations SET created_at = '2026-01-01T00:00:00+00:00'")
        conn.commit()
        deadline = time.monotonic() + 10
        while conn.execute("SELECT updated_at FROM pending_operations").fetchone()[0] is None:
            assert time.monotonic() < deadline, "nadie la renueva"
            time.sleep(0.02)
        assert files.finish_pending(conn, cfg) == 0
        team["backend"].rename("project", "plan")
