"""El Inicio de cada persona (web/views/home.py, core/home.py): las piezas de serie, guardar su orden, el token que
se crea desde allí, el .vsix de la extensión de VS Code y las novedades de las compartidas."""
import io
import json
import os
import time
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


# --------------------------------------------------------------------------- las piezas nuevas

def test_searches_under_the_box_its_menu_and_its_piece(app):
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    html = _home(client)
    assert "home-again" not in html and "data-finder-history-menu" not in html      # sin historial: nada
    for q in ("presupuesto", "informe ext:pdf"):
        client.get(f"/search?q={q}")
    client.post("/search/history/pin", json={"q": "presupuesto", "on": True},
                headers={"X-CSRF-Token": csrf, "Accept": "application/json"})
    html = _home(client)
    assert 'aria-controls="finder-history-menu"' in html and "files/history-menu.js" in html   # el desplegable
    again = html.split('class="home-again"', 1)[1].split("</div>", 1)[0]
    assert ">presupuesto<" in again and "is-pinned" in again and 'class="hq-key">Extensión' in again
    assert 'data-unless="searches">' in html.replace('data-unless="searches" hidden', "x")   # se ven (sin la pieza)
    client.post("/home/widgets", json={"widgets": ["searches"]}, headers={"X-CSRF-Token": csrf})
    html = _home(client)
    assert _shown(html) == ["searches"] and 'data-unless="searches" hidden' in html        # con la pieza, solo ella
    piece = html.split('id="w-searches"', 1)[1].split("</section>", 1)[0]
    assert piece.index(">presupuesto<") < piece.index(">informe<")                        # la fijada, primero
    # «Solo las fijadas»: la misma lista, con las demás ocultas por su modo (data-mode="pinned")
    client.post("/home/widgets", json={"widgets": ["searches:pinned", "searches"]}, headers={"X-CSRF-Token": csrf})
    html = _home(client)
    assert _shown(html) == ["searches:pinned", "searches"]
    pinned = html.split('id="w-searches-pinned"', 1)
    assert 'data-mode="pinned"' in pinned[1].split(">", 1)[0]
    assert '<li class="is-pinned"><a href="/search?q=presupuesto">' in pinned[1].split("</section>", 1)[0]


def _index(app):
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    with app.test_request_context():
        maintenance.run_task(get_db(), settings(), maintenance.find_task("search_index"),
                             maintenance.Run("search_index", by_hand=True))


def test_tidy_up_your_space_and_inside_my_folder(make_app, tmp_path):
    app = make_app({"storage": {"search_engine": "index", "search_hash_min_mb": 0, "home_quota_mb": 1}})
    home = tmp_path / "data" / "homes" / "ana"            # antes de entrar: la cuota se mide (y se guarda) al abrir
    (home / "Vídeos").mkdir(parents=True)
    (home / "Vídeos" / "grande.mp4").write_bytes(b"v" * 600_000)
    (home / "copia1.bin").write_bytes(b"c" * 120_000)
    (home / "copia2.bin").write_bytes(b"c" * 120_000)
    old = time.time() - 400 * 86400                       # uno que nadie ha cambiado en más de un año
    os.utime(home / "Vídeos" / "grande.mp4", (old, old))
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    _index(app)
    html = _home(client)
    assert 'data-add="tidy"' in html                                      # se ofrece (con el índice)
    inline = html.split('class="home-tidy-inline"', 1)[1].split("</div>", 1)[0]
    assert "grande.mp4" in inline and "Lo que más ocupa" in visible(html)  # cuota por encima del 70 %: en Mi carpeta
    piece = visible(html.split('id="w-tidy"', 1)[1].split("</section>", 1)[0])
    assert "grande.mp4" in piece and "repetidos" in piece and "sin cambios desde hace un año" in piece
    client.post("/home/widgets", json={"widgets": ["space", "tidy"]}, headers={"X-CSRF-Token": csrf})
    assert 'data-unless="tidy" hidden' in _home(client)                   # con la pieza, no se repite en Mi carpeta
    plain, _ = signed_in(make_app({}), "luis", csrf_url=None)
    assert 'data-add="tidy"' not in _home(plain)                          # sin índice, no se ofrece


def test_unfinished_uploads_strip_piece_and_resume_in_the_folder(app):
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    headers = {"X-CSRF-Token": csrf, "Accept": "application/json"}
    started = client.post("/api/uploads", json={"root": "home", "path": "", "name": "grabación.mp4", "size": 1000},
                          headers=headers).get_json()
    client.put(f"/api/uploads/{started['id']}?offset=0", data=b"x" * 250,
               headers={**headers, "Content-Type": "application/octet-stream"})
    html = _home(client)
    strip = visible(html.split('class="home-uploads-strip"', 1)[1].split("</div>", 1)[0])
    assert "1 subida se quedó a medias" in strip and "grabación.mp4 (25 %)" in strip
    assert f"resume={started['id']}" in html and 'data-add="uploads"' in html
    page = visible(client.get(f"/f/home/?resume={started['id']}").get_data(as_text=True))
    assert "Sigue subiendo «grabación.mp4»" in page and "Elegir el archivo" in page          # en su carpeta: elígelo
    other, _ = signed_in(app, "luis", csrf_url=None)
    assert "Sigue subiendo" not in visible(other.get(f"/f/home/?resume={started['id']}").get_data(as_text=True))
    assert client.delete(f"/api/uploads/{started['id']}", headers=headers).status_code == 204
    assert "home-uploads-strip" not in _home(client)


def test_shared_with_you_lately_and_new_in_shared_folders(make_app, tmp_path):
    from tests.helpers import update_settings
    (tmp_path / "proyectos").mkdir()
    (tmp_path / "obra").mkdir()
    share = {"name": "proyectos", "label": "Proyectos", "path": str(tmp_path / "proyectos"), "users": ["*"]}
    app = make_app({"storage": {"shares": [share]}})
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    assert "pill-new" not in _home(client)                                # la primera vez: las de siempre, no nuevas
    update_settings(app, storage={"shares": [share, {"name": "obra", "label": "Obra norte", "path": str(tmp_path / "obra"),
                                                      "users": ["ana"]}]})
    html = _home(client)
    shares = html.split('id="w-shares"', 1)[1].split("</section>", 1)[0]
    assert shares.index("Obra norte") < shares.index("Proyectos") and "pill-new" in shares   # arriba, con «Nueva»
    piece = visible(html.split('id="w-new_shares"', 1)[1].split("</section>", 1)[0])
    assert "Obra norte" in piece and "por su nombre de usuario" in piece and "Proyectos" not in piece
    client.get("/f/obra/")                                                # al abrirla deja de ser nueva
    assert "pill-new" not in _home(client)


def test_my_activity_in_several_modes(app):
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    html = _home(client)
    # Sin elegir: una copia oculta de cada modo, para «Personalizar»; la bandeja la ofrece una vez
    assert all(f'data-key="{k}"' in html for k in ("activity", "activity:chart", "activity:list"))
    assert html.count('data-add="activity"') == 1 and "Solo la gráfica" in html
    resp = client.post("/home/widgets", json={"widgets": ["activity:list", "activity", "activity:nada", "activity:list",
                                                          "activity:chart"]}, headers={"X-CSRF-Token": csrf})
    assert resp.get_json()["widgets"] == ["activity:list", "activity", "activity:chart"]   # una por modo, sin inventados
    html = _home(client)
    assert _shown(html)[:3] == ["activity:list", "activity", "activity:chart"]
    assert 'id="w-activity-list" data-key="activity:list" data-base="activity" data-mode="list"' in html
    chart = html.split('id="w-activity-chart"', 1)[0].rsplit("<section", 1)[1]
    assert "home-span-1" in chart                                                          # solo la gráfica: estrecha
    assert 'data-add="activity" hidden' in html                                            # ya tiene las tres


def test_the_width_of_each_piece(make_app, tmp_path):
    app = _share_app(make_app, tmp_path)
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    resp = client.post("/home/widgets", json={"widgets": ["news@1", "activity:list@1", "dev@1", "space@9", "fav@1",
                                                          "news@3", "space@1"]}, headers={"X-CSRF-Token": csrf})
    # De serie no se guarda el ancho («fav@1»: ya es de una columna); las de tres columnas por dentro, ni con otro
    # ancho; uno que no existe, fuera; la misma pieza dos veces, la primera
    assert resp.get_json()["widgets"] == ["news@1", "activity:list@1", "fav", "space"]
    html = _home(client)
    assert _shown(html) == ["news@1", "activity:list@1", "fav", "space"]
    news = html.split('id="w-news-1"', 1)[0].rsplit("<section", 1)[1]
    assert "home-span-1" in news and 'data-size-set="2"' in html and "Estrecha" in html
    assert "data-size-set" not in html.split('id="w-dev"', 1)[1].split("</section>", 1)[0]     # tres columnas: fijo


def test_in_review_only_for_administrators(make_app, tmp_path):
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    shared = tmp_path / "equipo"
    shared.mkdir()
    (shared / "contrato.pdf").write_bytes(b"original")
    app = make_app({"storage": {"search_engine": "index", "search_hash_min_mb": 0,
                                "shares": [{"name": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]}]}})
    admin, csrf = signed_in(app, "jefa", role="admin", csrf_url="/home")
    user, _ = signed_in(app, "ana", csrf_url=None)

    def run(task):
        with app.test_request_context():
            maintenance.run_task(get_db(), settings(), maintenance.find_task(task), maintenance.Run(task, by_hand=True))

    run("search_index")
    html = _home(admin)
    assert 'data-add="review"' in html and "home-review-alert" not in html     # se ofrece; sin nada, ni aviso
    (shared / "contrato.pdf").write_bytes(b"cambiado fuera")
    stat = (shared / "contrato.pdf").stat()
    os.utime(shared / "contrato.pdf", (stat.st_atime, stat.st_mtime + 5))
    run("integrity_check")
    html = _home(admin)
    alert = visible(html.split('class="home-review-alert', 1)[1].split("</section>", 1)[0])
    assert "1 archivo en cuarentena" in alert and "contrato.pdf" in alert and "Revisar" in alert
    admin.post("/home/widgets", json={"widgets": ["review"]}, headers={"X-CSRF-Token": csrf})
    html = _home(admin)
    alert_tag = html.split('class="home-review-alert', 1)[1].split(">", 1)[0]
    assert _shown(html) == ["review"] and " hidden" in alert_tag                           # con la pieza, solo ella
    assert "archivo que no se puede abrir" in visible(html.split('id="w-review"', 1)[1].split("</section>", 1)[0])
    assert "has-review" in html.split('id="w-review"', 1)[0].rsplit("<section", 1)[1]      # teñida: algo bloqueado
    plain = _home(user)                                                                    # una persona normal: nada
    assert "home-review-alert" not in plain and 'data-add="review"' not in plain


def test_pieces_that_need_attention_are_tinted(make_app, tmp_path):
    app = make_app({"storage": {"home_quota_mb": 1, "quota_enforce": False}})      # (sin cortar la subida de abajo)
    home = tmp_path / "data" / "homes" / "ana"
    home.mkdir(parents=True)
    (home / "grande.bin").write_bytes(b"x" * 1_200_000)                    # cuota pasada
    client, csrf = signed_in(app, "ana", csrf_url="/home")
    with app.app_context():
        from storageweb.web.context import get_db
        audit.log(get_db(), "login_failed", None, username="ana", ip="203.0.113.9")
    headers = {"X-CSRF-Token": csrf, "Accept": "application/json"}
    started = client.post("/api/uploads", json={"root": "home", "path": "", "name": "a.bin", "size": 10},
                          headers=headers).get_json()
    assert started["id"]
    html = _home(client)

    def tag(key):
        return html.split(f'id="w-{key}"', 1)[0].rsplit("<section", 1)[1]

    assert "is-tinted" in tag("space") and "is-severe" in tag("space")    # Mi carpeta: pasada, en rojo
    assert "is-tinted" in tag("activity") and "is-severe" not in tag("activity")   # entradas fallidas: ámbar
    assert "is-info" in tag("uploads")                                    # subidas a medias: azul
    assert "is-tinted" not in tag("fav")                                  # lo demás, normal
