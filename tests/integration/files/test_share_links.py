"""Enlaces para compartir (core/links.py, web/views/links.py): crearlos, abrirlos sin cuenta, contraseña, caducidad,
límite de descargas, buzones, que nunca salgan de lo compartido, que sigan al archivo y quién los revoca."""
from __future__ import annotations

import io
import re
from datetime import datetime, timedelta, timezone

import pytest

from storageweb.core import links
from storageweb.db.repositories import share_links as repo
from storageweb.db.repositories import users
from storageweb.web.context import get_db
from tests.helpers import get_csrf, last_audit, login, update_settings, visible, signed_in


def _share(client, token, path, **form):
    resp = client.post("/links", data={"address": "home", "path": path, **form},
                       headers={"X-CSRF-Token": token, "Accept": "application/json"})
    return resp.status_code, resp.get_json()


def _token(url: str) -> str:
    return url.rsplit("/s/", 1)[1]


ALL = {p: True for p in ("upload", "download", "mkdir", "rename", "delete", "share_links")}


@pytest.fixture
def sharer(app, logged, home):
    """Ana, con permiso para compartir y unos archivos."""
    update_settings(app, permissions={"user": ALL})
    (home / "Docs" / "sub").mkdir(parents=True)
    (home / "Docs" / "plan.txt").write_text("el plan", encoding="utf-8")
    (home / "Docs" / "sub" / "dentro.txt").write_text("dentro", encoding="utf-8")
    (home / "Docs" / "secreto.tmp").write_text("no", encoding="utf-8")
    (home / "fuera.txt").write_text("fuera", encoding="utf-8")
    return logged


def test_share_a_file_without_an_account(app, sharer):
    client, token = sharer
    code, data = _share(client, token, "Docs/plan.txt")
    assert code == 200 and "/s/" in data["url"]
    anon = app.test_client()
    t = _token(data["url"])
    page = anon.get(f"/s/{t}")
    assert page.status_code == 200 and "plan.txt" in page.get_data(as_text=True)
    assert "Ana López" in page.get_data(as_text=True)                     # quién lo comparte
    assert page.headers["Referrer-Policy"] == "no-referrer" and "noindex" in page.headers["X-Robots-Tag"]
    got = anon.get(f"/s/{t}/download")
    assert got.status_code == 200 and got.data == b"el plan" and "attachment" in got.headers["Content-Disposition"]
    assert anon.get(f"/s/{t}/download?path=../fuera.txt").status_code == 404   # un enlace a un archivo: solo ese
    # Ni el token en claro en la base de datos
    with app.app_context():
        row = links.get_by_token(get_db(), t)
        assert row["token_hash"] != t and t not in row["token_enc"] and row["token_enc"].startswith("enc:")
        assert row["downloads"] == 1
        actions = [r["action"] for r in get_db().execute("SELECT action FROM audit_log")]
    assert "link_created" in actions and "link_downloaded" in actions


def test_a_folder_never_leaves_what_was_shared(app, sharer):
    client, token = sharer
    update_settings(app, storage={"hidden_patterns": ["*.tmp"]})
    code, data = _share(client, token, "Docs")
    t = _token(data["url"])
    anon = app.test_client()
    page = visible(anon.get(f"/s/{t}").get_data(as_text=True))
    assert "plan.txt" in page and "sub" in page and "secreto.tmp" not in page   # lo oculto para todos, oculto
    assert "dentro.txt" in anon.get(f"/s/{t}?path=sub").get_data(as_text=True)
    assert anon.get(f"/s/{t}/download?path=sub/dentro.txt").data == b"dentro"
    for bad in ("../fuera.txt", "sub/../../fuera.txt", "/etc/passwd", "..", "secreto.tmp"):
        assert anon.get(f"/s/{t}/download", query_string={"path": bad}).status_code == 404, bad
        assert anon.get(f"/s/{t}", query_string={"path": bad}).status_code == 404, bad
    zipped = anon.get(f"/s/{t}/zip")
    assert zipped.status_code == 200 and zipped.mimetype == "application/zip"
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(zipped.data)).namelist()
    assert any(n.endswith("plan.txt") for n in names) and not any("fuera" in n or n.endswith(".tmp") for n in names)


def test_password_expiry_and_download_limit(app, sharer):
    client, token = sharer
    code, data = _share(client, token, "Docs/plan.txt", password="corta")
    assert code == 400 and "8" in data["error"]
    code, data = _share(client, token, "Docs/plan.txt", password="una-clave-larga", max_downloads="2")
    t = _token(data["url"])
    anon = app.test_client()
    assert "contraseña" in anon.get(f"/s/{t}").get_data(as_text=True)
    assert anon.get(f"/s/{t}/download").status_code == 404                   # sin la contraseña, nada
    csrf = get_csrf(anon, f"/s/{t}")
    page = anon.post(f"/s/{t}", data={"_csrf": csrf, "password": "mal"}, follow_redirects=True)
    assert "Contraseña incorrecta" in page.get_data(as_text=True)
    anon.post(f"/s/{t}", data={"_csrf": csrf, "password": "una-clave-larga"})
    assert anon.get(f"/s/{t}/download").status_code == 200
    assert anon.get(f"/s/{t}/download").status_code == 200
    assert anon.get(f"/s/{t}/download").status_code == 410                   # 2 descargas y ya
    assert anon.get(f"/s/{t}").status_code == 410
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM audit_log WHERE action = 'link_password_failed'").fetchone()[0] == 1
    # Caducado
    code, data = _share(client, token, "Docs/plan.txt", days="1")
    t2 = _token(data["url"])
    with app.app_context():
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
        get_db().execute("UPDATE share_links SET expires_at = ? WHERE id = ?", (past, links.get_by_token(get_db(), t2)["id"]))
        get_db().commit()
    assert app.test_client().get(f"/s/{t2}").status_code == 410
    assert app.test_client().get("/s/no-existe-este-token").status_code == 404


def test_the_rules_of_the_settings(app, sharer):
    client, token = sharer
    update_settings(app, links={"max_days": 7, "default_days": 7})
    code, data = _share(client, token, "Docs/plan.txt", days="30")
    assert code == 400 and "7" in data["error"]
    code, data = _share(client, token, "Docs/plan.txt", days="0")            # sin caducidad: no, con máximo
    assert code == 400
    update_settings(app, links={"require_password": True})
    assert _share(client, token, "Docs/plan.txt")[0] == 400
    assert _share(client, token, "Docs/plan.txt", password="una-clave-larga")[0] == 200
    update_settings(app, links={"enabled": False})
    assert _share(client, token, "Docs/plan.txt", password="una-clave-larga")[0] == 400
    # Sin el permiso del rol
    update_settings(app, links={"enabled": True, "require_password": False},
                    permissions={"user": {**ALL, "share_links": False}})
    code, data = _share(client, token, "Docs/plan.txt")
    assert code == 400 and "No puedes compartir" in data["error"]
    assert 'data-action="link"' not in client.get("/f/home/").get_data(as_text=True)


def test_drop_box(app, sharer, home):
    client, token = sharer
    assert _share(client, token, "Docs/plan.txt", mode="upload")[0] == 400   # un buzón es para carpetas
    code, data = _share(client, token, "Docs", mode="upload")
    t = _token(data["url"])
    anon = app.test_client()
    page = anon.get(f"/s/{t}").get_data(as_text=True)
    assert 'type="file"' in page and "plan.txt" not in page                  # no se ve lo que hay
    assert anon.get(f"/s/{t}/download?path=plan.txt").status_code == 404
    assert anon.get(f"/s/{t}/zip").status_code == 404
    csrf = get_csrf(anon, f"/s/{t}")
    anon.post(f"/s/{t}/upload", data={"_csrf": csrf, "files": [(io.BytesIO(b"nuevo"), "plan.txt"),
                                                               (io.BytesIO(b"otro"), "../escapa.txt")]},
              content_type="multipart/form-data")
    assert (home / "Docs" / "plan.txt").read_text(encoding="utf-8") == "el plan"     # nunca sobrescribe
    assert (home / "Docs" / "plan (1).txt").read_bytes() == b"nuevo"
    assert not (home / "escapa.txt").exists()
    update_settings(app, links={"drop_boxes_enabled": False})
    assert _share(client, token, "Docs", mode="upload")[0] == 400


def test_the_link_follows_the_owner_and_the_file(app, sharer, home):
    client, token = sharer
    t = _token(_share(client, token, "Docs/plan.txt")[1]["url"])
    anon = app.test_client()
    client.post("/rename/home/Docs/plan.txt", data={"_csrf": token, "name": "plan-v2.txt"})
    page = anon.get(f"/s/{t}").get_data(as_text=True)
    assert "plan-v2.txt" in page                                            # sigue al archivo
    update_settings(app, permissions={"user": {**ALL, "share_links": False}})
    assert anon.get(f"/s/{t}").status_code == 404                           # quien lo creó ya no puede compartir
    update_settings(app, permissions={"user": ALL})
    with app.app_context():
        get_db().execute("UPDATE users SET enabled = 0 WHERE username = 'ana'")
        get_db().commit()
    assert anon.get(f"/s/{t}").status_code == 404                           # ni con su cuenta desactivada
    with app.app_context():
        get_db().execute("UPDATE users SET enabled = 1 WHERE username = 'ana'")
        get_db().commit()
    again = app.test_client()                                                # la sesión se cerró al desactivarla
    assert login(again, "ana").status_code == 302
    again.post("/delete/home/Docs", data={"_csrf": get_csrf(again, "/f/home/")})
    with app.app_context():
        gone = repo.list_all(get_db())
        assert [links.state(r) for r in gone] == ["revoked"] and gone[0]["revoke_reason"] == "deleted"   # revocado


def test_who_removes_them(app, sharer):
    client, token = sharer
    data = _share(client, token, "Docs/plan.txt")[1]
    t = _token(data["url"])
    page = client.get("/profile/links").get_data(as_text=True)
    assert data["url"] in page and "Revocar" in page               # su dueño lo vuelve a copiar
    # La dirección ya no ocupa la tabla: un icono abre una ventana con ella y Copiar (su <template>, profile/links-url.js)
    assert f'data-link-url="links-url-{data["uid"]}"' in page and f'<template id="links-url-{data["uid"]}">' in page
    luis, _ = signed_in(app, "luis", csrf_url=None)
    assert luis.post(f"/links/{data['uid']}/revoke", data={"_csrf": get_csrf(luis, "/f/home/")}).status_code == 404
    root, _ = signed_in(app, "root", role="admin", csrf_url=None)
    admin_page = root.get("/admin/settings/links").get_data(as_text=True)
    assert "ana" in admin_page and data["url"] not in admin_page              # la lista, sin las direcciones
    root.post(f"/links/{data['uid']}/revoke", data={"_csrf": get_csrf(root, "/admin/settings/links")})
    assert app.test_client().get(f"/s/{t}").status_code == 410                # revocado (no borrado)


def test_purge_of_old_expired(app, sharer):
    client, token = sharer
    t = _token(_share(client, token, "Docs/plan.txt")[1]["url"])
    with app.app_context():
        long_ago = (datetime.now(timezone.utc) - timedelta(days=links.KEEP_EXPIRED_DAYS + 1)).isoformat()
        get_db().execute("UPDATE share_links SET expires_at = ?", (long_ago,))
        get_db().commit()
        links._cleanup(get_db(), {})
        assert links.get_by_token(get_db(), t) is None



def test_activity_is_kept_for_traceability(app, sharer, home):
    """Cada visita, descarga, contraseña equivocada o intento rechazado queda con su fecha, IP y navegador; quitar el
    enlace no borra nada de eso, y solo lo ven su dueño y los administradores."""
    client, token = sharer
    data = _share(client, token, "Docs", password="una-clave-larga", max_downloads="1")[1]
    t, uid = _token(data["url"]), data["uid"]
    anon = app.test_client()
    page = client.get(f"/links/{uid}/activity").get_data(as_text=True)
    assert "No pasó nada en estos 30 días" in page and "chart-bars" not in page       # nadie lo ha abierto: sin gráfica
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Firefox/140.0"}
    anon.get(f"/s/{t}", headers=ua)                                                  # pide la contraseña
    csrf = get_csrf(anon, f"/s/{t}")
    anon.post(f"/s/{t}", data={"_csrf": csrf, "password": "mal"}, headers=ua)
    anon.post(f"/s/{t}", data={"_csrf": csrf, "password": "una-clave-larga"}, headers=ua)
    anon.get(f"/s/{t}?path=sub", headers=ua)
    assert anon.get(f"/s/{t}/download?path=plan.txt", headers=ua).status_code == 200
    assert anon.get(f"/s/{t}/download?path=plan.txt", headers=ua).status_code == 410      # sin descargas
    with app.app_context():
        events = [(e["event"], e["rel"], e["detail"]) for e in reversed(links.events(get_db(), uid))]
        ips = {e["ip"] for e in links.events(get_db(), uid) if e["event"] != "created"}
        agents = {e["user_agent"] for e in links.events(get_db(), uid) if e["event"] != "created"}
    kinds = [e[0] for e in events]
    assert kinds[:1] == ["created"] and "password_failed" in kinds and "unlocked" in kinds
    assert ("opened", "Docs/sub", None) in events and ("download", "Docs/plan.txt", "size=7") in events
    assert ("refused", "Docs/plan.txt", "reason=used_up") in events or ("refused", None, "reason=used_up") in events
    assert ips == {"127.0.0.1"} and any("Firefox" in (a or "") for a in agents)
    page = client.get(f"/links/{uid}/activity").get_data(as_text=True)
    assert "Contraseña equivocada" in page and "Docs/plan.txt" in page and "Firefox" in page
    assert "chart-bars" in page and "No pasó nada en estos 30 días" not in page
    csv = client.get(f"/links/{uid}/activity/export?format=csv")
    assert csv.mimetype == "text/csv" and "password_failed" in csv.get_data(as_text=True)
    # Revocarlo: deja de funcionar, se ve como revocado y el historial sigue
    client.post(f"/links/{uid}/revoke", data={"_csrf": token})
    assert anon.get(f"/s/{t}").status_code == 410
    page = client.get(f"/links/{uid}/activity").get_data(as_text=True)
    assert "Revocado" in page and "Contraseña equivocada" in page
    assert "Revocado" in client.get("/profile/links?state=revoked").get_data(as_text=True)
    # Otra persona no lo ve; un administrador sí
    luis, _ = signed_in(app, "luis", csrf_url=None)
    assert luis.get(f"/links/{uid}/activity").status_code == 404
    root, _ = signed_in(app, "root", role="admin", csrf_url=None)
    assert root.get(f"/links/{uid}/activity").status_code == 200
    assert "visita" in root.get("/admin/settings/links?state=all").get_data(as_text=True)
    # La limpieza borra el enlace viejo pero no su historial
    with app.app_context():
        long_ago = (datetime.now(timezone.utc) - timedelta(days=links.KEEP_EXPIRED_DAYS + 1)).isoformat()
        get_db().execute("UPDATE share_links SET revoked_at = ?", (long_ago,))
        get_db().commit()
        links._cleanup(get_db(), {"maintenance": {"audit_keep_days": 0}})
        assert links.get(get_db(), uid) is None and len(links.events(get_db(), uid)) >= 8


def test_filters_deleted_history_and_retention(app, sharer):
    """La lista enseña los activos y filtra el resto con su número; los que la limpieza ya borró siguen en
    «Eliminados» con su actividad; los plazos se ajustan y lo que se borra queda en la auditoría."""
    client, token = sharer
    live = _share(client, token, "Docs/plan.txt")[1]
    gone = _share(client, token, "fuera.txt")[1]
    client.post(f"/links/{gone['uid']}/revoke", data={"_csrf": token})
    page = visible(client.get("/profile/links").get_data(as_text=True))
    assert "1 activo" in page and "1 revocado" in page and "2 en total" in page and "0 eliminados" in page
    assert "plan.txt" in page and "fuera.txt" not in page                             # de entrada, los activos
    revoked = visible(client.get("/profile/links?state=revoked").get_data(as_text=True))
    assert "fuera.txt" in revoked and "plan.txt" not in revoked
    again = visible(client.get("/profile/links").get_data(as_text=True))           # al volver, el último filtro
    assert "fuera.txt" in again and "plan.txt" not in again
    client.get("/profile/links?state=active")
    # La limpieza respeta links.keep_days (0 = nunca)
    with app.app_context():
        long_ago = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        get_db().execute("UPDATE share_links SET revoked_at = ? WHERE uid = ?", (long_ago, gone["uid"]))
        get_db().commit()
        links._cleanup(get_db(), {"links": {"keep_days": 0, "history_keep_days": 0}})
        assert links.get(get_db(), gone["uid"]) is not None
        links._cleanup(get_db(), {"links": {"keep_days": 30, "history_keep_days": 0}})
        assert links.get(get_db(), gone["uid"]) is None and links.get(get_db(), live["uid"]) is not None
        cleaned = get_db().execute("SELECT detail FROM audit_log WHERE action = 'link_cleaned'").fetchall()
        assert [r["detail"] for r in cleaned] == ["link_count=1 event_count=0"]
    # Borrado: su historial sigue a la vista de su dueño y de un administrador, no de otros
    deleted = visible(client.get("/profile/links?state=deleted").get_data(as_text=True))
    assert "1 eliminado" in deleted and "home:/fuera.txt" in deleted
    activity = client.get(f"/links/{gone['uid']}/activity")
    assert activity.status_code == 200 and "ya no existe" in activity.get_data(as_text=True)
    assert client.get(f"/links/{gone['uid']}/activity/export?format=csv").status_code == 200
    luis, _ = signed_in(app, "luis", csrf_url=None)
    assert luis.get(f"/links/{gone['uid']}/activity").status_code == 404
    assert "fuera.txt" not in luis.get("/profile/links?state=deleted").get_data(as_text=True)
    root, _ = signed_in(app, "root", role="admin", csrf_url=None)
    admin = visible(root.get("/admin/settings/links?state=deleted").get_data(as_text=True))
    assert "home:/fuera.txt" in admin and root.get(f"/links/{gone['uid']}/activity").status_code == 200
    # El historial se borra con links.history_keep_days
    with app.app_context():
        old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
        get_db().execute("UPDATE share_link_events SET at = ? WHERE link_uid = ?", (old, gone["uid"]))
        get_db().commit()
        # 0 = siempre (antes: lo que la auditoría): nada se borra, aunque la auditoría tenga días
        links._cleanup(get_db(), {"links": {"keep_days": 30, "history_keep_days": 0},
                                "maintenance": {"audit_keep_days": 30}})
        assert links.events(get_db(), gone["uid"])
        links._cleanup(get_db(), {"links": {"keep_days": 30, "history_keep_days": 60}})
        assert links.events(get_db(), gone["uid"]) == [] and links.events(get_db(), live["uid"])
    assert client.get(f"/links/{gone['uid']}/activity").status_code == 404


def test_retention_settings_are_checked(app, admin):
    client, token = admin
    # Se cambian en Mantenimiento → Cuánto se guarda (la página de Enlaces enlaza allí)
    assert "#f-links-keep_days" in client.get("/admin/settings/links").get_data(as_text=True)
    resp = client.post("/admin/settings/maintenance", data={"_csrf": token, "links_keep_days": "30",
                                                            "links_history_keep_days": "10"})
    assert "no puede ser menor" in resp.get_data(as_text=True)
    resp = client.post("/admin/settings/maintenance", data={"_csrf": token, "links_keep_days": "15",
                                                            "links_history_keep_days": "90"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        from storageweb.web.context import settings
        assert settings()["links"]["keep_days"] == 15 and settings()["links"]["history_keep_days"] == 90


def test_activity_csv_has_no_formulas(make_app):
    """El User-Agent de quien abre un enlace (sin cuenta) acaba en el CSV de la actividad: nunca como fórmula."""
    from tests.helpers import signed_in
    app = make_app({"permissions": {"user": {"share_links": True}}})
    client, token = signed_in(app, "ana")
    client.post("/upload/home/", data={"files": [(io.BytesIO(b"x"), "c.txt")]},
                headers={"X-CSRF-Token": token, "Accept": "application/json"}, content_type="multipart/form-data")
    link = client.post("/links", data={"address": "home", "path": "c.txt", "mode": "download", "days": "7"},
                       headers={"X-CSRF-Token": token, "Accept": "application/json"}).get_json()
    app.test_client().get("/s/" + link["url"].split("/s/")[-1] + "/download", headers={"User-Agent": "=cmd|' /C calc'!A0"})
    text = client.get(f"/links/{link['uid']}/activity/export?format=csv").get_data(as_text=True)
    assert "'=cmd|" in text and ",=cmd|" not in text


def test_the_history_of_a_deleted_link_belongs_to_its_account_not_its_name(app, sharer):
    """El historial de un enlace que la limpieza ya borró (con las IPs y los navegadores de quien lo abrió) es de la
    cuenta que lo creó, por su id: una cuenta nueva con el mismo nombre que otra ya eliminada no lo ve (ni en su
    perfil, ni su actividad, ni sus descargas en el Inicio). La dueña, mientras exista, sí."""
    from storageweb.core import accounts
    from tests.helpers import add_user
    client, token = sharer
    _code, data = _share(client, token, "Docs/plan.txt")
    app.test_client().get(f"/s/{_token(data['url'])}")                     # alguien lo abre
    uid = data["uid"]
    with app.app_context():
        conn = get_db()
        repo.revoke(conn, repo.get_by_uid(conn, uid)["id"], "ana", "owner")
        conn.execute("UPDATE share_links SET revoked_at = '2000-01-01T00:00:00+00:00' WHERE uid = ?", (uid,))
        conn.commit()
        repo.delete_before(conn, "2001-01-01T00:00:00+00:00")                  # la limpieza borra su fila
    assert client.get(f"/links/{uid}/activity").status_code == 200        # la dueña sigue viéndolo
    assert uid[:8] in client.get("/profile/links?state=deleted").get_data(as_text=True)
    with app.app_context():
        accounts.delete_account(get_db(), users.get_by_username(get_db(), "ana"), None)
    add_user(app, "ana")                                                   # otra persona, el mismo nombre
    other, _token2 = signed_in(app, "ana", create=False, csrf_url=None)
    assert other.get(f"/links/{uid}/activity").status_code == 404
    assert other.get(f"/links/{uid}/activity/export?format=csv").status_code == 404
    assert uid[:8] not in other.get("/profile/links?state=deleted").get_data(as_text=True)


def test_the_shared_column_opens_the_links_of_a_file_to_change_or_remove_them(app, sharer):
    """La columna «Compartido» del explorador: cuántos enlaces activos tiene cada cosa y, al pulsarla, su ventana
    (links.at): la dirección para quien lo creó, cambiar cuánto dura, el límite, la contraseña y el mensaje
    (links.edit, con las reglas de crear) y quitarlo (JSON). Nadie más cambia lo de otro."""
    client, token = sharer
    data = _share(client, token, "Docs/plan.txt", days="7")[1]
    client.post("/files/layout", json={"visible_columns": ["size", "links"]}, headers={"X-CSRF-Token": token})
    page = client.get("/f/home/Docs").get_data(as_text=True)
    assert 'data-links-at="/links/at?root_key=home&amp;path=Docs/plan.txt"' in page
    modal = client.get("/links/at?root_key=home&path=Docs/plan.txt").get_data(as_text=True)
    assert data["url"] in modal and f'/links/{data["uid"]}/edit' in modal and "Ver y descargar" in modal
    assert "no tiene enlaces activos" in client.get("/links/at?root_key=home&path=fuera.txt").get_data(as_text=True)
    assert client.get("/links/at?root_key=home&path=../x").status_code == 404
    edit = lambda **form: client.post(f"/links/{data['uid']}/edit", data=form,   # noqa: E731
                                      headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert edit(days="keep", max_downloads="0").status_code == 400                 # mismas reglas que al crear
    assert edit(days="keep", password="corta").status_code == 400
    done = edit(days="0", max_downloads="3", password="una-clave-larga", note="Para el equipo")
    assert done.status_code == 200 and done.get_json() == {"ok": True, "message": "Enlace cambiado."}
    with app.app_context():
        row = links.get(get_db(), data["uid"])
        assert row["expires_at"] is None and row["max_downloads"] == 3 and row["password_hash"] and row["note"] == "Para el equipo"
        assert [e["event"] for e in links.events(get_db(), data["uid"])][:1] == ["updated"]
    assert edit(days="keep", clear_password="1").status_code == 200
    with app.app_context():
        assert links.get(get_db(), data["uid"])["password_hash"] is None
    # La contraseña se quita y se pone sola: el registro dice lo que quedó, no lo que ponía el formulario
    assert "password=no" in last_audit(app, "link_updated")["detail"]
    # Otra persona no lo cambia
    luis, luis_token = signed_in(app, "luis", csrf_url="/f/home/")
    assert luis.post(f"/links/{data['uid']}/edit", data={"days": "1"},
                     headers={"X-CSRF-Token": luis_token, "Accept": "application/json"}).status_code == 400
    # Revocarlo desde la ventana: JSON, y deja de contar
    gone = client.post(f"/links/{data['uid']}/revoke", headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert gone.status_code == 200 and "ya no funciona" in gone.get_json()["message"]
    assert "data-links-at" not in client.get("/f/home/Docs").get_data(as_text=True)


def test_links_and_favorites_wake_the_open_folder(app, sharer):
    """La página de una carpeta vigila también sus enlaces y favoritos (changes.around): crear, cambiar o quitar un
    enlace y marcar un favorito la ponen al día sin tocar ningún archivo (antes no se enteraba)."""
    from storageweb import changes
    from storageweb.core import storage
    assert changes.HOME == storage.HOME
    client, token = sharer
    with app.app_context():
        mine = changes.watch_id(changes.around("home", "Docs", users.id_of(get_db(), "ana")))
    seen = [changes.version([mine])]
    data = _share(client, token, "Docs/plan.txt")[1]
    seen.append(changes.version([mine]))
    client.post(f"/links/{data['uid']}/revoke", headers={"X-CSRF-Token": token, "Accept": "application/json"})
    seen.append(changes.version([mine]))
    client.post("/favorites", data={"address": "home", "path": "Docs/plan.txt"}, headers={"X-CSRF-Token": token})
    seen.append(changes.version([mine]))
    assert len(set(seen)) == 4                                   # cada paso, un cambio


def test_the_activity_page_joins_what_repeats_and_filters_it(app, sharer):
    """La actividad de un enlace (core/links/story): las cifras con algo que decir, los últimos 30 días y, por días,
    lo repetido seguido en una línea («Abierto 3 veces»); ?topic= deja solo un tipo."""
    client, token = sharer
    data = _share(client, token, "Docs/plan.txt", max_downloads="50")[1]
    anon = app.test_client()
    for _n in range(3):
        anon.get(f"/s/{_token(data['url'])}")
    anon.get(f"/s/{_token(data['url'])}/download")
    page = visible(client.get(f"/links/{data['uid']}/activity").get_data(as_text=True))
    assert "Abierto 3 veces" in page and "Descargado" in page and "Creado" in page
    assert "de 1 visitante" in page and "de 50 permitidas" in page and "Últimos 30 días" in page
    assert 'data-soft-parts="#links-story"' in page                        # los filtros cambian solo esa parte
    only = visible(client.get(f"/links/{data['uid']}/activity?topic=refused").get_data(as_text=True))
    assert "Nada de este tipo." in only and "Abierto 3 veces" not in only
    # El de una carpeta entera no tiene ruta: su título es la dirección de la carpeta
    with app.app_context():
        get_db().execute("UPDATE share_links SET rel = '' WHERE uid = ?", (data["uid"],))
        get_db().commit()
    assert "<h1>home</h1>" in client.get(f"/links/{data['uid']}/activity").get_data(as_text=True)


def test_the_links_window_counts_the_activity_of_expired_links_too(app, sharer):
    """Las visitas, las descargas y las barras de la ventana suman también los enlaces caducados (tuvieron su
    actividad); «enlaces activos», solo los que funcionan."""
    client, token = sharer
    data = _share(client, token, "Docs/plan.txt", days="7")[1]
    anon = app.test_client()
    for _n in range(3):
        anon.get(f"/s/{_token(data['url'])}")
    with app.app_context():
        repo.update(get_db(), links.get(get_db(), data["uid"])["id"], expires_at="2000-01-01T00:00:00+00:00")
    page = client.get("/links/at?root_key=home&path=Docs/plan.txt").get_data(as_text=True)
    tiles = page.split('class="links-tiles', 1)[1].split("links-bars-box", 1)[0]
    assert "<b>0</b><span class=\"muted small\">enlaces activos" in tiles
    assert "<b>3</b><span class=\"muted small\">visitas" in tiles


def test_the_links_window_has_tabs_by_state_and_extending_keeps_the_rest(app, sharer):
    """La ventana de la columna «Compartido» con los activos, los caducados y los revocados en sus pestañas; ampliar
    manda solo los días: el límite y el mensaje se quedan; uno caducado vuelve a funcionar al ampliarlo; uno revocado,
    no."""
    client, token = sharer
    data = _share(client, token, "Docs/plan.txt", days="7", max_downloads="5", note="Equipo")[1]
    old = _share(client, token, "Docs/plan.txt", days="7")[1]
    gone = _share(client, token, "Docs/plan.txt", days="7")[1]
    client.post(f"/links/{gone['uid']}/revoke", headers={"X-CSRF-Token": token, "Accept": "application/json"})
    with app.app_context():
        repo.update(get_db(), links.get(get_db(), old["uid"])["id"], expires_at="2000-01-01T00:00:00+00:00")
    base = "/links/at?root_key=home&path=Docs/plan.txt"
    # «Resumen y actividad»: también los caducados (con Ampliar) y los revocados (sin dirección), cada uno en su pestaña
    page = client.get(base).get_data(as_text=True)
    lists = {k: page.split(f'data-screen="list-{k}"', 1)[1].split('</div>', 1)[0] for k in ("active", "expired", "revoked")}
    assert f"link-{data['uid']}" in lists["active"] and f"link-{old['uid']}" in lists["expired"]
    assert f"link-{gone['uid']}" in lists["revoked"] and gone["url"] not in page
    assert "Ampliar 7 días" in page.split(f'data-screen="link-{old["uid"]}"', 1)[1].split('data-screen=', 1)[0]
    extend = lambda uid: client.post(f"/links/{uid}/edit", data={"days": "7"},   # noqa: E731
                                     headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert extend(data["uid"]).status_code == 200 and extend(old["uid"]).status_code == 200
    with app.app_context():
        kept = links.get(get_db(), data["uid"])
        assert kept["max_downloads"] == 5 and kept["note"] == "Equipo"
        assert links.state(links.get(get_db(), old["uid"])) == "ok"                  # vuelve a funcionar
    assert extend(gone["uid"]).status_code == 400                                     # uno revocado, no
    # La contraseña como Mantener / Poner una / Quitar
    edit = lambda **form: client.post(f"/links/{data['uid']}/edit", data=form,   # noqa: E731
                                      headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert edit(pw="set", password="una-clave-larga").status_code == 200
    with app.app_context():
        assert links.get(get_db(), data["uid"])["password_hash"]
    assert edit(pw="keep", password="ignorada-del-todo").status_code == 200
    assert edit(pw="clear").status_code == 200
    with app.app_context():
        assert links.get(get_db(), data["uid"])["password_hash"] is None


def test_the_qr_code_of_a_link_is_an_image_only_for_its_owner(app, sharer):
    """El código QR de un enlace (links.qr_image) es un PNG de verdad (se copia o se guarda) que solo ve su dueño, con
    «Descargar QR» como adjunto; revocado el enlace, ya no hay código."""
    client, token = sharer
    data = _share(client, token, "Docs/plan.txt", note="Equipo")[1]
    image = client.get(f"/links/{data['uid']}/qr.png")
    assert image.status_code == 200 and image.mimetype == "image/png" and image.data.startswith(b"\x89PNG")
    assert "no-store" in image.headers["Cache-Control"]
    saved = client.get(f"/links/{data['uid']}/qr.png?download=1")
    assert "attachment" in saved.headers["Content-Disposition"] and "QR Equipo.png" in saved.headers["Content-Disposition"]
    modal = client.get("/links/at?root_key=home&path=Docs/plan.txt").get_data(as_text=True)
    assert f'src="/links/{data["uid"]}/qr.png"' in modal and "Descargar QR" in modal
    luis, _ = signed_in(app, "luis", csrf_url=None)
    assert luis.get(f"/links/{data['uid']}/qr.png").status_code == 404
    client.post(f"/links/{data['uid']}/revoke", headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert client.get(f"/links/{data['uid']}/qr.png").status_code == 404


def test_a_link_that_expires_soon_says_so_in_words_with_what_it_has_left(app, sharer):
    """En «Resumen y actividad», la raya y el color de la barra según lo que le queda: con menos de 2 días, roja y
    «caduca mañana, HH:MM» («queda 1 día de 1»); con 7 o menos, amarilla; con más, sin raya (la barra en azul). Uno
    sin descargas, la raya roja y «sin descargas (1 de 1)»."""
    client, token = sharer
    soon = _share(client, token, "Docs/plan.txt", days="1", note="Pronto")[1]
    used = _share(client, token, "Docs/plan.txt", days="7", max_downloads="1", note="Agotado")[1]
    with app.app_context():
        repo.add_download(get_db(), links.get(get_db(), used["uid"])["id"])
    page = client.get("/links/at?root_key=home&path=Docs/plan.txt").get_data(as_text=True)
    soon_row = page.split(f'data-go-screen="link-{soon["uid"]}"', 1)[0].rsplit("<li>", 1)[1] + page.split(f'data-go-screen="link-{soon["uid"]}"', 1)[1].split("</li>", 1)[0]
    assert "is-urgency-3" in soon_row and "caduca mañana," in soon_row and "queda 1 día de 1" in soon_row
    assert soon_row.count('class="is-left"') == 1                       # un día de uno: su único bloque, encendido
    assert "links-days is-urgency-3" in soon_row
    # Uno que no caduca pronto lleva su barra también, sin el ámbar
    normal = _share(client, token, "Docs/plan.txt", days="7", note="Normal")[1]
    page = client.get("/links/at?root_key=home&path=Docs/plan.txt").get_data(as_text=True)
    row = page.split(f'data-go-screen="link-{normal["uid"]}"', 1)[1].split("</li>", 1)[0]
    assert "links-days is-urgency-1" in row and "quedan 7 días de 7" in row and "is-urgency-1" in row          # 7 días o menos: amarillo
    # Más de 7 días: su barra, sin raya
    later = _share(client, token, "Docs/plan.txt", days="30", note="Lejos")[1]
    page = client.get("/links/at?root_key=home&path=Docs/plan.txt").get_data(as_text=True)
    row = page.split(f'data-go-screen="link-{later["uid"]}"', 1)[1].split("</li>", 1)[0]
    assert 'class="links-days is-many"' in row and "is-u" not in page.split(f'data-go-screen="link-{later["uid"]}"', 1)[0].rsplit("<li>", 1)[1]
    used_row = page.split(f'data-go-screen="link-{used["uid"]}"', 1)[0].rsplit("<li>", 1)[1] + page.split(f'data-go-screen="link-{used["uid"]}"', 1)[1].split("</li>", 1)[0]
    assert "is-bad" in used_row and "sin descargas (1 de 1)" in used_row


def test_the_public_page_says_what_is_left_and_shows_the_fingerprint(app, sharer, home):
    """La página de un enlace (diseño P6): lo que le queda (tiempo y descargas), quién lo comparte y la huella, solo
    si el índice la tiene y es la del archivo tal como está."""
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    client, token = sharer
    status, data = _share(client, token, "Docs/plan.txt", days="7", max_downloads="10", note="Mira la página 2")
    assert status == 200
    public = app.test_client()
    url = "/s/" + _token(data["url"])
    html = visible(public.get(url).get_data(as_text=True))
    raw = public.get(url).get_data(as_text=True)
    assert 'data-theme="dark"' in raw and 'name="theme"' not in raw         # siempre oscura, sin selector de tema
    for text in ("compartidos de forma segura", "Compartido contigo", "Disponible", "Quedan 10 descargas de 10",
                 "0 hechas", "Mira la página 2", "Enlace privado", "Con fecha de caducidad"):
        assert text in html, text
    assert "Huella" not in html and "Comprobable" not in html     # sin el índice, no hay huella que enseñar

    update_settings(app, finder={"engine": "index", "hash_min_mb": 0}, integrity={"block_enabled": False})
    with app.test_request_context():
        run = maintenance.Run("finder_index", by_hand=True)
        maintenance.run_task(get_db(), settings(), maintenance.find_task("finder_index"), run)
    html = visible(public.get(url).get_data(as_text=True))
    import hashlib
    assert "Huella SHA-256" in html and hashlib.sha256(b"el plan").hexdigest() in html
    (home / "Docs" / "plan.txt").write_text("el plan, cambiado", encoding="utf-8")       # ya no es la de este archivo
    assert "Huella" not in visible(public.get(url).get_data(as_text=True))


def test_the_look_of_the_public_page_is_chosen_in_appearance(app, sharer):
    """Sistema → Apariencia: el texto (la marca, quién lo comparte o ninguno) y el fondo (uno fijo, varios al azar o,
    sin ninguno, el del inicio de sesión)."""
    client, token = sharer
    _status, data = _share(client, token, "Docs/plan.txt")
    public = app.test_client()
    url = "/s/" + _token(data["url"])
    html = public.get(url).get_data(as_text=True)
    assert "is-brand panel-card" in html                                          # de serie: la gemela de la tarjeta
    update_settings(app, branding={"link_layout": "who", "link_art": ["waves"], "link_panel": "band"})
    html = visible(public.get(url).get_data(as_text=True))
    assert "panel-band" in html
    assert "te ha compartido" in html and "<h2>plan.txt</h2>" in html and "img/login-waves.svg" in html
    update_settings(app, branding={"link_layout": "none", "link_art": ["mosaic", "layers"]})
    html = visible(public.get(url).get_data(as_text=True))
    assert "links-public-hello" not in html and "links-public-below" in html and "Enlace privado" in html
    assert "img/login-mosaic.svg" in html or "img/login-layers.svg" in html
    update_settings(app, branding={"link_layout": "brand", "link_art": [], "login_art": "sync"})
    assert "img/login-sync.svg" in public.get(url).get_data(as_text=True)      # ninguno: el del inicio de sesión


def test_the_admin_page_has_its_band_and_now(app, sharer):
    """*Acceso → Enlaces para compartir*: la banda (activos, buzones, descargas) y *Ahora* del periodo, con lo de
    cada día, los que más se usan y lo que ha pasado; naranja si un enlace recibe contraseñas fallidas seguidas."""
    client, token = sharer
    _code, data = _share(client, token, "Docs/plan.txt", password="Clave-larga-1")
    anon = app.test_client()
    t = _token(data["url"])
    csrf = get_csrf(anon, f"/s/{t}")
    for _ in range(3):
        anon.post(f"/s/{t}", data={"_csrf": csrf, "password": "mal"})
    with app.app_context():
        users.update(get_db(), users.get_by_username(get_db(), "ana")["id"], role="admin")
    html = visible(client.get("/admin/settings/links?period=24h").get_data(as_text=True))
    assert 'class="status-bar is-warn" id="links-band"' in html and "1 enlace activo" in html
    assert "3 contraseñas mal en las últimas 24 horas" in html
    assert 'id="links-now"' in html and "Los que más se usan" in html and "3 contraseñas mal en" in html and "plan.txt" in html
    assert "<legend>Ahora</legend>" in html and "<legend>Enlaces</legend>" in html and "<legend>Ajustes</legend>" in html


def test_the_most_used_go_by_file_not_by_link():
    """«Los que más se usan»: tres enlaces al mismo archivo son una fila, con lo de todos y cuántos enlaces tiene."""
    from storageweb.core.links import page as link_page
    rows = [{"root_key": "compartido", "rel": "Codigo/CHANGELOG.md", "is_dir": 0, "mode": "download"} for _ in range(3)]
    rows.append({"root_key": "home", "rel": "ToDo.txt", "is_dir": 0, "mode": "download"})
    used = {"compartido:/Codigo/CHANGELOG.md": {"target_key": "compartido:/Codigo/CHANGELOG.md", "owner": "javi",
                                                "owner_id": 1, "uid": "a", "downloads": 5, "uploads": 0, "last": ""},
            "home:/ToDo.txt": {"target_key": "home:/ToDo.txt", "owner": "javi", "owner_id": 1, "uid": "b",
                               "downloads": 2, "uploads": 0, "last": ""}}
    top = link_page.most_used({"storage": {"shares": []}}, rows, used)
    assert [t["name"] for t in top] == ["CHANGELOG.md", "ToDo.txt"]
    assert top[0]["links"] == 3 and top[0]["parent_target"] == "compartido:/Codigo" and top[0]["download_percent"] == 100
    assert top[1]["download_percent"] == 40 and top[1]["parent_target"] == "home:/"


def test_the_admin_table_searches_filters_and_says_when(app, sharer):
    """La tabla de todos los enlaces: el nombre de quien lo compartió, el archivo con su carpeta, la búsqueda, el tipo,
    la última visita, la caducidad en relativo y «Revocar» solo en los que funcionan."""
    client, token = sharer
    _share(client, token, "Docs/plan.txt")
    _share(client, token, "fuera.txt")
    with app.app_context():
        ana = users.get_by_username(get_db(), "ana")
        users.update(get_db(), ana["id"], role="admin")
        gone = links.list_for_user(get_db(), ana)[0]
        repo.update(get_db(), gone["id"], expires_at="2020-01-01T00:00:00+00:00")
    html = visible(client.get("/admin/settings/links?state=all").get_data(as_text=True))
    assert "Ana López" in html and "<strong>plan.txt</strong>" in html and "home:/Docs" in html
    assert "Última visita" in html and "en 1 semana" in html and "hace " in html
    assert html.count('aria-label="Revocar"') == 1                        # el caducado ya no se revoca (un icono)
    found = visible(client.get("/admin/settings/links?state=all&q=plan").get_data(as_text=True))
    assert "<strong>plan.txt</strong>" in found and "<strong>fuera.txt</strong>" not in found   # en la tabla
    boxes = visible(client.get("/admin/settings/links?state=all&q=&lkind=upload").get_data(as_text=True))
    assert "<strong>plan.txt</strong>" not in boxes and "<strong>fuera.txt</strong>" not in boxes
    assert '<option value="upload" selected>' in boxes                    # el elegido sale marcado (y se recuerda)
    again = client.get("/admin/settings/links").get_data(as_text=True)
    assert '<option value="upload" selected>' in again


def test_the_admin_table_groups_by_file_and_opens_its_links(app, sharer):
    """La vista por archivo (?view=files, se recuerda): una fila por archivo con lo de todos sus enlaces junto; su
    nombre lleva a solo los enlaces de ese archivo (?target=), que vuelven a la vista de enlaces."""
    client, token = sharer
    _share(client, token, "Docs/plan.txt")
    _share(client, token, "Docs/plan.txt")
    _share(client, token, "fuera.txt")
    with app.app_context():
        ana = users.get_by_username(get_db(), "ana")
        users.update(get_db(), ana["id"], role="admin")
        ana_uid = ana["uid"]
    html = visible(client.get("/admin/settings/links?state=all&view=files").get_data(as_text=True))
    assert 'data-table="admin-link-files"' in html and "Compartido por" in html
    assert html.count("<strong data-clip>plan.txt</strong>") == 1      # dos enlaces, una fila
    assert html.count("data-detail-toggle") == 2                       # su desplegable: un enlace por fila, en sus
    assert html.count('<tr data-detail class="links-child is-ok"') == 3  # columnas, con la raya de su estado,
    assert html.count('<tr data-detail class="links-child"') == 2          # y «Solo los enlaces de…»
    assert "target_key=home:/Docs/plan.txt" in html and "· 2 activos" not in html  # todos funcionan: sin «· N activos»
    again = client.get("/admin/settings/links?state=all").get_data(as_text=True)
    assert 'data-table="admin-link-files"' in again                     # se recuerda
    one = visible(client.get(f"/admin/settings/links?state=all&target_key=home:/Docs/plan.txt&owner_uid={ana_uid}").get_data(as_text=True))
    assert 'data-table="admin-links"' in one and "Solo los enlaces de plan.txt" in one
    assert one.count("<strong>plan.txt</strong>") == 2 and "<strong>fuera.txt</strong>" not in one
    assert "data-reorder" in one and "data-resize" in one
    assert one.count('<tr class="is-ok">') == 2                        # la raya del color de su estado
    assert "home:/Docs</span>" in one                                 # el chip: el archivo y su carpeta
    none = visible(client.get("/admin/settings/links?state=all&target_key=home:/no.txt").get_data(as_text=True))
    assert "Ningún enlace coincide" in none and "Nadie ha compartido" not in none


def test_the_admin_table_goes_by_pages_sorted_on_the_server(app, sharer):
    """La tabla de Acceso → Enlaces va por páginas (?page=, ?per_page=) y se ordena entera en el servidor (?sort=&order=,
    th[data-sort-server]): la página 2 sigue el orden de la lista entera; lo que no tiene valor, al final."""
    client, token = sharer
    for path in ("Docs/plan.txt", "fuera.txt", "Docs/sub/dentro.txt"):
        assert _share(client, token, path)[0] == 200
    update_settings(app, tables={"page_sizes": [2, 25], "per_page": 25})
    from tests.helpers import add_user
    add_user(app, "jefa", role="admin")
    boss, _boss_token = signed_in(app, "jefa", create=False, csrf_url=None)
    names = lambda html: re.findall(r"<strong>([^<]+)</strong></a>", html)        # noqa: E731
    base = "/admin/settings/links?state=all&view=links&per_page=2"
    first = visible(boss.get(f"{base}&sort=file&order=asc").get_data(as_text=True))
    assert names(first) == ["dentro.txt", "fuera.txt"]
    assert 'data-sort-server="file"' in first and "is-sticky-head" in first
    assert "1–2 de 3" in first and 'id="admin-links"' in first
    second = visible(boss.get(f"{base}&sort=file&order=asc&page=2").get_data(as_text=True))
    assert names(second) == ["plan.txt"]
    assert names(visible(boss.get(f"{base}&sort=file&order=desc").get_data(as_text=True))) == ["plan.txt", "fuera.txt"]
    # Por archivo, igual (una fila por archivo)
    files = visible(boss.get("/admin/settings/links?state=all&view=files&per_page=2&sort=file&order=desc").get_data(as_text=True))
    assert re.findall(r"<strong data-clip>([^<]+)</strong>", files) == ["plan.txt", "fuera.txt"]


def test_an_admin_opens_the_links_window_of_someone_elses_file(app, sharer):
    """Desde Acceso → Enlaces para compartir, la ventana de los enlaces de un archivo (links.at, la del explorador)
    con ?owner_uid=<uid>: la carpeta personal es la de quien lo compartió, no la del administrador; sin ?owner_uid, la suya
    (vacía). Solo un administrador puede pedir la de otro."""
    from tests.helpers import add_user
    client, token = sharer
    data = _share(client, token, "Docs/plan.txt")[1]
    with app.app_context():
        ana_uid = users.get_by_username(get_db(), "ana")["uid"]
    add_user(app, "jefa", role="admin")
    boss, _boss_token = signed_in(app, "jefa", create=False, csrf_url=None)
    page = boss.get("/admin/settings/links?state=all&view=links").get_data(as_text=True)
    assert "data-links-modal" in page and f"owner_uid={ana_uid}" in page
    assert f'data-link="{data["uid"]}"' in page                                       # abierta en ese enlace
    # Su actividad (la columna Actividad) vuelve aquí con la flecha, no a Mi perfil (?next=; antes solo los borrados)
    import html as _html
    act_href = _html.unescape(re.search(r'href="(/links/[^"]+/activity\?next=[^"]+)"', page).group(1))
    back = re.search(r'class="back-link" href="([^"]+)"', boss.get(act_href).get_data(as_text=True)).group(1)
    assert _html.unescape(back).startswith("/admin/settings/links")
    base = "/links/at?root_key=home&path=Docs/plan.txt"
    modal = boss.get(f"{base}&owner_uid={ana_uid}").get_data(as_text=True)
    assert "Ver y descargar" in modal and f'/links/{data["uid"]}/edit' in modal      # un administrador lo cambia
    assert data["url"] not in modal                                                   # pero no ve su dirección
    assert "no tiene enlaces activos" in boss.get(base).get_data(as_text=True)        # su propia carpeta
    files = boss.get("/admin/settings/links?state=all&view=files").get_data(as_text=True)
    assert f"owner_uid={ana_uid}" in files                                               # home:/ es de cada uno
    one = visible(boss.get(f"/admin/settings/links?state=all&target_key=home:/Docs/plan.txt&owner_uid={ana_uid}").get_data(as_text=True))
    assert one.count("<strong>plan.txt</strong>") == 1
    other = visible(boss.get("/admin/settings/links?state=all&target_key=home:/Docs/plan.txt&owner_uid=x").get_data(as_text=True))
    assert "Ningún enlace coincide" in other                                          # el mismo nombre, de otro
    # Quien no es administrador no pide la de otro: ?owner no cuenta
    assert "no tiene enlaces activos" not in client.get(f"{base}&owner_uid=nadie").get_data(as_text=True)
