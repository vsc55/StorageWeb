"""Seguridad → Integridad (core/integrity.py, core/finder/integrity.py, web/views/settings/integrity.py): lo cambiado
fuera de StorageWeb es un caso y queda bloqueado (salvo para un administrador) hasta «Es correcto»; lo que escribe
StorageWeb no; las exclusiones; la tarea *Verificar la integridad* encuentra lo que no coincide con su huella aunque el
tamaño y la fecha sí; el aviso de cambio masivo y su «solo lectura»; la página con sus pestañas."""
from __future__ import annotations

import json
import os
import re

import pytest

from tests.helpers import S, api_token, basic_auth, last_audit, signed_in, visible


DOC = b"informe original\n" * 20


@pytest.fixture
def setup(make_app, tmp_path):
    from storageweb.core import integrity
    integrity._REFUSED.clear()                 # los intentos ya apuntados (en memoria) de otra prueba
    shared = tmp_path / "equipo"
    (shared / "informes").mkdir(parents=True)
    (shared / "informes" / "doc.txt").write_bytes(DOC)
    (shared / "otro.txt").write_bytes(b"otro")
    app = make_app({"storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]}]}, "finder": {"engine": "index", "hash_min_mb": 0},
                    "integrity": {"mass_files": 10}})
    ana, ana_token = signed_in(app, "ana", csrf_url="/f/equipo/")
    admin, admin_token = signed_in(app, "jefa", role="admin", csrf_url="/admin/settings/integrity")
    _run(app, "finder_index")
    return app, shared, ana, ana_token, admin, admin_token


def _run(app, task_name):
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    with app.test_request_context():
        run = maintenance.Run(task_name, by_hand=True)
        maintenance.run_task(get_db(), settings(), maintenance.find_task(task_name), run)
        return {f["key"]: f["value"] for f in run.figures}


def _events(app, state="open"):
    from storageweb.core import integrity
    from storageweb.web.context import get_db
    with app.app_context():
        return integrity.page(get_db(), state=state)


def _change_outside(path, data):
    path.write_bytes(data)
    stat = path.stat()
    os.utime(path, (stat.st_atime, stat.st_mtime + 5))      # otra fecha, aunque el disco redondee


def test_a_change_outside_is_a_case_and_blocks_the_file(setup):
    app, shared, ana, _t, admin, admin_token = setup
    _change_outside(shared / "informes" / "doc.txt", DOC + b"cambiado fuera\n")
    _run(app, "finder_index")
    events = _events(app)
    assert [(e["kind"], e["rel"]) for e in events] == [("modified", "informes/doc.txt")]
    assert events[0]["before_size"] == len(DOC) and events[0]["after_size"] == len(DOC) + 15
    assert last_audit(app, "integrity_changed")["target"] == "equipo:/informes/doc.txt"

    resp = ana.get("/download/equipo/informes/doc.txt")
    assert resp.status_code == 423 and resp.headers["X-StorageWeb-Reason"] == "integrity_blocked"
    assert ana.get("/download/equipo/otro.txt").status_code == 200          # lo demás, como siempre
    assert ana.get("/zip/equipo/informes").status_code == 423                # una carpeta que lo lleva dentro
    assert "mark-blocked" in ana.get("/f/equipo/informes").get_data(as_text=True)
    token = api_token(app, "ana")
    assert ana.application.test_client().get("/dav/equipo/informes/doc.txt",
                                             headers=basic_auth("ana", token)).status_code == 423
    assert admin.get("/download/equipo/informes/doc.txt").status_code == 423   # cuarentena: también el administrador
    page = admin.get("/view/equipo/informes/doc.txt")
    assert page.status_code == 423
    assert "Este archivo está en cuarentena" in visible(page.get_data(as_text=True))       # su página, en castellano
    resp = admin.post("/links", data={"_csrf": admin_token, "address": "equipo", "path": "informes/doc.txt"})
    assert resp.status_code == 423
    html = ana.get("/f/equipo/informes").get_data(as_text=True)
    row = html[html.index('data-name="doc.txt"') - 200:html.index('data-name="doc.txt"') + 900]
    assert 'data-blocked="1"' in row and 'data-download-url=""' in row and 'data-view-url=""' in row and "draggable" not in row

    resp = admin.post("/admin/settings/integrity/accept", data={"_csrf": admin_token, "event_id": events[0]["id"]},
                      headers={"Accept": "application/json"})
    assert resp.status_code == 200
    assert _events(app) == [] and _events(app, "closed")[0]["closed_by"] == "jefa"
    assert last_audit(app, "integrity_accepted")["detail"] == "kind=modified"
    assert ana.get("/download/equipo/informes/doc.txt").status_code == 200


def test_blocked_files_cannot_be_touched(setup):
    app, shared, ana, ana_token, _admin, _admin_token = setup
    _change_outside(shared / "informes" / "doc.txt", b"otro contenido")
    _run(app, "finder_index")
    for url, data in (("/rename/equipo/informes/doc.txt", {"new_name": "nuevo.txt"}),
                      ("/delete/equipo/informes/doc.txt", {})):
        resp = ana.post(url, data={"_csrf": ana_token, **data}, headers={"Accept": "application/json"})
        assert resp.status_code == 423, url
    resp = ana.post("/transfer", json={"op": "copy", "items": [{"address": "equipo", "path": "informes/doc.txt"}],
                                       "dest_address": "home", "dest": ""},
                    headers={"X-CSRF-Token": ana_token, "Accept": "application/json"})
    assert resp.status_code in (400, 409, 423)
    assert (shared / "informes" / "doc.txt").read_bytes() == b"otro contenido"
    # El visor y lo que carga aparte, y el editor: nada lo abre, tampoco un administrador (con todos los permisos)
    admin, admin_token = _admin, _admin_token
    for url in ("/view/equipo/informes/doc.txt", "/view/equipo/informes/doc.txt?fragment=text&from_byte=0",
                "/view/equipo/informes/doc.txt?read_only=1&next=/search/duplicates", "/inline/equipo/informes/doc.txt",
                "/thumb/equipo/informes/doc.txt", "/edit/equipo/informes/doc.txt",
                "/download/equipo/informes/doc.txt"):
        assert admin.get(url).status_code == 423, url
    resp = admin.post("/edit/equipo/informes/doc.txt", data={"_csrf": admin_token, "text": "pisado", "version": "x"})
    assert resp.status_code == 423
    assert (shared / "informes" / "doc.txt").read_bytes() == b"otro contenido"
    # Buscar: la fila con el candado, sin enlace ni trozo del contenido; su panel no lo lee; sus copias e historia,
    # nada (solo para quien puede analizarlo)
    page = ana.get("/search?q=contenido:otro&wait=1").get_data(as_text=True)
    row = re.search(r'<tr class="finder-row"[^>]*data-path="informes/doc.txt">.*?</tr>', page, re.S).group(0)
    assert 'data-blocked="1"' in row and "mark-blocked" in row and "/view/" not in row and "/thumb/" not in row
    assert "finder-snippet" not in row                                         # ni el trozo que coincide
    peek = ana.get("/search/peek?address=equipo&path=informes/doc.txt&q=contenido:otro").get_data(as_text=True)
    assert "Bloqueado por Integridad" in peek and "otro contenido" not in peek and "/download/" not in peek
    assert ana.get("/search/about?address=equipo&path=informes/doc.txt").get_data(as_text=True) == ""


def test_what_storageweb_writes_is_not_a_case(setup):
    app, _shared, _ana, _t, _admin, _admin_token = setup
    token = api_token(app, "ana")
    client = app.test_client()
    resp = client.put("/dav/equipo/informes/doc.txt", data=b"escrito por la unidad de red",
                      headers=basic_auth("ana", token))
    assert resp.status_code in (200, 204)
    _run(app, "finder_index")
    assert _events(app) == []


def test_excluded_paths_are_not_watched(setup):
    from tests.helpers import update_settings
    app, shared, ana, _t, _admin, _admin_token = setup
    update_settings(app, integrity={"exclude": ["Equipo/informes/"]})
    _change_outside(shared / "informes" / "doc.txt", b"lo deja un programa del servidor")
    _run(app, "finder_index")
    assert _events(app) == []
    assert ana.get("/download/equipo/informes/doc.txt").status_code == 200


def test_the_task_finds_what_no_longer_matches_its_fingerprint(setup):
    app, shared, ana, _t, admin, admin_token = setup
    path = shared / "informes" / "doc.txt"
    stat = path.stat()
    path.write_bytes(DOC.replace(b"original", b"ORIGINAL"))         # mismo tamaño, otro contenido
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))         # y la misma fecha
    _run(app, "finder_index")
    assert _events(app) == []                                        # el índice no lo ve: no cambió nada visible
    from storageweb.web.context import get_db
    with app.app_context():                                          # comprobado hace mucho: le toca
        get_db().finder(writing=True).execute("UPDATE finder_files SET verified_at = '2000-01-01T00:00:00+00:00'")
        get_db().commit()
    figures = _run(app, "integrity_check")
    assert figures["mismatch"] == 1 and figures["checked"] >= 2
    events = _events(app)
    assert [(e["kind"], e["rel"]) for e in events] == [("mismatch", "informes/doc.txt")]
    assert last_audit(app, "integrity_mismatch") is not None
    assert ana.get("/download/equipo/informes/doc.txt").status_code == 423

    admin.post("/admin/settings/integrity/accept", data={"_csrf": admin_token, "event_id": events[0]["id"]},
               headers={"Accept": "application/json"})
    with app.app_context():
        get_db().finder(writing=True).execute("UPDATE finder_files SET verified_at = '2000-01-01T00:00:00+00:00'")
        get_db().commit()
    assert _run(app, "integrity_check")["mismatch"] == 0             # su huella de ahora es la buena


def test_a_mass_change_warns_and_can_set_the_folder_read_only(setup):
    from storageweb.web.context import settings
    app, shared, _ana, _t, admin, admin_token = setup
    for i in range(12):
        (shared / "informes" / f"cifrado{i}.txt.locked").write_bytes(b"x" * i)
    _run(app, "finder_index")
    mass = [e for e in _events(app) if e["kind"] == "mass"]
    assert len(mass) == 1 and mass[0]["count"] >= 12 and mass[0]["info"]["exts"] == {"locked": 12}
    assert last_audit(app, "integrity_mass_changed") is not None
    keys = admin.get("/admin/settings/audit").get_data(as_text=True).split('id="audit-keys">')[1].split("</script>")[0]
    names = json.loads(keys)["keys"]                     # cómo se llaman los datos de su detalle, en la ventana
    assert (names["since"], names["until"]) == ("Desde", "Hasta")
    html = visible(admin.get("/admin/settings/integrity").get_data(as_text=True))
    assert "Posible cifrado" in html or "ransomware" in html
    assert "Poner «Equipo» en solo lectura" in html
    assert "Posible cifrado de archivos (ransomware) en «Equipo»" in visible(admin.get("/admin/").get_data(as_text=True))

    resp = admin.post("/admin/settings/integrity/read-only", data={"_csrf": admin_token, "event_id": mass[0]["id"]},
                      headers={"Accept": "application/json"})
    assert resp.status_code == 200
    with app.test_request_context():
        share = next(s for s in settings()["storage"]["shares"] if s["address"] == "equipo")
        assert share["read_only"] is True
    assert last_audit(app, "integrity_set_read_only") is not None


def test_an_accepted_mass_warning_does_not_come_back_for_the_same_changes(setup):
    """«No es un problema» de un aviso masivo: la siguiente comprobación no vuelve a avisar por los mismos cambios (aún
    dentro de su rato); si siguen cambiando muchos fuera, otro aviso."""
    app, shared, _ana, _t, admin, admin_token = setup
    for i in range(12):
        (shared / "informes" / f"cifrado{i}.txt.locked").write_bytes(b"x" * i)
    _run(app, "finder_index")
    mass = [e for e in _events(app) if e["kind"] == "mass"]
    assert len(mass) == 1
    admin.post("/admin/settings/integrity/accept", data={"_csrf": admin_token, "event_id": mass[0]["id"]},
               headers={"Accept": "application/json"})
    _run(app, "integrity_check")
    _run(app, "finder_index")
    assert not [e for e in _events(app) if e["kind"] == "mass"]               # lo mismo: no vuelve
    for i in range(12):
        (shared / "informes" / f"otra{i}.txt.locked").write_bytes(b"y" * i)
    _run(app, "finder_index")
    assert len([e for e in _events(app) if e["kind"] == "mass"]) == 1          # más cambios: otro aviso


def test_the_page_has_its_tabs_and_saves_its_settings(setup):
    from tests.helpers import stored_settings
    app, shared, _ana, _t, admin, admin_token = setup
    _change_outside(shared / "otro.txt", b"otro, cambiado")
    _run(app, "finder_index")
    html = visible(admin.get("/admin/settings/integrity").get_data(as_text=True))
    for text in ("Por revisar", "Ahora", "Ajustes", "otro.txt", "Cambiado fuera de StorageWeb", "Es correcto",
                 "Verificar la integridad"):
        assert text in html, text
    assert "<svg" in admin.get("/admin/settings/integrity?period=7d").get_data(as_text=True)

    resp = admin.post("/admin/settings/integrity", data={
        "_csrf": admin_token, "integrity_watch_outside_enabled": "1", "integrity_verify_enabled": "1", "integrity_mass_alert_enabled": "1",
        "integrity_mass_files": "300", "integrity_mass_minutes": "20", "integrity_cycle_days": "15",
        "integrity_run_minutes": "30", "integrity_exclude": "*.tmp\nresultados/"})
    assert resp.status_code in (200, 302)
    saved = stored_settings(app)["integrity"]
    assert saved["block_enabled"] is False and saved["mass_files"] == 300 and saved["exclude"] == ["*.tmp", "resultados/"]


def test_without_blocking_a_case_does_not_block(setup):
    from tests.helpers import update_settings
    app, shared, ana, _t, _admin, _admin_token = setup
    update_settings(app, integrity={"block_enabled": False})
    _change_outside(shared / "otro.txt", b"cambiado fuera")
    _run(app, "finder_index")
    assert len(_events(app)) == 1
    assert ana.get("/download/equipo/otro.txt").status_code == 200


def test_check_now_finds_copies_made_outside(setup):
    """Copias hechas con el Explorador de Windows (un archivo y una carpeta entera): «Comprobar ahora» (la tarea
    Verificar la integridad) primero mira las carpetas, y lo aparecido fuera es un caso que bloquea; lo subido por la web,
    no."""
    import io
    import shutil
    app, shared, ana, ana_token, _admin, _admin_token = setup
    resp = ana.post("/upload/equipo/informes", data={"_csrf": ana_token, "files": (io.BytesIO(b"subido"), "web.txt")},
                    content_type="multipart/form-data")
    assert resp.status_code in (200, 302)
    shutil.copy(shared / "informes" / "doc.txt", shared / "informes" / "doc - copia.txt")
    shutil.copytree(shared / "informes", shared / "informes - copia")
    figures = _run(app, "integrity_check")
    assert figures["listed"] >= 1 and figures["outside"] >= 2          # el informe no dice «todo en orden»
    events = _events(app)
    assert {(e["kind"], e["rel"]) for e in events} >= {("created", "informes/doc - copia.txt"),
                                                         ("created", "informes - copia/doc.txt")}
    assert not any(e["rel"] == "informes/web.txt" for e in events)
    assert ana.get("/download/equipo/informes/doc - copia.txt").status_code == 423
    assert ana.get("/download/equipo/informes/web.txt").status_code == 200
    assert last_audit(app, "integrity_changed")["detail"].startswith("kind=created size_after=")


def test_a_deep_copy_made_outside_is_all_cases_even_if_listed_over_several_rounds(setup):
    """Una carpeta copiada fuera con subcarpetas a varios niveles: cada archivo es un caso, aunque se liste en varias
    vueltas y el servidor se reinicie entre medias (la marca «apareció aquí» va en la base, no en memoria)."""
    from storageweb.core.finder import index
    from storageweb.db.repositories import finder_index as repo
    from storageweb.web.context import get_db, settings
    app, shared, _ana, _t, _admin, _admin_token = setup
    copy = shared / "Codigo - copia"
    files = []
    for folder in ("", "src", "src/web", "src/web/static", "tests"):
        (copy / folder).mkdir(parents=True, exist_ok=True)
        for i in range(3):
            (copy / folder / f"f{i}.txt").write_bytes(f"{folder}{i}".encode())
            files.append(f"Codigo - copia/{folder + '/' if folder else ''}f{i}.txt")
    with app.test_request_context():
        cfg, conn = settings(), get_db()
        root = next(r for r in index.prepare(conn, cfg).values() if r["address"] == "equipo")
        place = index.place_of(root)
        index._list_folder(conn, cfg, root, place, "", False)          # una vuelta corta: solo la carpeta de arriba
        assert repo.folder_state(conn, place, "Codigo - copia") == (True, None)      # marcada en la base
    _run(app, "finder_index")                                            # (tras reiniciar) el resto
    created = {e["rel"] for e in _events(app) if e["kind"] == "created"}
    assert created >= set(files) and len(files) == 15


def test_writing_before_the_first_listing_does_not_make_what_was_there_new(make_app, tmp_path):
    """StorageWeb escribe en una carpeta que el índice aún no ha listado (la primera indexación, a medias): esa carpeta
    no pasa por conocida, así que lo que ya tenía (y lo de sus subcarpetas) no es «apareció fuera»."""
    import io
    shared = tmp_path / "equipo"
    (shared / "Fotos" / "viaje").mkdir(parents=True)
    for i in range(3):
        (shared / "Fotos" / f"f{i}.jpg").write_bytes(b"f%d" % i)
        (shared / "Fotos" / "viaje" / f"v{i}.jpg").write_bytes(b"v%d" % i)
    app = make_app({"storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]}]}, "finder": {"engine": "index", "hash_min_mb": 0}})
    ana, token = signed_in(app, "ana", csrf_url="/f/equipo/")
    resp = ana.post("/upload/equipo/Fotos", data={"_csrf": token, "files": (io.BytesIO(b"subido"), "nueva.jpg")},
                    content_type="multipart/form-data")
    assert resp.status_code in (200, 302)
    _run(app, "finder_index")
    assert [e["rel"] for e in _events(app)] == []


def test_a_file_restored_as_it_was_releases_itself(setup):
    """Recuperado tal como estaba: con otra fecha, su huella vuelve a ser la de antes; con la misma fecha y tamaño,
    al listarlo. El caso se cierra solo (auditoría integrity_restored) y el archivo se puede volver a usar."""
    app, shared, ana, _t, _admin, _admin_token = setup
    doc = shared / "informes" / "doc.txt"
    import hashlib
    _change_outside(doc, b"cifrado por un ransomware")
    _run(app, "finder_index")
    assert [e["kind"] for e in _events(app)] == ["modified"]
    assert ana.get("/download/equipo/informes/doc.txt").status_code == 423
    # En la auditoría, el tamaño y las dos huellas enteras (la de antes y la de ahora)
    assert last_audit(app, "integrity_changed")["detail"] == (
        f"kind=modified size_before={len(DOC)} size_after=25 sha256_before={hashlib.sha256(DOC).hexdigest()} "
        f"sha256_after={hashlib.sha256(b'cifrado por un ransomware').hexdigest()}")
    _change_outside(doc, DOC)                                    # el contenido de antes, con otra fecha (git, una copia)
    _run(app, "integrity_check")                                 # solo «Comprobar ahora»: ya no hace falta el índice
    assert _events(app) == [] and _events(app, "closed")[0]["closed_by"] == "system"
    assert last_audit(app, "integrity_restored")["detail"] == "kind=modified"
    assert ana.get("/download/equipo/informes/doc.txt").status_code == 200
    # Con la misma fecha y tamaño que tenía (una copia de seguridad que los conserva): al listarlo
    other = shared / "otro.txt"
    ostat = other.stat()
    _change_outside(other, b"OTRO")
    _run(app, "finder_index")
    assert [e["rel"] for e in _events(app)] == ["otro.txt"]
    other.write_bytes(b"otro")
    os.utime(other, (ostat.st_atime, ostat.st_mtime))
    _run(app, "finder_index")
    assert _events(app) == []


def test_check_now_releases_what_was_already_restored(setup, monkeypatch):
    """Si la huella del archivo recuperado se calculó sin avisar (antes del cierre automático, o por otro camino),
    «Comprobar ahora» (y cada vuelta del índice) ve que ya es el de antes y cierra su caso."""
    from storageweb.core.finder import index
    from storageweb.core.finder import integrity as finder_integrity
    app, shared, ana, _t, _admin, _admin_token = setup
    doc = shared / "informes" / "doc.txt"
    _change_outside(doc, b"cifrado")
    _run(app, "finder_index")
    _change_outside(doc, DOC)
    monkeypatch.setattr(finder_integrity, "_take_digest", lambda *a: "")   # al listarlo, sin quedarse con su huella
    monkeypatch.setattr(index, "_ON_HASHED", [])          # la huella nueva, sin avisar a Integridad
    monkeypatch.setattr(index, "_AFTER_RUN", [])          # ni el repaso del final de la vuelta
    _run(app, "finder_index")
    assert [e["kind"] for e in _events(app)] == ["modified"]
    monkeypatch.undo()
    _run(app, "integrity_check")
    assert _events(app) == [] and ana.get("/download/equipo/informes/doc.txt").status_code == 200


def test_blocks_releases_and_refused_attempts_are_audited(setup):
    """Que un archivo quede en cuarentena (integrity_blocked), cada intento de usarlo que se niega (integrity_refused:
    quién, por dónde y qué; uno por persona, archivo y vía cada 10 minutos) y su liberación (integrity_accepted)."""
    from storageweb.db.repositories import audit as audit_repo
    from storageweb.web.context import get_db
    app, shared, ana, ana_token, admin, admin_token = setup
    _change_outside(shared / "informes" / "doc.txt", b"cambiado fuera")
    _run(app, "finder_index")
    blocked = last_audit(app, "integrity_blocked")
    assert blocked["target"] == "equipo:/informes/doc.txt" and blocked["detail"] == "kind=modified"
    assert blocked["level"] == "warning"

    def refused():
        with app.app_context():
            return [(r["username"], r["detail"]) for r in audit_repo.recent(get_db(), 100, action="integrity_refused")]

    ana.get("/download/equipo/informes/doc.txt")
    ana.get("/download/equipo/informes/doc.txt")                         # el mismo intento: una vez
    ana.get("/view/equipo/informes/doc.txt")
    ana.application.test_client().get("/dav/equipo/informes/doc.txt",
                                      headers=basic_auth("ana", api_token(app, "ana")))
    ana.post("/jobs", json={"action": "delete", "address": "equipo", "items": ["informes/doc.txt"]},
             headers={"X-CSRF-Token": ana_token})
    got = refused()
    assert got.count(("ana", "action=download via=web")) == 1 and ("ana", "action=view via=web") in got
    assert ("ana", "action=GET via=webdav") in got and ("ana", "action=delete") in got
    admin.post("/admin/settings/integrity/accept", data={"_csrf": admin_token, "event_id": _events(app)[0]["id"]},
               headers={"Accept": "application/json"})
    assert last_audit(app, "integrity_accepted")["target"] == "equipo:/informes/doc.txt"


def test_cases_of_what_is_gone_close_and_follow_a_moved_folder(setup):
    """Una carpeta copiada fuera y borrada después: sus casos se cierran solos (integrity_gone), sin dejar un
    «desapareció» de cada archivo (nunca se aceptaron). Uno bloqueado cuya carpeta se mueve fuera sigue bloqueado en
    su ruta nueva (sus casos la siguen, también los de dentro de una carpeta)."""
    import shutil
    app, shared, ana, _t, _admin, _admin_token = setup
    shutil.copytree(shared / "informes", shared / "copia" / "sub")
    _run(app, "integrity_check")
    assert {e["rel"] for e in _events(app)} == {"copia/sub/doc.txt"}
    shutil.rmtree(shared / "copia")
    _run(app, "integrity_check")
    assert _events(app) == []
    assert _events(app, "closed")[0]["closed_by"] == "system"
    assert last_audit(app, "integrity_gone")["target"] == "equipo:/copia/sub/doc.txt"
    # Bloqueado y movido con su carpeta (fuera de StorageWeb): el caso la sigue
    _change_outside(shared / "informes" / "doc.txt", b"otro")
    _run(app, "finder_index")
    (shared / "informes").rename(shared / "informes-2026")
    _run(app, "integrity_check")
    assert [(e["kind"], e["rel"]) for e in _events(app)] == [("modified", "informes-2026/doc.txt")]
    assert ana.get("/download/equipo/informes-2026/doc.txt").status_code == 423


def test_restoring_does_not_replace_what_is_blocked(setup):
    """«Reemplazar» al restaurar quita lo que hay: si está en cuarentena, no se toca ni siendo administrador."""
    from storageweb.core.finder import index
    from storageweb.web.context import get_db, settings
    app, shared, _ana, _t, admin, admin_token = setup
    admin.post("/delete/equipo/informes/doc.txt", data={"_csrf": admin_token})
    with app.app_context():
        [item] = get_db().execute("SELECT * FROM trash_items WHERE state = 'trash'").fetchall()
    (shared / "informes" / "doc.txt").write_bytes(b"cambiado")
    _run(app, "finder_index")
    with app.test_request_context():
        place = next(p for p, r in index.index_roots(get_db(), settings()).items() if r["address"] == "equipo")
    admin.post("/admin/settings/integrity/review", data={"_csrf": admin_token, "place": place, "path": "informes"})
    page = admin.post(f"/trash/{item['uid']}/restore", data={"_csrf": admin_token, "on_conflict": "replace"},
                      follow_redirects=True).get_data(as_text=True)
    assert "Integridad" in page and (shared / "informes" / "doc.txt").read_bytes() == b"cambiado"
    assert last_audit(app, "integrity_refused")["detail"] == "action=restore"
    with app.app_context():
        [kept] = get_db().execute("SELECT * FROM trash_items WHERE state = 'trash'").fetchall()
    assert kept["uid"] == item["uid"]


def test_a_folder_can_be_put_under_review(setup):
    """«Poner una carpeta en cuarentena»: lo que el índice tiene en ella (aquí, una subcarpeta) queda bloqueado (casos
    «En cuarentena a mano», una línea de auditoría), otra vez no repite nada, y «Es correcto» lo libera. El formulario elige
    por sitio (las personales se llaman todas «home»)."""
    from storageweb.core.finder import index
    from storageweb.web.context import get_db, settings
    app, shared, ana, _t, admin, admin_token = setup
    page = admin.get("/admin/settings/integrity").get_data(as_text=True)
    assert "integrity-folder-form" in page and "Poner una carpeta en cuarentena" in page
    with app.test_request_context():
        place = next(p for p, r in index.index_roots(get_db(), settings()).items() if r["address"] == "equipo")
    assert f'value="{place}"' in page
    resp = admin.post("/admin/settings/integrity/review", data={"_csrf": admin_token, "place": place, "path": "informes"},
                      headers={"Accept": "application/json"})
    assert resp.status_code == 200 and "1 archivo puesto en cuarentena" in resp.get_json()["message"]
    assert [(e["kind"], e["rel"]) for e in _events(app)] == [("review", "informes/doc.txt")]
    assert ana.get("/download/equipo/informes/doc.txt").status_code == 423
    assert ana.get("/download/equipo/otro.txt").status_code == 200                 # fuera de esa subcarpeta, no
    audit_row = last_audit(app, "integrity_quarantined")
    assert audit_row["target"] == "equipo:/informes" and audit_row["detail"] == "count=1"
    again = admin.post("/admin/settings/integrity/review", data={"_csrf": admin_token, "place": place,
                                                                 "path": "informes"}, headers={"Accept": "application/json"})
    assert again.get_json()["ok"] is False and len(_events(app)) == 1              # ya en cuarentena: nada nuevo
    assert "Puesto en cuarentena por jefa" in admin.get("/admin/settings/integrity").get_data(as_text=True)
    admin.post("/admin/settings/integrity/accept", data={"_csrf": admin_token, "all": "1"},
               headers={"Accept": "application/json"})
    assert ana.get("/download/equipo/informes/doc.txt").status_code == 200


def test_the_page_follows_new_cases_by_itself_and_has_reload(setup):
    """La página se pone al día sola cuando cambia un caso (live.js pregunta a /changes por lo que vigila) y tiene su
    botón Recargar."""
    import json
    app, shared, _ana, _t, admin, _admin_token = setup
    page = admin.get("/admin/settings/integrity").get_data(as_text=True)
    cfg = json.loads(re.search(r'<script type="application/json" id="live-config">(.*?)</script>', page, re.S).group(1))
    assert 'data-reload' in page

    def version():
        return admin.get(cfg["url"], query_string=[("id", i) for i in cfg["ids"]]).get_json()["version"]

    start = version()
    assert version() == start
    _change_outside(shared / "informes" / "doc.txt", b"cambiado fuera")
    _run(app, "finder_index")
    assert version() != start                                   # un caso nuevo: la página se recarga sola


def test_a_whole_folder_can_be_released(setup):
    """«Liberar una carpeta»: «Es correcto» de todos los casos de esa carpeta y de lo de dentro, a cualquier
    profundidad (uno por uno en la auditoría); lo de fuera de ella sigue bloqueado."""
    import shutil
    from storageweb.core.finder import index
    from storageweb.web.context import get_db, settings
    app, shared, ana, _t, admin, admin_token = setup
    shutil.copytree(shared / "informes", shared / "copia" / "a" / "b")
    (shared / "copia" / "uno.txt").write_bytes(b"uno")
    (shared / "suelto.txt").write_bytes(b"suelto")
    _run(app, "integrity_check")
    assert {e["rel"] for e in _events(app)} == {"copia/a/b/doc.txt", "copia/uno.txt", "suelto.txt"}
    page = admin.get("/admin/settings/integrity").get_data(as_text=True)
    assert "Liberar una carpeta" in page
    with app.test_request_context():
        place = next(p for p, r in index.index_roots(get_db(), settings()).items() if r["address"] == "equipo")
    resp = admin.post("/admin/settings/integrity/release", data={"_csrf": admin_token, "place": place, "path": "copia"},
                      headers={"Accept": "application/json"})
    assert resp.get_json()["ok"] and "2 casos aceptados" in resp.get_json()["message"]
    assert [e["rel"] for e in _events(app)] == ["suelto.txt"]                     # lo de fuera, como estaba
    assert ana.get("/download/equipo/copia/a/b/doc.txt").status_code == 200
    assert ana.get("/download/equipo/suelto.txt").status_code == 423
    assert last_audit(app, "integrity_accepted")["username"] == "jefa"


def test_the_chart_says_when_there_is_nothing_to_draw(setup):
    """Sin cambios fuera no hay gráfica en blanco: se dice, y cuánto se comprobó; con uno, vuelve la gráfica."""
    app, shared, _ana, _t, admin, _admin_token = setup

    def chart():
        page = admin.get("/admin/settings/integrity").get_data(as_text=True)
        return page[page.index('id="integrity-chart"'):page.index('id="integrity-review"')]
    empty = chart()
    assert "En este periodo no cambió nada fuera de StorageWeb" in empty and "Tampoco se comprobó" in empty
    assert "chart-bars" not in empty and "chart-legend" not in empty
    with app.app_context():
        from storageweb.web.context import get_db
        get_db().finder(writing=True).execute("UPDATE finder_files SET verified_at = '2000-01-01T00:00:00+00:00'")
        get_db().commit()
    _run(app, "integrity_check")
    assert re.search(r"Se comprobaron \d+ archivos y todos coinciden", chart())
    _change_outside(shared / "otro.txt", b"otro, cambiado")
    _run(app, "finder_index")
    drawn = chart()
    assert "chart-bars" in drawn and "chart-legend" in drawn and "no cambió nada" not in drawn


def test_without_the_index_the_page_does_not_say_that_nothing_changed(make_app):
    """Sin el índice no se vigila: la gráfica dice que no hay datos, y la tarea, por qué está apagada."""
    admin, _token = signed_in(make_app({"finder": {"engine": "live"}}), "jefa", role="admin")
    page = visible(admin.get("/admin/settings/integrity").get_data(as_text=True))
    assert "Todavía no hay datos" in page and "no cambió nada" not in page
    assert "está apagada: necesita el índice de búsqueda" in page and "se ejecuta apagada" not in page


def test_a_task_that_is_off_is_said_in_a_sentence(make_app):
    """Con el índice y la tarea desactivada: solo comprueba cuando se lo pides."""
    app = make_app({"finder": {"engine": "index"}, "maintenance": {"schedule": {"integrity_check": 0}}})
    admin, _token = signed_in(app, "jefa", role="admin")
    page = visible(admin.get("/admin/settings/integrity").get_data(as_text=True))
    assert "está apagada: solo comprueba cuando se lo pides" in page and "la próxima:" not in page


def test_the_folders_view_shows_the_tree_and_accepts_a_folder(setup):
    """Vista *Carpetas* (diseño C2): el árbol de las carpetas con algo (cada una con lo de dentro), los archivos de la
    elegida, «Aceptar esta carpeta» (todo lo de dentro) y, ya vacía, la de arriba que aún tenga algo."""
    import shutil
    from html import unescape
    app, shared, _ana, _t, admin, admin_token = setup
    shutil.copytree(shared / "informes", shared / "copia" / "a" / "b")
    (shared / "copia" / "uno.txt").write_bytes(b"uno")
    (shared / "copia" / "dos.txt").write_bytes(b"dos")
    (shared / "copia" / "doc136.txt").write_bytes(b"136")
    (shared / "copia" / "doc14.txt").write_bytes(b"14")
    _run(app, "integrity_check")
    page = admin.get("/admin/settings/integrity?view=folders").get_data(as_text=True)
    tree = page[page.index('class="integrity-tree"'):page.index('class="integrity-folder"')]
    assert "Equipo" in tree and ">copia<" in tree and "integrity-node-count\">5<" in tree      # 5 dentro de copia
    link = re.search(r'href="([^"]*path=copia)"', page).group(1)
    folder = admin.get(unescape(link)).get_data(as_text=True)
    right = folder[folder.index('class="integrity-folder"'):]
    assert "uno.txt" in right and "dos.txt" in right and "doc.txt" not in right           # solo los de esa carpeta
    assert right.index("doc14.txt") < right.index("doc136.txt")                         # orden natural
    assert "Aceptar esta carpeta (5)" in right and "Y 1 más en sus subcarpetas" in right
    assert "/admin/settings/integrity/review" in right and "Poner en cuarentena" in right             # O4: en su cabecera
    # La banda (cómo está y «Comprobar ahora»), encima de las pestañas y renovada al acabar la tarea; el aviso, las cifras
    # y la gráfica, en Ahora; en «Por revisar», lo que hay que revisar y el menú de las carpetas
    band, now, review = (folder.index(f'id="integrity-{part}"') for part in ("band", "now", "review"))
    assert band < folder.index('class="js-tabs"') < folder.index('id="integrity-mass"') < now < review
    assert 'data-jobs-swap="#integrity-band' in folder and 'form="integrity-run"' in folder[band:now]
    assert "stat-grid" in folder[now:review] and "stat-grid" not in folder[review:]
    assert "integrity-folder-menu" not in folder[band:review] and "integrity-folder-menu" in folder[review:]
    # Ningún formulario dentro de otro (el navegador ignoraría los de dentro): el menú va fuera del de los filtros
    from html.parser import HTMLParser

    class Nested(HTMLParser):
        depth, worst = 0, 0

        def handle_starttag(self, tag, attrs):
            if tag == "form":
                self.depth += 1
                self.worst = max(self.worst, self.depth)

        def handle_endtag(self, tag):
            if tag == "form":
                self.depth -= 1

    check = Nested()
    check.feed(folder)
    assert check.worst == 1
    place = re.search(r'name="place" value="([^"]+)"', right).group(1)
    resp = admin.post("/admin/settings/integrity/release", data={"_csrf": admin_token, "place": unescape(place),
                                                                 "path": "copia/a/b"}, headers={"Accept": "application/json"})
    assert resp.get_json()["ok"]
    deeper = admin.get(unescape(link).replace("path=copia", "path=copia/a/b")).get_data(as_text=True)
    assert "Aceptar esta carpeta (4)" in deeper[deeper.index('class="integrity-folder"'):]      # ya vacía: copia


def test_the_review_list_has_pages(setup):
    """«Por revisar» va por páginas con el paginador común (antes, como mucho 200): «Por página», el recuento y los
    botones, que cambian solo esa parte de la página (data-soft-parts)."""
    app, shared, _ana, _t, admin, _admin_token = setup
    (shared / "lote").mkdir()
    for i in range(25):
        (shared / "lote" / f"n{i:02d}.txt").write_bytes(b"x")
    _run(app, "integrity_check")
    from html import unescape
    total = len(_events(app))                                  # los 25 aparecidos y el aviso de cambio masivo
    assert total == 26
    page = admin.get("/admin/settings/integrity?view=list&per_page=10").get_data(as_text=True)
    assert page.count('class="integrity-row" id="integrity-') == 10
    assert "1–10 de 26" in page and 'data-soft-parts="#integrity-review"' in page
    last = re.search(r'href="([^"]*)"[^>]*><svg[^>]*><use href="#i-last">', page).group(1)
    tail = admin.get(unescape(last)).get_data(as_text=True)
    assert tail.count('class="integrity-row" id="integrity-') == 6 and "21–26 de 26" in tail


def test_the_watch_tab_shows_now_coverage_and_the_latest(setup):
    """Ahora (diseño V1 + «Lo último»): en cuarentena, por revisar y su antigüedad, intentos bloqueados por vía,
    cobertura; lo liberado; y lo último que ha pasado en frases, que lleva a la auditoría filtrada (``integrity_*``)."""
    app, shared, ana, _t, admin, admin_token = setup
    _change_outside(shared / "informes" / "doc.txt", b"cambiado fuera")
    _run(app, "finder_index")
    ana.get("/download/equipo/informes/doc.txt")
    ana.application.test_client().get("/dav/equipo/informes/doc.txt", headers=basic_auth("ana", api_token(app, "ana")))
    page = visible(admin.get("/admin/settings/integrity").get_data(as_text=True))
    watch = page[page.index("<legend>Ahora</legend>"):]
    assert "En cuarentena" in watch and "archivos bloqueados ahora" in watch and "el más antiguo, hace" in watch
    assert "Intentos bloqueados" in watch and ("Web 1 · WebDAV 1" in watch or "WebDAV 1 · Web 1" in watch)
    assert "Con huella" in watch and "se pueden verificar" in watch
    assert "doc.txt quedó en cuarentena" in watch
    assert "2 intentos de usar archivos en cuarentena (ana)" in watch                 # seguidos: en una línea
    admin.post("/admin/settings/integrity/accept", data={"_csrf": admin_token, "event_id": _events(app)[0]["id"]},
               headers={"Accept": "application/json"})
    page = re.sub(r"<[^>]+>", "", visible(admin.get("/admin/settings/integrity").get_data(as_text=True)))
    assert "jefa aceptó doc.txt" in page and "Liberados (7 días): 1" in page
    audit_page = visible(admin.get("/admin/settings/audit?action=integrity_*").get_data(as_text=True))
    assert "integrity_accepted" in audit_page and "integrity_blocked" in audit_page and "login" not in audit_page.split("integrity_accepted")[0][-300:]


def test_deleted_outside_is_a_case_and_several_can_be_accepted_at_once(setup):
    import shutil
    app, shared, _ana, _t, admin, admin_token = setup
    (shared / "otro.txt").unlink()
    shutil.copy(shared / "informes" / "doc.txt", shared / "nuevo1.txt")
    shutil.copy(shared / "informes" / "doc.txt", shared / "nuevo2.txt")
    _run(app, "integrity_check")
    events = {e["rel"]: e for e in _events(app)}
    assert events["otro.txt"]["kind"] == "removed" and events["otro.txt"]["before_size"] == 4
    assert {events["nuevo1.txt"]["kind"], events["nuevo2.txt"]["kind"]} == {"created"}
    assert last_audit(app, "integrity_changed") is not None
    html = visible(admin.get("/admin/settings/integrity").get_data(as_text=True))
    assert "Desapareció fuera" in html and "Aceptar los elegidos" in html and "Aceptar todos (3)" in html

    resp = admin.post("/admin/settings/integrity/accept", headers={"Accept": "application/json"},
                      data={"_csrf": admin_token, "event_ids": [events["nuevo1.txt"]["id"], events["otro.txt"]["id"]]})
    assert resp.status_code == 200
    assert [e["rel"] for e in _events(app)] == ["nuevo2.txt"]
    admin.post("/admin/settings/integrity/accept", headers={"Accept": "application/json"},
               data={"_csrf": admin_token, "all": "1"})
    assert _events(app) == []


def test_a_reused_file_id_is_not_taken_for_a_move(setup, monkeypatch):
    """En Linux un archivo nuevo puede recibir el inodo (el id) de uno recién borrado: no es el mismo archivo movido,
    así que lo borrado sigue siendo un caso y lo nuevo, otro (antes, en el CI de Linux, el borrado desaparecía)."""
    import shutil
    from storageweb.core import storage
    from storageweb.core.finder import index
    from storageweb.db.repositories import finder_index as repo
    from storageweb.web.context import get_db, settings
    app, shared, _ana, _t, _admin, _admin_token = setup
    with app.test_request_context():
        cfg, conn = settings(), get_db()
        root = next(r for r in index.prepare(conn, cfg).values() if r["address"] == "equipo")
        old_id = repo.file_at(conn, index.place_of(root), "otro.txt")["storage_id"]
    assert old_id
    real = storage.list_directory

    def reusing(*args, **kwargs):                       # el nuevo, con el id del que se borró
        return [{**e, "storage_id": old_id} if e["name"] == "nuevo.txt" else e for e in real(*args, **kwargs)]

    monkeypatch.setattr(storage, "list_directory", reusing)
    (shared / "otro.txt").unlink()
    shutil.copy(shared / "informes" / "doc.txt", shared / "nuevo.txt")
    _run(app, "integrity_check")
    kinds = {e["rel"]: e["kind"] for e in _events(app)}
    assert kinds == {"otro.txt": "removed", "nuevo.txt": "created"}


def test_a_share_link_to_a_quarantined_file_says_nothing_but_a_reference(setup):
    """Un enlace creado antes de la cuarentena: la página del archivo, su descarga y el ZIP de su carpeta dicen solo
    «no está disponible» con la referencia Q423 (nada de Integridad ni de por qué), y la actividad del enlace lo
    apunta; ni se puede añadir a favoritos."""
    from tests.helpers import update_settings
    app, shared, ana, ana_token, _admin, _admin_token = setup
    update_settings(app, permissions={"user": {"share_links": True, "download": True}})
    links = {}
    for path in ("informes/doc.txt", "informes"):
        resp = ana.post("/links", data={"address": "equipo", "path": path},
                        headers={"X-CSRF-Token": ana_token, "Accept": "application/json"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        links[path] = resp.get_json()["url"].rsplit("/s/", 1)[1]
    _change_outside(shared / "informes" / "doc.txt", b"cambiado por fuera")
    _run(app, "integrity_check")
    public = app.test_client()
    for url in (f"/s/{links['informes/doc.txt']}", f"/s/{links['informes/doc.txt']}/download",
                f"/s/{links['informes']}/download?path=doc.txt", f"/s/{links['informes']}/zip"):
        resp = public.get(url)
        html = visible(resp.get_data(as_text=True))
        assert resp.status_code == 404, url
        assert "Q423" in html and "no está disponible" in html, url
        assert "Integridad" not in html and "huella" not in html and "fuera de StorageWeb" not in html, url
        assert "X-StorageWeb-Reason" not in resp.headers, url
    assert last_audit(app, "link_downloaded") is None                       # no contó como descarga
    resp = ana.post("/favorites", data={"_csrf": ana_token, "address": "equipo", "path": "informes/doc.txt"},
                    headers={"Accept": "application/json"})
    assert resp.status_code == 423


def test_an_admin_with_the_quarantine_role_downloads_it_to_analyze_it(setup):
    """Un administrador no lo descarga por serlo; con el rol de serie «Analista de cuarentena» en un grupo suyo, sí
    (solo descargar, por la web, y queda en la auditoría); lo demás sigue bloqueado."""
    from storageweb.core import groups as group_core, people
    from storageweb.web.context import get_db
    app, shared, _ana, _t, admin, admin_token = setup
    _change_outside(shared / "informes" / "doc.txt", b"sospechoso")
    _run(app, "integrity_check")
    assert admin.get("/download/equipo/informes/doc.txt").status_code == 423
    with app.app_context():
        conn = get_db()
        group_id = group_core.create_group(conn, label="Analistas")
        group_core.set_role(conn, group_core.get_by_id(conn, group_id), "quarantine")
        group_core.set_manual_groups(conn, people.get_by_username(conn, "jefa")["id"], ["Analistas"])
        conn.commit()
    resp = admin.get("/download/equipo/informes/doc.txt")
    assert resp.status_code == 200 and resp.data == b"sospechoso"
    entry = last_audit(app, "integrity_downloaded")
    assert entry["username"] == "jefa" and entry["target"] == "equipo:/informes/doc.txt"
    assert admin.get("/view/equipo/informes/doc.txt").status_code == 423            # solo descargar
    resp = admin.post("/delete/equipo/informes/doc.txt", data={"_csrf": admin_token},
                      headers={"Accept": "application/json"})
    assert resp.status_code == 423
    html = admin.get("/f/equipo/informes").get_data(as_text=True)
    row = html[html.index('data-name="doc.txt"') - 200:html.index('data-name="doc.txt"') + 900]
    assert 'data-analyze="1"' in row and "/download/equipo/informes/doc.txt" in row and 'data-view-url=""' in row


def test_the_security_status_shows_integrity(setup):
    app, shared, _ana, _t, admin, _admin_token = setup
    html = visible(admin.get("/admin/settings/security_status").get_data(as_text=True))
    assert "Integridad: por revisar" in html and "Nada que revisar" in html
    _change_outside(shared / "otro.txt", b"cambiado fuera")
    _run(app, "integrity_check")
    html = visible(admin.get("/admin/settings/security_status").get_data(as_text=True))
    assert "1 cambio fuera de StorageWeb por revisar" in html


def test_the_review_list_shows_severity_a_legend_that_filters_and_a_view_by_type(setup):
    import shutil
    app, shared, _ana, _t, admin, _admin_token = setup
    (shared / "otro.txt").unlink()                                                       # desapareció: Info
    shutil.copy(shared / "informes" / "doc.txt", shared / "nuevo.txt")                   # apareció: Revisar
    _change_outside(shared / "informes" / "doc.txt", b"cambiado")                       # cambiado: Revisar
    _run(app, "integrity_check")
    html = visible(admin.get("/admin/settings/integrity?view=list&state=open").get_data(as_text=True))
    for text in ("Gravedad", "Revisar", "Info", "Mostrar:", "Cambiado fuera · 1", "Apareció fuera · 1",
                 "Desapareció fuera · 1"):
        assert text in html, text
    order = [html.index(name) for name in ("doc.txt</b>", "nuevo.txt</b>", "otro.txt</b>")]
    assert order == sorted(order)                                         # de lo más grave a lo menos
    only = visible(admin.get("/admin/settings/integrity?kind=created").get_data(as_text=True))
    assert "nuevo.txt" in only and "otro.txt</b>" not in only and 'aria-current="true"' in only
    grouped = visible(admin.get("/admin/settings/integrity?view=groups&kind=").get_data(as_text=True))
    assert grouped.count('class="integrity-group ') == 3 and "Un archivo nuevo que nadie subió por StorageWeb" in grouped
    again = admin.get("/admin/settings/integrity").get_data(as_text=True)          # la vista se recuerda
    assert 'class="integrity-group ' in again


def test_the_page_asks_for_no_untranslated_text_and_counts_once(setup, monkeypatch):
    """Tras «Comprobar ahora» (sus cifras salen en la línea de la tarea, ya traducidas por maintenance.history), la
    página no pide ningún texto que no esté en el catálogo, y no repite consultas: el total de abiertos y los de cada
    tipo, una vez."""
    from storageweb import i18n
    app, shared, _ana, _t, admin, _admin_token = setup
    import shutil
    shutil.copy(shared / "informes" / "doc.txt", shared / "nuevo.txt")
    _run(app, "integrity_check")
    missing = []
    monkeypatch.setattr(i18n, "_missing", missing.append)
    queries: list[str] = []
    pool = app.extensions["storageweb.db_pool"]
    conn = pool.take()
    conn.set_trace_callback(queries.append)
    pool.give_back(conn)                        # la petición coge la última que se devolvió: esta
    html = visible(admin.get("/admin/settings/integrity?view=list&state=open").get_data(as_text=True))
    assert "carpetas miradas" in html
    assert missing == [], missing
    counted = [q for q in queries if q.startswith("SELECT COUNT(*) FROM integrity_events")]
    assert len(counted) <= 1, counted
    by_kind = [q for q in queries if "GROUP BY kind" in q]
    assert len(by_kind) <= 2, by_kind      # la página una vez; la otra, el aviso del Resumen (el número del menú, aparte)



def test_being_an_admin_does_not_give_the_quarantine_permission_a_group_role_does():
    """Integridad: descargar lo que está en cuarentena no viene con ser administrador (BY_ROLE_ONLY); lo da un rol que
    lo lleve en uno de sus grupos, y a quien no es administrador no le sirve (integrity.can_analyze)."""
    from storageweb.core import integrity
    from storageweb.core.permissions import permissions_for
    cfg = {"roles": {"quarantine": {"label": "Analista", "permissions": ["download_quarantined"]}},
           "group_roles": {"g-analistas": "quarantine"}, "permissions": {"user": {}}}
    admin = {"role": "admin", "effective_groups": "", "username": "root"}
    analyst = {"role": "admin", "effective_groups": "g-analistas", "username": "ana"}
    user = {"role": "user", "effective_groups": "g-analistas", "username": "pepe"}
    assert "download_quarantined" not in permissions_for(admin, cfg) and not integrity.can_analyze(cfg, admin)
    assert "download_quarantined" in permissions_for(analyst, cfg) and integrity.can_analyze(cfg, analyst)
    assert not integrity.can_analyze(cfg, user)


def test_nobody_waits_while_a_file_is_read(setup, monkeypatch):
    """Al leer un archivo para su huella, la base de datos está libre: otro proceso puede escribir. También en lo que se
    deja para otra vuelta (cambió, está excluido…) y al listar una carpeta con varios cambiados."""
    from storageweb.db import connect

    from storageweb.core.finder import index
    from storageweb.web.context import get_db, settings
    app, shared, _ana, _t, _admin, _admin_token = setup
    for n in range(4):
        (shared / "informes" / f"{n}.txt").write_bytes(DOC + str(n).encode())
    _run(app, "finder_index")
    with app.app_context():
        database = settings()["database"]
    read, digest = [], index._digest

    def digest_and_write(*args):
        other = connect(database)
        try:
            other.execute("UPDATE state SET updated_at = updated_at")      # BusyDatabaseError si no
            other.commit()
        finally:
            other.close()
        read.append(args[1])
        return digest(*args)
    monkeypatch.setattr(index, "_digest", digest_and_write)
    for n in range(4):
        _change_outside(shared / "informes" / f"{n}.txt", DOC + b"cambiado %d" % n)
    _run(app, "finder_index")
    assert sorted(read) == [f"informes/{n}.txt" for n in range(4)]       # una vez cada uno
    assert len(_events(app)) == 4
    read.clear()
    with app.app_context():
        get_db().finder(writing=True).execute("UPDATE finder_files SET verified_at = NULL")
        get_db().commit()
    _change_outside(shared / "informes" / "0.txt", b"otra vez")
    monkeypatch.setattr(index, "list_round", lambda *_a: (0, 0, 0, 0))   # que lo encuentre cambiado al comprobar
    _run(app, "integrity_check")
    assert {"informes/doc.txt", "otro.txt"} <= set(read)
