"""El Inicio de cada persona (web/views/home.py, core/home.py): las piezas de serie, guardar su orden, el token que
se crea desde allí, el .vsix de la extensión de VS Code y las novedades de las compartidas."""
import io
import json
import zipfile

from storageweb.db.repositories import audit
from tests.helpers import api_token, get_user, last_audit, signed_in, visible


def _home(client) -> str:
    resp = client.get("/home")
    assert resp.status_code == 200
    return resp.get_data(as_text=True)


def _shown(html: str) -> list[str]:
    """Las piezas que se ven, en su orden (las ocultas llevan ``hidden``)."""
    out = []
    for part in html.split('<section class="home-w')[1:]:
        head = part.split(">", 1)[0]
        if " hidden" not in head:
            out.append(head.split('data-key="', 1)[1].split('"', 1)[0])
    return out


def _share_app(make_app, tmp_path):
    (tmp_path / "proyectos").mkdir()
    return make_app({"storage": {"shares": [{"name": "proyectos", "label": "Proyectos",
                                             "path": str(tmp_path / "proyectos"), "users": ["*"]}]}})


def test_root_goes_home_and_the_default_pieces(app):
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    assert client.get("/").location == "/home"
    html = _home(client)
    assert "Hola, ana" in visible(html) and 'href="/home"' in html and 'aria-current="page"' in html
    # Sin compartidas: ni «Carpetas compartidas» ni «Novedades» (Recientes en su lugar)
    assert _shown(html) == ["account", "dev", "space", "recent", "fav"]
    assert 'data-add="devices"' in html and 'data-add="shares"' not in html
    # «Protege tu cuenta»: falta la verificación en dos pasos
    assert "Falta:" in visible(html) and "activa la verificación en dos pasos" in visible(html)


def test_saving_the_pieces_their_order_and_reset(make_app, tmp_path):
    app = _share_app(make_app, tmp_path)
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    assert _shown(_home(client)) == ["account", "dev", "space", "shares", "news", "fav"]
    headers = {"X-CSRF-Token": csrf}
    resp = client.post("/home/widgets", json={"widgets": ["news", "nada", "devices", "space", "news"]}, headers=headers)
    assert resp.status_code == 200 and resp.get_json()["widgets"] == ["news", "devices", "space"]
    assert _shown(_home(client)) == ["news", "devices", "space"]
    assert json.loads(get_user(app)["home_widgets"]) == ["news", "devices", "space"]
    assert last_audit(app, "preference_changed")["detail"] == "home=news,devices,space"
    assert client.post("/home/widgets", json={"widgets": "space"}, headers=headers).status_code == 400
    assert client.post("/home/widgets", json={"widgets": []}, headers=headers).status_code == 200
    assert _shown(_home(client)) == []
    client.post("/home/widgets", json={"reset": True}, headers=headers)
    assert get_user(app)["home_widgets"] is None
    assert _shown(_home(client))[:3] == ["account", "dev", "space"]
    assert client.post("/home/widgets", json={"widgets": ["space"]}).status_code in (400, 403)   # sin CSRF


def test_a_token_made_from_home_is_shown_there_once(app):
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    resp = client.post("/profile/tokens", data={"_csrf": csrf, "name": "Copias", "scope": "write", "days": "30",
                                                "back": "home"})
    assert resp.status_code == 302 and resp.location == "/home#w-dev"
    html = _home(client)
    assert "no se vuelve a enseñar" in visible(html)
    token = html.split('id="home-token" class="mono"', 1)[0].rsplit('value="', 1)[1].split('"', 1)[0]
    assert token.startswith("sw_") and "curl -H &#34;Authorization: Bearer " + token in html
    assert "/api/v1/roots" in html
    assert token not in _home(client)                                       # una sola vez
    assert last_audit(app, "api_token_created")["detail"] == "Copias"


def test_vscode_extension_download_and_connect_link(app):
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    html = _home(client)
    assert 'href="vscode://storageweb.storageweb-sync/connect?server=http%3A%2F%2Flocalhost"' in html
    assert "Aún no está conectada." in visible(html)
    resp = client.get("/home/vscode-extension")
    assert resp.status_code == 200 and resp.mimetype == "application/vsix"
    name = resp.headers["Content-Disposition"].split("filename=", 1)[1].strip('"')
    assert name.startswith("storageweb-sync-") and name.endswith(".vsix") and name in html
    with zipfile.ZipFile(io.BytesIO(resp.data)) as zf:
        assert {"extension.vsixmanifest", "extension/package.json", "extension/src/extension.js"} <= set(zf.namelist())
    assert last_audit(app, "download")["detail"] == f"vscode-extension:{name}"
    # Conectada: un token de la extensión con el nombre del equipo
    api_token(app, "ana", name="Visual Studio Code (PORTATIL-01)")
    assert "Ya conectada en PORTATIL-01" in visible(_home(client))


def test_without_api_tokens_there_is_no_developer_piece(make_app):
    app = make_app({"security": {"api_tokens": False, "webdav": False}})
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    html = _home(client)
    assert 'data-key="dev"' not in html and 'data-key="connect"' not in html
    assert client.get("/home/vscode-extension").status_code == 404


def test_news_from_the_shares_and_my_links(make_app, tmp_path):
    app = _share_app(make_app, tmp_path)
    beto, csrf = signed_in(app, "beto", csrf_url="/f/proyectos/")
    resp = beto.post("/upload/proyectos/", data={"_csrf": csrf, "files": (io.BytesIO(b"x"), "plano.pdf")},
                     content_type="multipart/form-data")
    assert resp.status_code in (200, 302)
    with app.app_context():
        from storageweb.web.context import get_db
        audit.log(get_db(), "upload", "home:/privado.txt", username="carla", detail="1")
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    text = visible(_home(client))
    assert "beto" in text and "Proyectos / plano.pdf" in text
    assert "privado.txt" not in text                  # la carpeta personal de otra persona, nunca
    # Lo de la propia persona no es novedad
    assert "Nada nuevo" in visible(_home(beto))


def test_the_trash_of_the_home_folder_is_read_once(app, monkeypatch):
    """*Espacio* y *Papelera* enseñan lo de la carpeta personal en la papelera: se lee una vez para los dos (un
    administrador, cuya papelera en Inicio es solo esa)."""
    from storageweb.core import trash
    calls = []
    original = trash.place_folders
    monkeypatch.setattr(trash, "place_folders", lambda conn, found: calls.append(found) or original(conn, found))
    client, token = signed_in(app, "jefa", role="admin")
    client.post("/home/widgets", json={"widgets": ["space", "trash"]}, headers={"X-CSRF-Token": token})
    calls.clear()
    html = _home(client)
    assert _shown(html) == ["space", "trash"] and len(calls) == 1
