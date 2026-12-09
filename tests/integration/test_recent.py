"""«Recientes» (core/recent.py, tabla ``recent``, files.recent): qué se apunta, buscar, páginas, quitar y limpiar,
seguir lo que se renombra, mueve o elimina, «Ir» a la carpeta y lo que trae la migración de la auditoría."""
from __future__ import annotations

import io
import re
import sqlite3

import pytest

from storageweb.db.connection import available_migrations
from storageweb.web.context import get_db
from tests.helpers import api_token, basic_auth, get_csrf, last_audit, login, signed_in, update_settings

SHARE = "equipo"


@pytest.fixture
def app(make_app, tmp_path):
    (tmp_path / "compartida").mkdir()
    return make_app({"permissions": {"user": {"trash": True, "edit": True}},
                     "storage": {"shares": [{"name": SHARE, "label": "Equipo", "path": str(tmp_path / "compartida"),
                                             "users": ["*"]}]}})


@pytest.fixture
def home(tmp_path):
    return tmp_path / "data" / "homes" / "ana"


@pytest.fixture
def shared(tmp_path):
    return tmp_path / "compartida"


def _rows(app, user="ana"):
    with app.app_context():
        return get_db().execute("""SELECT r.root, r.rel, r.action FROM recent r JOIN users u ON u.id = r.user_id
                                   WHERE u.username = ? ORDER BY r.ts DESC, r.rel""", (user,)).fetchall()


def _names(page: str) -> list[str]:
    """Los nombres de las filas de «Recientes» (li.recent-row: Por días, Por carpeta, el día del Calendario), en orden."""
    return re.findall(r'<li class="recent-row[^"]*">.*?<span class="recent-name">\s*(?:<a [^>]*>|<span>)([^<]+)<', page,
                      re.S)


def test_what_is_noted_and_what_is_not(app, logged, home):
    """Abrir en el visor, descargar, subir y editar desde la web, sí; un ZIP, un token (VS Code) o la unidad de red,
    no."""
    client, token = logged
    home.mkdir(parents=True, exist_ok=True)
    for name in ("visto.txt", "bajado.txt", "editado.txt", "token.txt", "dav.txt"):
        (home / name).write_text("x\n", encoding="utf-8")
    (home / "Carpeta").mkdir()
    client.get("/view/home/visto.txt")
    client.get("/download/home/bajado.txt")
    client.post("/upload/home/", data={"_csrf": token, "files": (io.BytesIO(b"s"), "subido.txt")},
                content_type="multipart/form-data")
    page = client.get("/edit/home/editado.txt").get_data(as_text=True)
    version = re.search(r'name="version" value="([^"]+)"', page).group(1)
    client.post("/edit/home/editado.txt", data={"_csrf": token, "text": "y\n", "version": version})
    client.get("/zip/home/Carpeta")
    plain = api_token(app, "ana")
    app.test_client().get("/download/home/token.txt", headers={"Authorization": f"Bearer {plain}"})
    app.test_client().get("/dav/home/dav.txt", headers=basic_auth("ana", plain))
    got = {r["rel"]: r["action"] for r in _rows(app)}
    assert got == {"visto.txt": "download", "bajado.txt": "download", "subido.txt": "upload",
                   "editado.txt": "edit"}


def test_search_chunks_remove_and_clear(app, logged, home, monkeypatch):
    """Sin páginas: la página trae el primer trozo y «Mostrar más» la dirección del siguiente (?part=1&offset=N), que
    trae solo sus grupos y, si queda algo, el suyo; buscar, quitar uno y limpiar."""
    from storageweb.web.views import recent as recent_view
    monkeypatch.setattr(recent_view, "RECENT_CHUNK", 5)
    client, token = logged
    home.mkdir(parents=True, exist_ok=True)
    (home / "Informes").mkdir()
    for i in range(12):
        (home / f"nota{i:02d}.txt").write_text("n")
        client.get(f"/download/home/nota{i:02d}.txt")
    (home / "Informes" / "Año fiscal.pdf").write_bytes(b"%PDF")
    client.get("/download/home/Informes/Año fiscal.pdf")
    page = client.get("/recent").get_data(as_text=True)
    assert len(_names(page)) == 5 and 'class="pager' not in page and "data-more-list" in page
    seen, more = _names(page), re.search(r'data-more="([^"]+)"', page).group(1).replace("&amp;", "&")
    while more:
        chunk = client.get(more).get_data(as_text=True)
        assert "<html" not in chunk and "data-more-group" in chunk                   # solo el trozo
        seen += _names(chunk)
        found = re.search(r'data-more="([^"]+)"', chunk)
        more = found.group(1).replace("&amp;", "&") if found else ""
    assert len(seen) == 13 and len(set(seen)) == 13                                  # todos, una vez
    # Buscar: sin acentos ni mayúsculas, en el nombre y en la carpeta
    assert _names(client.get("/recent?q=ANO").get_data(as_text=True)) == ["Año fiscal.pdf"]
    assert _names(client.get("/recent?q=informes").get_data(as_text=True)) == ["Año fiscal.pdf"]
    assert "Nada en Recientes coincide con «zzz»" in client.get("/recent?q=zzz").get_data(as_text=True)
    # Quitar uno: solo de la lista (el archivo sigue ahí)
    client.post("/recent/remove", data={"_csrf": token, "root": "home", "path": "nota03.txt"})
    assert "nota03.txt" not in {r["rel"] for r in _rows(app)} and (home / "nota03.txt").exists()
    assert last_audit(app, "recent_removed")["target"] == "home:/nota03.txt"
    # Limpiar: la lista en blanco, los archivos y la auditoría como estaban
    client.post("/recent/clear", data={"_csrf": token})
    assert _rows(app) == [] and last_audit(app, "recent_cleared")["detail"] == "12"
    assert last_audit(app, "download") is not None
    assert "Todavía no hay nada reciente" in client.get("/recent").get_data(as_text=True)


def test_each_person_sees_only_theirs(app, logged, home, shared):
    client, token = logged
    (shared / "comun.txt").write_text("c")
    client.get(f"/download/{SHARE}/comun.txt")
    other = app.test_client()
    signed_in(app, "luis", client=other)
    assert "comun.txt" not in other.get("/recent").get_data(as_text=True)
    other.get(f"/download/{SHARE}/comun.txt")
    other_token = get_csrf(other, "/recent")
    other.post("/recent/clear", data={"_csrf": other_token})
    assert [r["rel"] for r in _rows(app, "ana")] == ["comun.txt"]           # limpiar la suya no toca la de ana


def test_follows_renames_moves_and_deletions(app, logged, home, shared):
    """Renombrar o mover lo arrastra (en una compartida, el de todos); a la papelera, en gris; eliminado para
    siempre, fuera."""
    client, token = logged
    home.mkdir(parents=True, exist_ok=True)
    (home / "Docs").mkdir()
    (home / "Docs" / "a.txt").write_text("a")
    (home / "b.txt").write_text("b")
    (shared / "c.txt").write_text("c")
    for path in ("home/Docs/a.txt", "home/b.txt", f"{SHARE}/c.txt"):
        client.get(f"/download/{path}")
    other = app.test_client()
    signed_in(app, "luis", client=other)
    other.get(f"/download/{SHARE}/c.txt")
    client.post("/rename/home/Docs", data={"_csrf": token, "name": "Papeles"})
    client.post(f"/rename/{SHARE}/c.txt", data={"_csrf": token, "name": "c2.txt"})
    assert {(r["root"], r["rel"]) for r in _rows(app)} == {("home", "Papeles/a.txt"), ("home", "b.txt"),
                                                            (SHARE, "c2.txt")}
    assert [r["rel"] for r in _rows(app, "luis")] == ["c2.txt"]
    # A la papelera: sigue, en gris y con Restaurar; eliminado para siempre: fuera de la tabla
    client.post("/delete/home/b.txt", data={"_csrf": token})
    page = client.get("/recent").get_data(as_text=True)
    assert "En la papelera" in page and "b.txt" in page
    with app.app_context():
        uid = get_db().execute("SELECT uid FROM trash WHERE name = 'b.txt'").fetchone()["uid"]
    client.post(f"/trash/{uid}/purge", data={"_csrf": token})
    assert "b.txt" not in {r["rel"] for r in _rows(app)}
    client.post("/delete/home/Papeles", data={"_csrf": token, "forever": "1"})
    assert {r["rel"] for r in _rows(app)} == {"c2.txt"}


def test_go_marks_the_file_in_its_folder(app, logged, home):
    """«Ir»: la carpeta con el archivo marcado; en una carpeta grande, aunque no esté en el primer trozo."""
    client, token = logged
    home.mkdir(parents=True, exist_ok=True)
    big = home / "Grande"
    big.mkdir()
    for i in range(200):
        (big / f"f{i:03d}.txt").write_text("x")
    client.get("/download/home/Grande/f110.txt")
    page = client.get("/recent").get_data(as_text=True)
    go = re.search(r'href="(/f/home/Grande[^"]*focus=f110\.txt)"', page).group(1).replace("&amp;", "&")
    for mode, check in (("scroll", lambda p: p.count('class="file-row') == 150),     # hasta su trozo
                        ("pages", lambda p: "Página 3 de 4" in p),                     # su página
                        ("search", lambda p: p.count('class="file-row') == 1)):        # filtrado
        update_settings(app, storage={"page_size": 50, "listing_mode": mode})
        browse = client.get(go).get_data(as_text=True)
        assert 'class="file-row is-focus" data-name="f110.txt"' in browse, mode
        assert check(browse), mode


def test_migration_brings_what_the_audit_had(tmp_path):
    """La 012 rellena «Recientes» con lo que enseñaba antes (de la auditoría): la última vez de cada archivo, sin la
    unidad de red, los tokens, los ZIP ni lo descargado de la papelera."""
    conn = sqlite3.connect(tmp_path / "m.db")
    conn.row_factory = sqlite3.Row
    for version, path in available_migrations():
        if version == 12:
            break
        conn.executescript(path.read_text(encoding="utf-8"))
    conn.execute("INSERT INTO users (uid, username, source, role, created_at) "
                 "VALUES ('u1', 'ana', 'local', 'user', '2026-01-01T00:00:00+00:00')")
    rows = [("2026-01-01T10:00:00+00:00", "download", "home:/Año.txt", None),
            ("2026-01-02T10:00:00+00:00", "edit", "home:/Año.txt", "12"),
            ("2026-01-03T10:00:00+00:00", "download", "home:/dav.txt", "webdav"),
            ("2026-01-03T10:00:00+00:00", "download", "home:/token.txt", "token=1"),
            ("2026-01-03T10:00:00+00:00", "download", "home:/Carpeta", "zip"),
            ("2026-01-03T10:00:00+00:00", "login", None, None)]
    for ts, action, target, detail in rows:
        conn.execute("INSERT INTO audit_log (ts, username, action, target, detail) VALUES (?, 'ana', ?, ?, ?)",
                     (ts, action, target, detail))
    conn.commit()
    conn.executescript(available_migrations()[11][1].read_text(encoding="utf-8"))
    got = [tuple(r) for r in conn.execute("SELECT root, rel, fold, action, ts FROM recent")]
    assert got == [("home", "Año.txt", "año.txt", "edit", "2026-01-02T10:00:00+00:00")]


def test_migration_013_drops_what_was_deleted_for_good(tmp_path):
    """La 013 quita lo que la 012 trajo y ya estaba eliminado para siempre (el archivo o una carpeta que lo tenía,
    después de abrirlo); lo abierto de nuevo después, lo que sigue en la papelera y lo de otras personas, no."""
    conn = sqlite3.connect(tmp_path / "m.db")
    conn.row_factory = sqlite3.Row
    for version, path in available_migrations():
        if version == 13:
            break
        conn.executescript(path.read_text(encoding="utf-8"))
    for uid, name in (("u1", "ana"), ("u2", "luis")):
        conn.execute("INSERT INTO users (uid, username, source, role, created_at) VALUES (?, ?, 'local', 'user', ?)",
                     (uid, name, "2026-01-01T00:00:00+00:00"))
    ana, luis = (r["id"] for r in conn.execute("SELECT id FROM users ORDER BY username"))
    t1, t2, t3 = "2026-01-01T10:00:00+00:00", "2026-01-02T10:00:00+00:00", "2026-01-03T10:00:00+00:00"
    for user, root, rel, ts in ((ana, "home", "solo.txt", t1), (ana, "home", "Carpeta/dentro.txt", t1),
                                (ana, "home", "Carpeta-vieja/x.txt", t1), (ana, "home", "otra-vez.txt", t3),
                                (ana, "home", "en-papelera.txt", t1), (luis, "home", "solo.txt", t1),
                                (ana, "equipo", "comun.txt", t1)):
        conn.execute("INSERT INTO recent (user_id, root, rel, fold, action, ts) VALUES (?, ?, ?, ?, 'download', ?)",
                     (user, root, rel, rel.lower(), ts))
    for i, (root, owner, rel, state) in enumerate((("home", ana, "solo.txt", "purged"),
                                                   ("home", ana, "Carpeta", "purged"),
                                                   ("home", ana, "otra-vez.txt", "purged"),
                                                   ("home", ana, "en-papelera.txt", "trash"),
                                                   ("equipo", None, "comun.txt", "purged"))):
        conn.execute("""INSERT INTO trash (uid, root, owner_id, base, rel, name, deleted_at, state)
                        VALUES (?, ?, ?, '/b', ?, ?, ?, ?)""", (f"{i:032x}", root, owner, rel, rel, t2, state))
    conn.commit()
    conn.executescript(available_migrations()[12][1].read_text(encoding="utf-8"))
    left = {(r["user_id"], r["root"], r["rel"]) for r in conn.execute("SELECT * FROM recent")}
    assert left == {(ana, "home", "Carpeta-vieja/x.txt"), (ana, "home", "otra-vez.txt"),
                    (ana, "home", "en-papelera.txt"), (luis, "home", "solo.txt")}


def _noted(app, rel, action, days_ago=0, user="ana", root="home"):
    """Apunta ``rel`` en los Recientes de ``user`` como hecho hace ``days_ago`` días (a mediodía UTC)."""
    from datetime import timedelta
    from storageweb.clock import utcnow
    from storageweb.core import people, recent as recent_core
    when = (utcnow() - timedelta(days=days_ago)).replace(hour=12, minute=0, second=0, microsecond=0)
    with app.app_context():
        conn = get_db()
        person = people.get_by_username(conn, user)
        recent_core.note(conn, person, root, rel, action)
        conn.execute("UPDATE recent SET ts = ? WHERE user_id = ? AND root = ? AND rel = ?",
                     (when.isoformat(), person["id"], root, rel))
        conn.commit()
    return when.date()


def test_four_views_with_their_switch_and_the_filter(app, logged, home):
    """Por días (Hoy, Ayer…), por carpeta, en frases y el calendario: el selector las cambia y se recuerda la última;
    el filtro por acción, con cuántos hay de cada una, vale en todas."""
    client, _csrf = logged
    (home / "sub").mkdir(parents=True, exist_ok=True)
    for name in ("abierto.txt", "subido.txt", "sub/editado.txt"):
        (home / name).write_text("x", encoding="utf-8")
    _noted(app, "abierto.txt", "download")
    _noted(app, "subido.txt", "upload", days_ago=1)
    _noted(app, "sub/editado.txt", "edit", days_ago=1)

    page = client.get("/recent?view=days").get_data(as_text=True)
    assert 'aria-current="page"><svg class="icon icon-sm" aria-hidden="true"><use href="#i-list"></use></svg>Por días' in page
    assert ">Hoy</h2>" in page and ">Ayer</h2>" in page
    names = _names(page)
    assert names[0] == "abierto.txt" and sorted(names[1:]) == ["editado.txt", "subido.txt"]   # hoy, luego los de ayer
    # Los filtros dicen cuántos hay; uno deja solo lo suyo (en esta vista y en las demás)
    assert re.findall(r'class="filter-chip-n">(\d+)<', page) == ["3", "1", "1", "0", "1"]          # todos, abiertos, subidos, copiados, editados
    assert _names(client.get("/recent?what=upload").get_data(as_text=True)) == ["subido.txt"]

    page = client.get("/recent?view=folders").get_data(as_text=True)
    assert page.count('class="recent-group recent-folder"') == 2 and "Abrir la carpeta" in page
    page = client.get("/recent").get_data(as_text=True)                                       # se recuerda
    assert re.search(r'class="segment active"[^>]*aria-current="page"><svg[^>]*><use href="#i-folder">', page)

    page = client.get("/recent?view=story").get_data(as_text=True)
    assert "Abriste o descargaste" in page and "Subiste" in page and "Editaste" in page and "recent-story" in page


def test_calendar_month_and_day(app, logged, home):
    """El calendario: el mes con cuántos hubo cada día y, al lado, lo del día elegido (de serie, hoy); se va a otro mes
    y a otro día; no hay «mes siguiente» si sería el futuro."""
    from datetime import timedelta
    client, _csrf = logged
    home.mkdir(parents=True, exist_ok=True)
    for name in ("hoy.txt", "antes.txt"):
        (home / name).write_text("x", encoding="utf-8")
    today = _noted(app, "hoy.txt", "download")
    before = _noted(app, "antes.txt", "upload", days_ago=40)

    page = client.get("/recent?view=calendar").get_data(as_text=True)
    assert 'class="recent-calendar"' in page and _names(page) == ["hoy.txt"]
    assert f'day={today.isoformat()}' in page and 'aria-current="date"' in page
    assert "is-disabled" in page                                         # el mes siguiente sería el futuro
    month = before.isoformat()[:7]
    page = client.get(f"/recent?view=calendar&month={month}&day={before.isoformat()}").get_data(as_text=True)
    assert _names(page) == ["antes.txt"] and "1 archivo este mes" in page
    # Un día sin nada lo dice
    empty = (before.replace(day=1) + timedelta(days=(before.day % 27) + 1)).isoformat()
    if empty != before.isoformat():
        page = client.get(f"/recent?view=calendar&month={month}&day={empty}").get_data(as_text=True)
        assert "Ese día no usaste nada desde la web." in page


def test_dates_filter(app, logged, home):
    """El filtro de fechas: hoy, los últimos 7 o 30 días, o entre dos fechas (las dos incluidas); también cambia los
    números del filtro por acción. En el calendario no sale: ya es elegir fechas."""
    client, _csrf = logged
    home.mkdir(parents=True, exist_ok=True)
    for name in ("hoy.txt", "semana.txt", "mes.txt", "viejo.txt"):
        (home / name).write_text("x", encoding="utf-8")
    _noted(app, "hoy.txt", "download")
    week = _noted(app, "semana.txt", "download", days_ago=4)
    _noted(app, "mes.txt", "upload", days_ago=20)
    old = _noted(app, "viejo.txt", "download", days_ago=60)
    names = lambda url: sorted(_names(client.get(url).get_data(as_text=True)))   # noqa: E731
    assert names("/recent?view=days") == ["hoy.txt", "mes.txt", "semana.txt", "viejo.txt"]
    assert names("/recent?when=today") == ["hoy.txt"]
    assert names("/recent?when=7") == ["hoy.txt", "semana.txt"]
    assert names("/recent?when=30") == ["hoy.txt", "mes.txt", "semana.txt"]
    assert names(f"/recent?when=custom&from={old.isoformat()}&to={week.isoformat()}") == ["mes.txt", "semana.txt", "viejo.txt"]
    page = client.get("/recent?when=7").get_data(as_text=True)
    assert re.findall(r'class="filter-chip-n">(\d+)<', page) == ["2", "2", "0", "0", "0"]
    assert 'name="when"' not in client.get("/recent?view=calendar").get_data(as_text=True)
