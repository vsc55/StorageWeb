"""La papelera con muchos elementos (core/trash.py, web/views/trash.py): por trozos, totales sin
recorrer, vaciar como tarea, medir en segundo plano y la comprobación por pasadas."""
from __future__ import annotations

import os
import re
import time
import uuid
from datetime import timedelta

import pytest

from storageweb import clock
from storageweb.core import quota, trash
from storageweb.core.safe_paths import TRASH_DIR
from storageweb.core.trash import checking as trash_checking
from storageweb.core.trash import limits as trash_limits
from storageweb.db.repositories import trash as repo
from storageweb.web.context import get_db, settings
from tests.helpers import S, last_audit, update_settings, visible

ROWS = re.compile(r'class="trash-check" value="[0-9a-f]+" aria-label="Seleccionar ([^"]+)"')


@pytest.fixture
def app(make_app):
    return make_app({"permissions": {"user": {"view_trash": True}}, "tables": {"folder_page_size": 50}})


def _delete(client, token, rel):
    return client.post(f"/delete/home/{rel}", data={"_csrf": token})


def _row(app, **filters):
    with app.app_context():
        rows = get_db().execute("SELECT * FROM trash_items ORDER BY id").fetchall()
    return [r for r in rows if all(r[k] == v for k, v in filters.items())]


def _fake(app, like, count: int, prefix: str = "f") -> None:
    """``count`` filas más en la papelera del mismo sitio que ``like`` (sin archivos: la página solo lee la tabla)."""
    with app.app_context():
        conn = get_db()
        for i in range(count):
            uid, name = uuid.uuid4().hex, f"{prefix}{i:03d}.txt"
            repo.create(conn, uid=uid, root_key=like["root_key"], owner_id=like["owner_id"], owner=like["owner"],
                        location_uid=like["location_uid"], base=like["base"], rel=name, name=name, is_dir=False, size=10,
                        deleted_by="ana", deleted_by_id=like["deleted_by_id"], via="web", stored_rel=trash.shard_of(uid),
                        ext="TXT", name_fold=name)


def _age(path, hours: float = 2) -> None:
    """Que parezca dejado ahí hace ``hours`` horas (lo recién llegado a .sw-trash no se adopta: un borrado a medias)."""
    stamp = time.time() - hours * 3600
    for p in [path, *path.rglob("*")]:
        os.utime(p, (stamp, stamp))


def _place(app, like):
    with app.app_context():
        return repo.usage(get_db(), like["location_uid"], like["base"])


def test_new_items_are_spread_in_parts_of_the_trash_folder(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    _delete(client, token, "a.txt")
    [item] = _row(app)
    assert item["stored_rel"] == f"{item['uid'][:2]}/{item['uid']}" and item["name_fold"] == "a.txt" and item["ext"] == "TXT"
    assert (home / TRASH_DIR / item["uid"][:2] / item["uid"] / "a.txt").read_text() == "a"
    client.post(f"/trash/{item['uid']}/restore", data={"_csrf": token})
    assert (home / "a.txt").read_text() == "a" and not (home / TRASH_DIR / item["uid"][:2] / item["uid"]).exists()


def test_the_page_comes_in_parts_sorted_and_searched_in_the_database(app, logged, home):
    client, token = logged
    (home / "Informe Año.txt").write_text("x")
    _delete(client, token, "Informe Año.txt")
    [real] = _row(app)
    _fake(app, real, 59)
    page = client.get("/trash?view=list").get_data(as_text=True)
    assert len(ROWS.findall(page)) == 50 and "60 elementos" in page
    more = re.search(r'class="btn btn-small trash-more-btn" href="([^"]+)" data-rows-url="([^"]+)"', page)
    assert more and "quedan 10" in page and "offset=50" in more.group(2) and "fragment=rows" in more.group(2)
    rest = client.get(more.group(2).replace("&amp;", "&"))
    assert len(ROWS.findall(rest.get_data(as_text=True))) == 10 and "trash-more" not in rest.get_data(as_text=True)
    assert "X-StorageWeb-Next" not in rest.headers and "<html" not in rest.get_data(as_text=True)
    # Sin JavaScript, el enlace abre la página desde ahí
    assert len(ROWS.findall(client.get(more.group(1).replace("&amp;", "&")).get_data(as_text=True))) == 10
    # Buscar: en la base de datos, sin acentos ni mayúsculas
    assert ROWS.findall(client.get("/trash?q=f05").get_data(as_text=True)) == [f"f05{i}.txt" for i in range(9)]
    assert ROWS.findall(client.get("/trash?q=ANO").get_data(as_text=True)) == ["Informe Año.txt"]
    nothing = client.get("/trash?q=no-existe&fragment=rows").get_data(as_text=True)
    assert "Nada en la papelera se llama así" in nothing
    # Ordenar por tamaño, al revés: el de verdad (1 byte) el último
    assert ROWS.findall(client.get("/trash?sort=size&order=desc").get_data(as_text=True))[0] != "Informe Año.txt"
    # Explorador: igual, por trozos
    explorer = client.get("/trash?view=explorer").get_data(as_text=True)
    assert explorer.count('tabindex="0" data-uid=') == 50 and "trash-more-btn" in explorer


def test_the_list_is_filtered_by_when_it_was_deleted(app, logged, home):
    """El filtro de fechas de la lista: lo borrado hoy, en los últimos 7 o 30 días o entre dos fechas (incluidas);
    se suma al buscador, los chips de carpeta y «Mostrar más» lo conservan, y sin nada en esas fechas lo dice."""
    client, token = logged
    (home / "hoy.txt").write_text("x")
    _delete(client, token, "hoy.txt")
    [real] = _row(app)
    _fake(app, real, 3)
    ages = {"f000.txt": 4, "f001.txt": 20, "f002.txt": 60}
    with app.app_context():
        for name, days in ages.items():
            get_db().execute("UPDATE trash_items SET deleted_at = ? WHERE name = ?", (clock.iso_ago(days=days), name))
        get_db().commit()
        today = clock.local_today(settings())
    names = lambda url: sorted(ROWS.findall(client.get(url).get_data(as_text=True)))   # noqa: E731
    assert names("/trash?view=list") == ["f000.txt", "f001.txt", "f002.txt", "hoy.txt"]
    assert names("/trash?when=today") == ["hoy.txt"]
    assert names("/trash?when=7") == ["f000.txt", "hoy.txt"]
    assert names("/trash?when=30") == ["f000.txt", "f001.txt", "hoy.txt"]
    start, end = today - timedelta(days=60), today - timedelta(days=4)
    assert names(f"/trash?when=custom&from={start}&to={end}") == ["f000.txt", "f001.txt", "f002.txt"]
    assert names("/trash?when=30&q=f00") == ["f000.txt", "f001.txt"]
    page = client.get("/trash?when=7").get_data(as_text=True)
    assert '<option value="7" selected>' in page and 'name="from"' in page
    nothing = client.get(f"/trash?when=custom&from={today - timedelta(days=90)}&to={today - timedelta(days=80)}")
    assert "No se eliminó nada en esas fechas" in nothing.get_data(as_text=True)
    # El Explorador, igual (lo de la carpeta elegida)
    explorer = lambda url: sorted(re.findall(r'<tr tabindex="0" data-uid="[0-9a-f]+" data-path="" data-name="([^"]+)"',   # noqa: E731
                                             client.get(url).get_data(as_text=True)))
    assert explorer("/trash?view=explorer&when=7") == ["f000.txt", "hoy.txt"]
    assert explorer("/trash?view=explorer&when=30&q=f00") == ["f000.txt", "f001.txt"]
    assert "No se eliminó nada en esas fechas" in client.get(
        f"/trash?view=explorer&when=custom&from={today - timedelta(days=90)}&to={today - timedelta(days=80)}").get_data(as_text=True)
    # «Mostrar más» sigue con el mismo filtro
    _fake(app, real, 55, prefix="g")
    more = re.search(r'data-rows-url="([^"]+)"', client.get("/trash?when=7").get_data(as_text=True))
    assert more and "when=7" in more.group(1)


def test_totals_are_kept_without_reading_the_table(app, logged, home):
    """trash_usage (sus disparadores): cuántos y cuánto en cada sitio, al borrar, restaurar y
    eliminar."""
    client, token = logged
    for name in ("a.txt", "b.txt", "c.txt"):
        (home / name).write_text(name)
        _delete(client, token, name)
    a, b, _c = _row(app)
    assert (_place(app, a)["items"], _place(app, a)["size"]) == (3, 15)
    client.post(f"/trash/{a['uid']}/restore", data={"_csrf": token})
    client.post(f"/trash/{b['uid']}/purge", data={"_csrf": token})
    assert (_place(app, a)["items"], _place(app, a)["size"]) == (1, 5)
    page = client.get("/trash").get_data(as_text=True)
    assert "1 elemento · 5 B" in page


def test_empty_is_a_background_job_with_one_audit_entry(app, logged, home):
    client, token = logged
    (home / "a.txt").write_text("a")
    _delete(client, token, "a.txt")
    [real] = _row(app)
    _fake(app, real, 30)
    page = client.get("/trash").get_data(as_text=True)
    assert "data-job=" in page and "&#34;empty&#34;" in page                     # con JavaScript: su barra
    job = client.post("/jobs", json={"action": "empty"}, headers={"X-CSRF-Token": token}).get_json()
    assert job["action"] == "empty" and job["state"] == "done" and job["done"] == 31 and job["total"] == 31
    assert not _row(app, state="trash") and not (home / TRASH_DIR / real["stored_rel"]).exists()
    assert last_audit(app, "trash_emptied")["detail"] == "count=31" and last_audit(app, "trash_purged") is None
    # Sin JavaScript: el formulario también la empieza (aquí, de una vez) y avisa
    (home / "b.txt").write_text("b")
    _delete(client, token, "b.txt")
    resp = client.post("/trash/empty", data={"_csrf": token}, follow_redirects=True)
    assert "1 elemento eliminado para siempre" in resp.get_data(as_text=True) and not _row(app, state="trash")
    assert client.post("/jobs", json={"action": "empty"}, headers={"X-CSRF-Token": token}).status_code == 400


def test_big_folders_are_jobs_from_the_page(app, logged, home):
    client, token = logged
    (home / "carpeta").mkdir()
    (home / "suelto.txt").write_text("x")
    browse = client.get("/f/home/").get_data(as_text=True)
    folder_form = browse.split('/delete/home/carpeta"', 1)[1].split("</form>", 1)[0]
    file_form = browse.split('/delete/home/suelto.txt"', 1)[1].split("</form>", 1)[0]
    assert "data-job=" in folder_form and "&#34;delete&#34;" in folder_form and "data-job=" not in file_form
    _delete(client, token, "carpeta")
    listing = client.get("/trash").get_data(as_text=True)
    assert "&#34;purge&#34;" in listing


def test_a_big_folder_is_measured_later(app, logged, home, monkeypatch):
    """Al borrar, como mucho MEASURE_SECONDS midiendo: lo que falte lo termina la tarea trash_measure (mientras,
    «≥»)."""
    client, token = logged
    (home / "grande").mkdir()
    for i in range(3):
        (home / "grande" / f"{i}.bin").write_bytes(b"x" * 100)
    with monkeypatch.context() as m:
        m.setattr(quota, "measure", lambda backend, rel, seconds=0, max_entries=0: (100, False))
        _delete(client, token, "grande")
    [item] = _row(app)
    assert (item["size"], item["size_complete"]) == (100, 0) and _place(app, item)["partial_items"] == 1
    assert "≥ 100 B" in client.get("/trash").get_data(as_text=True)
    with app.app_context():
        assert trash.measure_pending(get_db(), settings()) == (1, 0)
    [item] = _row(app)
    assert (item["size"], item["size_complete"]) == (300, 1) and _place(app, item)["partial_items"] == 0
    assert "≥" not in client.get("/trash").get_data(as_text=True).split('id="trash-table"', 1)[1]


def test_the_check_goes_part_by_part_and_resumes(app, logged, home, monkeypatch):
    client, token = logged
    for name in ("a.txt", "b.txt"):
        (home / name).write_text(name)
        _delete(client, token, name)
    gone, kept = _row(app)
    import shutil
    shutil.rmtree(home / TRASH_DIR / gone["stored_rel"])
    late = "ff" + "0" * 30                          # en el último trozo
    (home / TRASH_DIR / "ff" / late).mkdir(parents=True)
    (home / TRASH_DIR / "ff" / late / "huerfano.txt").write_text("h")
    _age(home / TRASH_DIR / "ff" / late)
    # Una pasada que se corta enseguida: dice por dónde va y lo del final no se ha mirado aún
    calls = {"n": 0}
    real_late = trash._late

    def soon(deadline):
        calls["n"] += 1
        return deadline is not None and calls["n"] > 3
    with app.app_context():
        monkeypatch.setattr(trash_checking, "_late", soon)
        first = trash.check(get_db(), settings(), seconds=60)
        monkeypatch.setattr(trash_checking, "_late", real_late)
        assert first["cursor"] is not None and first["adopted"] == 0 and not _row(app, uid=late)
        second = trash.check(get_db(), settings(), start=tuple(first["cursor"]))
    assert second["cursor"] is None and second["adopted"] == 1
    adopted = _row(app, uid=late)[0]
    assert adopted["stored_rel"] == f"ff/{late}" and adopted["state"] == "trash"
    assert _row(app, uid=gone["uid"])[0]["purge_reason"] == "missing" and first["missing"] + second["missing"] == 1
    assert _row(app, uid=kept["uid"])[0]["state"] == "trash"
    # La tarea: una vuelta completa al día (la siguiente pasada no hace nada hasta entonces)
    with app.app_context():
        trash._check_task(get_db(), settings())
        from storageweb.core import maintenance
        progress = maintenance.state(get_db())[trash.CHECK_CURSOR_KEY]
        assert progress["cursor"] is None and progress["done"]
        other = "fe" + "1" * 30
        (home / TRASH_DIR / "fe" / other).mkdir(parents=True)
        (home / TRASH_DIR / "fe" / other / "x.txt").write_text("x")
        _age(home / TRASH_DIR / "fe" / other)
        trash._check_task(get_db(), settings())
        assert not _row(app, uid=other)
        maintenance.put_state(get_db(), trash.CHECK_CURSOR_KEY, {"cursor": None, "done": "2000-01-01T00:00:00+00:00"})
        trash._check_task(get_db(), settings())
    assert _row(app, uid=other)


def test_recent_finds_what_was_inside_a_deleted_folder(app, logged, home):
    """«Recientes» busca lo borrado en la ruta y en cada carpeta de encima, exactas (por el índice)."""
    client, token = logged
    (home / "Docs" / "2026").mkdir(parents=True)
    (home / "Docs" / "2026" / "a.txt").write_text("a")
    client.get("/download/home/Docs/2026/a.txt")
    _delete(client, token, "Docs")
    page = client.get("/recent").get_data(as_text=True)
    assert "En la papelera" in page
    with app.app_context():
        assert repo.covering(get_db(), "home", _row(app)[0]["owner_id"], "Docs/2026/a.txt")["name"] == "Docs"
        assert repo.covering(get_db(), "home", _row(app)[0]["owner_id"], "Docs-viejos/a.txt") is None


def test_recent_asks_the_trash_once_per_folder(app, logged, home, monkeypatch):
    """«Recientes» con muchos elementos: una consulta a la papelera para todos los de una carpeta (no una por
    elemento), con el último borrado de cada ruta (uno borrado dos veces: el de ahora)."""
    client, token = logged
    for i in range(12):
        (home / f"r{i:02d}.txt").write_text("r")
        client.get(f"/download/home/r{i:02d}.txt")
    for i in (1, 5):
        _delete(client, token, f"r{i:02d}.txt")
    (home / "r05.txt").write_text("otra vez")                     # borrado, creado de nuevo y borrado otra vez
    _delete(client, token, "r05.txt")
    calls = []
    real = repo.covering_many

    def counted(*args, **kwargs):
        calls.append(args[1])
        return real(*args, **kwargs)
    monkeypatch.setattr(repo, "covering_many", counted)
    page = visible(client.get("/recent").get_data(as_text=True))       # sin el catálogo de textos del JS
    assert calls == ["home"]
    assert page.count("En la papelera") == 2 and "r00.txt" in page and "r11.txt" in page
    newest = max((r for r in _row(app) if r["name"] == "r05.txt"), key=lambda r: r["id"])
    assert newest["uid"] in page                                       # Restaurar, el último borrado


def test_recent_comes_in_chunks(app, logged, home, monkeypatch):
    """«Recientes» sin páginas: trae un trozo (recent.RECENT_CHUNK de web/views) y lo siguiente al bajar."""
    from storageweb.web.views import recent as recent_view
    monkeypatch.setattr(recent_view, "RECENT_CHUNK", 5)
    client, _token = logged
    for i in range(8):
        (home / f"s{i}.txt").write_text("s")
        client.get(f"/download/home/s{i}.txt")
    page = client.get("/recent").get_data(as_text=True)
    assert sum(f"s{i}.txt" in page for i in range(8)) == 5 and "data-more-url=" in page


def test_recent_still_fills_up_when_many_were_deleted_for_good(app, logged, home):
    """Lo eliminado para siempre que aún quedaba apuntado (aquí, eliminado por debajo de StorageWeb: sin quitarlo de
    «Recientes») se quita al verlo y la página se vuelve a pedir: 35 abiertos y los 30 últimos eliminados dejan ver
    los 5 de antes a la primera (antes salía vacía)."""
    client, token = logged
    for i in range(35):
        (home / f"p{i:02d}.txt").write_text("p")
        client.get(f"/download/home/p{i:02d}.txt")
    with app.app_context():
        conn = get_db()
        for i in range(35):                                            # en orden: p34 lo último abierto
            conn.execute("UPDATE recent_items SET last_used_at = ? WHERE rel = ?", (f"2026-01-01T00:00:{i:02d}+00:00", f"p{i:02d}.txt"))
        conn.commit()
    for i in range(5, 35):
        _delete(client, token, f"p{i:02d}.txt")
    with app.app_context():
        conn = get_db()
        for row in _row(app, state="trash"):
            repo.mark_purged(conn, row["id"], "ana", "user")
    client.get("/f/home/")                                             # los avisos de los borrados, fuera
    page = client.get("/recent").get_data(as_text=True)
    assert all(f"p{i:02d}.txt" in page for i in range(5)) and "p05.txt" not in page and "p34.txt" not in page


def test_size_limit_works_by_batches_from_the_totals(app, logged, home, monkeypatch):
    """Lo que ocupa, de trash_usage; lo más antiguo se va por tandas (más de una: 100 por tanda)."""
    client, token = logged
    (home / "a.bin").write_bytes(b"x" * 10)
    _delete(client, token, "a.bin")
    [real] = _row(app)
    _fake(app, real, 120)                              # 10 B + 120 × 10 B = 1210 B
    update_settings(app, trash={"max_mb": 1, "max_percent": 0, "keep_days": 0})
    with app.app_context():
        conn = get_db()
        root = trash.place_root(conn, settings(), real)
        assert trash._enforce_size(conn, settings(), root) == 0                # 1210 B < 1 MB
        monkeypatch.setattr(trash_limits, "size_limit", lambda cfg, root: 500)
        assert trash._enforce_size(conn, settings(), root) == 71                # hasta quedar en 500 B
    assert _place(app, real)["size"] == 500 and _row(app, uid=real["uid"])[0]["purge_reason"] == "size"


@pytest.mark.parametrize("sort", sorted(repo.SORTS))
@pytest.mark.parametrize("descending", [False, True])
def test_pages_join_up_whatever_the_order(app, logged, home, sort, descending):
    """Carpetas y archivos se piden por separado (cada orden con su índice en los dos sentidos): los trozos, uno
    detrás de otro, son la lista entera en su orden, también cruzando de las carpetas a los archivos, y para quien no
    es administrador (su carpeta personal y lo que borró en una compartida)."""
    client, token = logged
    (home / "a.txt").write_text("a")
    _delete(client, token, "a.txt")
    [real] = _row(app)
    with app.app_context():
        conn = get_db()
        for i in range(37):
            uid, is_dir = uuid.uuid4().hex, i % 3 == 0
            name = f"{'D' if is_dir else 'f'}{(i * 7) % 37:02d}{'' if is_dir else '.' + 'abc'[i % 3]}"
            shared = i % 5 == 0
            repo.create(conn, uid=uid, root_key="equipo" if shared else "home", owner_id=None if shared else real["owner_id"],
                        owner=None if shared else "ana", location_uid="", base="/otra" if shared else real["base"],
                        rel=f"x{i % 4}/{name}", name=name, is_dir=is_dir, size=(i * 13) % 11,
                        deleted_by=("ana", "luis")[i % 2], deleted_by_id=real["deleted_by_id"], via="web",
                        deleted_at=f"2026-11-{1 + i % 9:02d}T00:00:00+00:00", stored_rel=trash.shard_of(uid),
                        ext=trash.kind_of(name, is_dir), name_fold=name.lower())
        rows = conn.execute("SELECT * FROM trash_items WHERE state = 'trash'").fetchall()
        cols = repo.SORTS[sort]

        def reference(keep):
            chosen = [r for r in rows if keep(r)]
            out = []
            for is_dir in (1, 0):
                part = [r for r in chosen if r["is_dir"] == is_dir]
                out += sorted(part, key=lambda r: tuple(r[c] if r[c] is not None else "" for c in cols) + (r["id"],),
                              reverse=descending)
            return [r["id"] for r in out]

        user = repo.Scope(user_id=real["deleted_by_id"], include_home=True, shares=("equipo",))
        for scope, keep in ((repo.Scope(everyone=True), lambda r: True),
                            (repo.Scope(everyone=True, root_key="home", owner_id=real["owner_id"]),
                             lambda r: r["root_key"] == "home"),
                            (user, lambda r: True)):
            pages = [repo.page(conn, scope, sort=sort, descending=descending, limit=7, offset=o) for o in range(0, 49, 7)]
            assert [r["id"] for p in pages for r in p] == reference(keep), scope


def test_the_check_does_not_lose_what_is_being_deleted(app, logged, home, monkeypatch):
    """Lo que pasa a la vez que la comprobación: un borrado que termina entre leer las filas y listar no sale como
    desaparecido; lo recién llegado sin fila (S3: copiando) no se adopta; y lo que se dio por desaparecido y vuelve
    a estar se recupera, nunca se borra."""
    client, token = logged
    (home / "a.txt").write_text("a")
    _delete(client, token, "a.txt")
    [row] = _row(app)
    # Un borrado a medias: su carpeta ya está en .sw-trash, la fila aún no
    half = "ab" + "2" * 30
    (home / TRASH_DIR / "ab" / half).mkdir(parents=True)
    (home / TRASH_DIR / "ab" / half / "copiando.bin").write_text("x")
    with app.app_context():
        found = trash.check(get_db(), settings())
    assert found["adopted"] == 0 and found["missing"] == 0 and not _row(app, uid=half)
    # Se dio por desaparecido (p. ej. un disco que no respondía) y vuelve a estar: vuelve a la papelera
    with app.app_context():
        repo.mark_purged(get_db(), row["id"], "system", "missing")
        found = trash.check(get_db(), settings())
    assert found["adopted"] == 1 and found["leftover"] == 0
    assert _row(app, uid=row["uid"])[0]["state"] == "trash" and (home / TRASH_DIR / row["stored_rel"] / "a.txt").exists()
    # Una fila que aparece entre leer las filas y listar (un borrado que acaba justo entonces) no sale «missing»
    (home / "b.txt").write_text("b")
    real = repo.uid_range

    def racing(conn, location, base, prefix):
        rows = real(conn, location, base, prefix)
        if prefix == "00":                            # termina en medio de la pasada, en este mismo trozo
            with monkeypatch.context() as m:
                m.setattr(uuid, "uuid4", lambda: uuid.UUID("00" + "3" * 30))
                _delete(client, token, "b.txt")
        return rows
    monkeypatch.setattr(repo, "uid_range", racing)
    with app.app_context():
        found = trash.check(get_db(), settings())
    assert found["missing"] == 0 and _row(app, name="b.txt")[0]["state"] == "trash"
    assert _row(app, name="b.txt")[0]["uid"].startswith("00")


def test_emptying_rereads_what_the_person_sees_each_batch(app, logged, home):
    """Vaciar vuelve a leer la cuenta antes de cada tanda: si a mitad ya no puede, para ahí."""
    client, token = logged
    (home / "a.txt").write_text("a")
    _delete(client, token, "a.txt")
    [real] = _row(app)
    _fake(app, real, trash.LISTING_BATCH + 10)
    with app.app_context():
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = 'ana'").fetchone()
        answers = iter([user])
        got = list(trash.each_visible(conn, settings(), lambda: next(answers, None)))
    assert len(got) == trash.LISTING_BATCH                       # la segunda tanda ya no


def test_others_deletions_in_a_share_are_not_shown_as_a_percent(make_app, tmp_path):
    from tests.helpers import signed_in
    (tmp_path / "compartida").mkdir()
    app = make_app({"permissions": {"user": {"view_trash": True}}, "trash": {"max_mb": 1},
                    "storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(tmp_path / "compartida"),
                                            "users": ["*"]}]}})
    client, token = signed_in(app, "ana")
    (tmp_path / "compartida" / "a.txt").write_text("a")
    client.post("/delete/equipo/a.txt", data={"_csrf": token})
    with app.app_context():
        ana = get_db().execute("SELECT * FROM users WHERE username = 'ana'").fetchone()
        mine = trash.folders(get_db(), settings(), ana)
    assert [(f["root_key"], f["percent"]) for f in mine] == [(S("equipo"), None)]
    admin, _t = signed_in(app, "root", role="admin")
    with app.app_context():
        root = get_db().execute("SELECT * FROM users WHERE username = 'root'").fetchone()
        assert trash.folders(get_db(), settings(), root)[0]["percent"] == 0


def test_odd_arguments_do_not_break_the_page(app, logged, home):
    client, token = logged
    (home / "d").mkdir()
    _delete(client, token, "d")
    [row] = _row(app)
    for url in ("/trash?offset=99999999999999999999999999", "/trash?q=" + "x" * 60000,
                f"/trash/{row['uid']}?uid=otro&_scheme=gopher&endpoint=x&_external=1",
                "/trash?view=explorer&offset=-5&_anchor=x"):
        assert client.get(url).status_code == 200, url[:60]


def test_download_from_the_trash_without_restoring(app, logged, home):
    """Un archivo, tal cual; una carpeta (o algo de dentro), en ZIP; queda en la auditoría y nada sale de la papelera.
    Solo quien lo ve en la papelera."""
    import io
    import zipfile
    client, token = logged
    (home / "informe.txt").write_text("hola")
    (home / "Repo" / "src").mkdir(parents=True)
    (home / "Repo" / "src" / "a.py").write_text("print(1)")
    _delete(client, token, "informe.txt")
    _delete(client, token, "Repo")
    informe, repo_row = _row(app, name="informe.txt")[0], _row(app, name="Repo")[0]
    resp = client.get(f"/trash/{informe['uid']}/download")
    assert resp.status_code == 200 and resp.data == b"hola" and "attachment" in resp.headers["Content-Disposition"]
    resp = client.get(f"/trash/{repo_row['uid']}/download")
    names = zipfile.ZipFile(io.BytesIO(resp.data)).namelist()
    assert resp.status_code == 200 and "Repo/src/a.py" in names and not any(".sw-trash" in n for n in names)
    assert client.get(f"/trash/{repo_row['uid']}/download?path=src/a.py").data == b"print(1)"
    assert client.get(f"/trash/{repo_row['uid']}/download?path=../../x").status_code == 404
    assert last_audit(app, "download")["detail"] == "mode=trash"
    assert _row(app, uid=informe["uid"])[0]["state"] == "trash"          # sigue en la papelera
    from tests.helpers import signed_in
    other, _t = signed_in(app, "luis")
    assert other.get(f"/trash/{informe['uid']}/download").status_code in (403, 404)
