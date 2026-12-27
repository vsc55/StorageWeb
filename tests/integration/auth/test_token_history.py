"""El histórico de los tokens de API: uno que termina (revocado, caducado, renovado, de una cuenta eliminada) no vuelve a
valer por ningún sitio, pero se queda con cuándo, quién y por qué, y la auditoría guarda su propia copia del motivo."""
import pytest

from storageweb.clock import iso_ago, now_iso
from storageweb.core import accounts, apps, audit, maintenance, tokens
from storageweb.core.audit.details import value_of
from storageweb.db.repositories import users
from storageweb.web.context import get_db, settings
from tests.helpers import U, add_user, api_token, basic_auth, get_user, last_audit, signed_in, update_settings, visible

PAGE = "/admin/settings/sessions"
JSON = {"Accept": "application/json"}


def _token(app, label):
    with app.app_context():
        return next(t for t in tokens.list_all(get_db(), ended=True) if t["label"] == label)


def _ending(app, label):
    with app.app_context():
        return tokens.ending(_token(app, label), settings()["security"]["api_token_max_days"])


def _works(app, plain, username="ana"):
    """Si entra: por la API, por la unidad de red y como comprobación de una descarga en curso."""
    http = app.test_client()
    api = http.get("/api/v1/roots", headers={"Authorization": f"Bearer {plain}"}).status_code
    dav = http.open("/dav/", method="PROPFIND", headers={**basic_auth(username, plain), "Depth": "1"}).status_code
    assert (api == 200) == (dav == 207)
    return api == 200


def _clean(app):
    with app.app_context():
        maintenance.run_task(get_db(), settings(), maintenance.find_task("token_cleanup"))


def _page(client, **args):
    return visible(client.get(PAGE, query_string={"tab": "tokens", **args}).get_data(as_text=True))


def test_a_revoked_token_stays_with_who_and_why(app, admin):
    client, csrf = admin
    ana = add_user(app, "ana")
    plain = api_token(app, "ana", name="copias")
    token = _token(app, "copias")
    assert _works(app, plain) and "copias" in _page(client)
    url = f"{PAGE}/user/{U(ana)}/tokens/{token['id']}/revoke"
    got = client.post(url, data={"_csrf": csrf, "note": "  Portátil   perdido\r\n en el tren " + "x" * 600}, headers=JSON).get_json()
    assert got["ok"] and not _works(app, plain)
    end = _ending(app, "copias")
    assert (end["kind"], end["reason"], end["by"]) == ("revoked", "admin", "root")
    assert end["note"].startswith("Portátil perdido\nen el tren x") and len(end["note"]) == tokens.NOTE_LENGTH
    entry = last_audit(app, "api_token_revoked")
    assert (entry["target"], entry["target_uid"], entry["username"]) == ("ana", U(ana), "root")
    assert value_of(entry["detail"], "note") == end["note"]                    # su propia copia
    # Otra vez no hace nada: ni otra entrada ni otro motivo
    client.post(url, data={"_csrf": csrf, "note": "otro"}, headers=JSON)
    assert last_audit(app, "api_token_revoked")["id"] == entry["id"] and _ending(app, "copias")["note"] == end["note"]
    with app.app_context():
        with pytest.raises(tokens.TokenError):
            tokens.rotate(get_db(), get_user(app, "ana"), _token(app, "copias"))
        assert not tokens.still_valid(get_db(), token["id"]) and tokens.count_valid(get_db()) == 0
    # La página: de serie no sale; con la casilla, en gris, sin Revocar y con su ficha
    row = f'<tr data-key="{token["id"]}"'
    assert row not in _page(client) and "Mostrar revocados y caducados" in _page(client)
    listed = _page(client, tokens_ended="1")
    assert f'{row} class="is-ended is-revoked"' in listed and "Revocado · " in listed and f"tokens/{token['id']}/revoke" not in listed
    record = visible(client.get(f"{PAGE}/tokens/{token['id']}").get_data(as_text=True))
    assert "Revocado el" in record and "Portátil perdido" in record and "root" in record


def test_the_owner_sees_why_it_ended(app, admin):
    client, csrf = admin
    ana = add_user(app, "ana")
    api_token(app, "ana", name="copias")
    api_token(app, "ana", name="guion")
    client.post(f"{PAGE}/user/{U(ana)}/tokens/{_token(app, 'copias')['id']}/revoke", data={"_csrf": csrf, "note": "Se filtró"})
    hers, her_csrf = signed_in(app, "ana", create=False)
    hers.post(f"/profile/tokens/{_token(app, 'guion')['id']}/revoke", data={"_csrf": her_csrf, "note": "Ya no lo uso"})
    assert _ending(app, "guion")["reason"] == "owner"
    page = visible(hers.get("/profile/tokens").get_data(as_text=True))
    assert "Ver los 2 que terminaron" in page
    assert "Lo revocó un administrador: «Se filtró»" in page and "Lo revocaste tú: «Ya no lo uso»" in page
    assert "Todavía no tienes tokens" in page and "/revoke" not in page


def test_an_expired_token_is_noted_once_and_does_not_come_back(app):
    add_user(app, "ana")
    by_date, by_policy = api_token(app, "ana", name="fecha", days=30), api_token(app, "ana", name="sin fecha")
    ends = iso_ago(hours=3)
    with app.app_context():
        get_db().execute("UPDATE api_tokens SET created_at = ?, expires_at = CASE WHEN label = 'fecha' THEN ? END", (iso_ago(days=45), ends))
        get_db().commit()
    update_settings(app, security={"api_token_max_days": 40})
    assert not _works(app, by_date) and not _works(app, by_policy)            # ya, sin esperar a la tarea
    _clean(app)
    assert (_ending(app, "fecha")["reason"], _ending(app, "fecha")["at"]) == ("date", ends) or _ending(app, "fecha")["reason"] == "max_days"
    end = _ending(app, "sin fecha")
    assert (end["kind"], end["reason"], end["by"]) == ("expired", "max_days", "") and "40" in end["said"]
    with app.app_context():
        noted = [(r["detail"], r["username"], r["target"]) for r in audit.recent(get_db(), limit=20) if r["action"] == "api_token_expired"]
    assert len(noted) == 2 and (f'label="sin fecha" prefix={_token(app, "sin fecha")["prefix"]} owner=ana scope=write reason=max_days', "system", "ana") in noted
    update_settings(app, security={"api_token_max_days": 0})                  # subir el máximo no lo revive
    assert not _works(app, by_policy)
    _clean(app)
    with app.app_context():
        assert sum(r["action"] == "api_token_expired" for r in audit.recent(get_db(), limit=20)) == 2


def test_the_history_is_kept_as_long_as_it_says(app):
    add_user(app, "ana")
    for label in ("viejo", "reciente", "vale"):
        api_token(app, "ana", name=label)
    with app.app_context():
        for label, days in (("viejo", 400), ("reciente", 300)):
            tokens.revoke(get_db(), _token(app, label))
            get_db().execute("UPDATE api_tokens SET revoked_at = ? WHERE label = ?", (iso_ago(days=days), label))
        get_db().commit()

    def labels():
        with app.app_context():
            return {t["label"] for t in tokens.list_all(get_db(), ended=True)}
    update_settings(app, security={"api_token_keep_days": 0})
    _clean(app)
    assert labels() == {"viejo", "reciente", "vale"}                          # 0 = siempre
    update_settings(app, security={"api_token_keep_days": 365})
    _clean(app)
    assert labels() == {"reciente", "vale"}


def test_a_deleted_account_leaves_its_tokens_in_the_history(app, admin):
    client, csrf = admin
    ana = add_user(app, "ana")
    uid = U(ana)
    plain = api_token(app, "ana", name="copias")
    client.post(f"/admin/users/{uid}/delete", data={"_csrf": csrf})
    assert get_user(app, "ana") is None and not _works(app, plain)
    token, end = _token(app, "copias"), _ending(app, "copias")
    assert (token["user_id"], token["username"], token["user_uid"]) == (None, "ana", uid)
    assert (end["reason"], end["by"]) == ("account_deleted", "root")
    entry = last_audit(app, "api_token_revoked")
    assert entry["target_uid"] == uid and entry["detail"].startswith('label="copias" prefix=sw_') and "reason=account_deleted" in entry["detail"]
    for view in ("list", "people"):
        page = _page(client, tokens_ended="1", tokens_view=view)
        assert "cuenta eliminada" in page and f"/admin/users/{uid}" not in page
    record = visible(client.get(f"{PAGE}/tokens/{token['id']}").get_data(as_text=True))
    assert "Se eliminó la cuenta" in record and "Su ficha de usuario" not in record
    # Otra cuenta con el mismo nombre: ni los hereda ni los ve
    with app.app_context():
        again = users.create(get_db(), username="ana", source="local")
        assert tokens.list_for_user(get_db(), again, ended=True) == [] and not _works(app, plain)


def test_the_command_line_deletes_an_account_as_the_web_does(app):
    ana = add_user(app, "ana")
    api_token(app, "ana", name="copias")
    with app.app_context():
        details = accounts.delete_account(get_db(), users.get_by_id(get_db(), ana), None)
    assert len(details) == 1 and details[0].startswith('label="copias" prefix=sw_') and details[0].endswith("reason=account_deleted")


def test_each_record_counts_only_its_own_life(app):
    """Dos tokens seguidos de una persona con el mismo nombre: lo de cada uno, en el suyo."""
    ana = add_user(app, "ana")
    uid = U(ana)
    for days in (20, 5):
        api_token(app, "ana", name="copias")
        with app.app_context():
            conn = get_db()
            newest = tokens.list_all(conn)[0]
            conn.execute("UPDATE api_tokens SET created_at = ? WHERE id = ?", (iso_ago(days=days), newest["id"]))
            conn.executemany("INSERT INTO audit_log (at, username, user_uid, target_uid, action, target, detail) VALUES (?, 'ana', ?, ?, ?, ?, ?)", [
                (iso_ago(days=days), uid, None, "api_token_created", "copias", f"prefix={newest['prefix']}"),
                (iso_ago(days=days - 1), uid, None, "upload", f"home:/{days}.txt", 'size=1 token="copias"')])
            if days == 20:
                tokens.revoke(conn, newest)
                conn.execute("UPDATE api_tokens SET revoked_at = ? WHERE id = ?", (iso_ago(days=10), newest["id"]))
                conn.execute("INSERT INTO audit_log (at, username, user_uid, target_uid, action, target, detail) VALUES (?, 'root', 'r', ?, "
                             "'api_token_revoked', 'ana', ?)", (iso_ago(days=10), uid, f'label="copias" prefix={newest["prefix"]} reason=admin'))
            conn.commit()
    with app.app_context():
        for row in apps.token_rows(get_db(), settings(), ended=True):
            info = apps.token_detail(get_db(), row)
            assert info["operations"] == 1 and [h["kind"] for h in info["history"]] == ["created"]
            assert [r["names"] for r in info["runs"]] == [["20.txt" if row["end"] else "5.txt"]]
        assert now_iso() > apps.token_rows(get_db(), settings())[0]["created_at"]
