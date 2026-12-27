"""Desactivar un token de API (*Sesiones y tokens → Tokens* y la API): una pausa. No vale por ningún sitio, pero no se pierde: al
activarlo vuelve a valer con el mismo secreto, y mientras tanto no cuenta como uno que se usa."""
import pytest

from storageweb.clock import iso_ago
from storageweb.core import apps, blocking, connect, tokens
from storageweb.web.context import get_db, settings
from tests.helpers import U, add_user, api_token, basic_auth, get_user, last_audit, signed_in, visible

PAGE = "/admin/settings/sessions"
JSON = {"Accept": "application/json"}


def _token(app, label="copias"):
    with app.app_context():
        return next(t for t in tokens.list_all(get_db(), ended=True) if t["label"] == label)


def _set(admin, token, what, **data):
    client, csrf = admin
    return client.post(f"{PAGE}/tokens/{token['id']}/{what}", data={"_csrf": csrf, **data}, headers=JSON)


def _api(app, plain):
    return app.test_client().get("/api/v1/roots", headers={"Authorization": f"Bearer {plain}"})


def _dav(app, plain):
    return app.test_client().open("/dav/", method="PROPFIND", headers={**basic_auth("ana", plain), "Depth": "1"})


@pytest.fixture
def ana(app):
    return add_user(app, "ana")


def test_it_stops_and_comes_back_with_the_same_secret(app, admin, ana, monkeypatch):
    offenses = []
    monkeypatch.setattr(blocking, "record_offense", lambda conn, cfg, ip, kind: offenses.append(kind))
    plain = api_token(app, "ana", name="copias")
    assert _api(app, plain).status_code == 200 and _dav(app, plain).status_code == 207
    got = _set(admin, _token(app), "disable", note="  De   vacaciones ")
    assert got.status_code == 200 and got.get_json()["ok"]
    token = _token(app)
    assert token["disabled_at"] and (token["disabled_by"], token["disable_note"]) == ("root", "De vacaciones")
    entry = last_audit(app, "api_token_disabled")
    assert (entry["username"], entry["target"], entry["target_uid"]) == ("root", "ana", U(ana))
    assert entry["detail"] == f'label="copias" prefix={token["prefix"]} owner=ana scope=write note="De vacaciones"'
    refused = _api(app, plain)
    assert refused.status_code == 401 and refused.headers["X-StorageWeb-Reason"] == "token_disabled"
    drive = _dav(app, plain)
    assert drive.status_code == 401 and drive.headers["X-StorageWeb-Reason"] == "token_disabled"
    assert offenses == []                                                   # es suyo: insistir no bloquea su IP
    with app.app_context():
        assert not tokens.still_valid(get_db(), token["id"])                  # una descarga en marcha se corta
    # Otra vez no hace nada: ni otra entrada ni otro motivo
    _set(admin, token, "disable", note="otro")
    assert last_audit(app, "api_token_disabled")["id"] == entry["id"] and _token(app)["disable_note"] == "De vacaciones"
    assert _set(admin, token, "enable", note="Ya ha vuelto").get_json()["ok"]
    assert last_audit(app, "api_token_enabled")["detail"] == f'label="copias" prefix={token["prefix"]} owner=ana scope=write note="Ya ha vuelto"'
    after = _token(app)
    assert (after["disabled_at"], after["disabled_by"], after["disable_note"]) == (None, None, None)
    assert after["expires_at"] == token["expires_at"]
    assert _api(app, plain).status_code == 200 and _dav(app, plain).status_code == 207
    record = visible(admin[0].get(f"{PAGE}/tokens/{token['id']}").get_data(as_text=True))
    assert "«De vacaciones»" in record and "«Ya ha vuelto»" in record         # su historial lo cuenta


def test_its_owner_sees_it_and_can_only_revoke_it(app, admin):
    mine, csrf = signed_in(app, "ana")
    api_token(app, "ana", name="copias")
    _set(admin, _token(app), "disable", note="De vacaciones")
    page = visible(mine.get("/profile/tokens").get_data(as_text=True))
    assert "Desactivado" in page and "De vacaciones" in page and "/rotate" not in page
    token = _token(app)
    mine.post(f"/profile/tokens/{token['id']}/rotate", data={"_csrf": csrf})
    assert _token(app)["revoked_at"] is None and len([t for t in _all(app) if t["label"] == "copias"]) == 1
    with app.app_context():
        assert not connect.reusable(get_db(), get_user(app, "ana"))
    mine.post(f"/profile/tokens/{token['id']}/revoke", data={"_csrf": csrf})
    assert _token(app)["revoked_at"]
    assert _set(admin, _token(app), "enable").get_json()["ok"] is False      # lo que terminó no vuelve


def _all(app):
    with app.app_context():
        return tokens.list_all(get_db(), ended=True)


def test_the_page_says_it_and_the_figures_leave_it_out(app, admin, ana):
    api_token(app, "ana", name="copias")
    with app.app_context():
        get_db().execute("UPDATE api_tokens SET created_at = ?, last_used_at = ?", (iso_ago(days=200), iso_ago(days=190)))
        get_db().commit()
        assert apps.token_rows(get_db(), settings())[0]["state"] == "idle"
        assert tokens.unused_for(get_db(), 90) == 1
    page = admin[0].get(f"{PAGE}?tab=tokens").get_data(as_text=True)
    assert "/disable" in page and "/enable" not in page
    _set(admin, _token(app), "disable")
    with app.app_context():
        assert apps.token_rows(get_db(), settings())[0]["state"] == "disabled"
        assert tokens.unused_for(get_db(), 90) == 0
    page = admin[0].get(f"{PAGE}?tab=tokens").get_data(as_text=True)
    assert "Desactivado" in visible(page) and "/enable" in page and "/disable" not in page


def test_only_an_administrator(app, admin):
    mine, csrf = signed_in(app, "ana")
    api_token(app, "ana", name="copias")
    token = _token(app)
    assert mine.post(f"{PAGE}/tokens/{token['id']}/disable", data={"_csrf": csrf}, headers=JSON).status_code == 403
    assert _token(app)["disabled_at"] is None
    assert _set(admin, {"id": 999}, "disable").status_code == 404


def test_from_the_api(app, admin, ana):
    client, csrf = admin
    plain = api_token(app, "ana", name="copias")
    url = f"/api/v1/admin/tokens/{_token(app)['id']}"
    got = client.patch(url, json={"enabled": False, "note": "Auditoría"}, headers={"X-CSRF-Token": csrf})
    assert got.status_code == 200
    said = got.get_json()
    said = said.get("token", said)
    assert (said["enabled"], said["state"], said["note"]) == (False, "disabled", "Auditoría")
    assert _api(app, plain).status_code == 401
    got = client.patch(url, json={"enabled": True}, headers={"X-CSRF-Token": csrf}).get_json()
    assert got.get("token", got)["enabled"] is True and _api(app, plain).status_code == 200
    assert client.patch(url, json={"enabled": "no"}, headers={"X-CSRF-Token": csrf}).status_code == 400
