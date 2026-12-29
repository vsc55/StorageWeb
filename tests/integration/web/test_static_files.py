"""Los ficheros de static/ (web/static_files.py): su versión en la dirección, guardados por el navegador con la versión
de ahora y sin pasar por la base de datos, los ajustes ni la sesión."""
import os
import re

from storageweb.web import static_files
from storageweb.web.static_files import YEAR_SECONDS
from tests.helpers import add_user, login


def _css(html: str) -> str:
    return re.search(r'href="(/static/css/base\.css\?v=[0-9a-f]+)"', html).group(1)


def test_versioned_and_kept_a_year(app, client):
    add_user(app, "ana")
    login(client, "ana")
    url = _css(client.get("/home").get_data(as_text=True))
    resp = client.get(url)
    assert resp.status_code == 200
    assert resp.cache_control.max_age == YEAR_SECONDS and resp.cache_control.immutable and resp.cache_control.public
    # sin versión o con una que ya no es la de ahora (una página vieja): como antes, preguntando cada vez
    for other in ("/static/css/base.css", "/static/css/base.css?v=0000000000"):
        again = client.get(other)
        assert again.status_code == 200 and again.cache_control.no_cache and not again.cache_control.immutable


def test_the_version_follows_the_file(app, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "static_folder", str(tmp_path))
    monkeypatch.setattr(app, "debug", True)            # en desarrollo se mira cada vez
    monkeypatch.setattr(static_files, "_versions", {})
    monkeypatch.setattr(static_files, "RECHECK_SECONDS", 0)  # sin esperar el segundo de desarrollo
    path = tmp_path / "x.css"
    path.write_text("a{}", encoding="utf-8")
    first = static_files.version(app, "x.css")
    path.write_text("a{color:red}", encoding="utf-8")
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000_000))
    assert first and static_files.version(app, "x.css") not in ("", first)
    assert static_files.version(app, "no-existe.css") == ""


def test_static_never_opens_the_database(app, client, monkeypatch):
    add_user(app, "ana")
    login(client, "ana")
    opened = []
    pool = app.extensions["storageweb.db_pool"]            # de donde sale la conexión de cada petición (context.get_db)
    real = pool.take
    monkeypatch.setattr(pool, "take", lambda *a: opened.append(1) or real(*a))
    for name in ("css/base.css", "js/common.js", "js/ready.js"):
        assert client.get(f"/static/{name}").status_code == 200
    assert not opened
    assert client.get("/home").status_code == 200 and opened          # una página, sí


def test_compiled_templates_are_kept_on_disk(tmp_path, write_config):
    """La caché de plantillas compiladas (templating._bytecode_cache), en <data_dir>/cache/templates: tras pintar una
    página quedan ahí, y otra aplicación (otro arranque) las usa sin compilar. (Las pruebas usan otra, compartida en
    memoria: conftest.shared_templates; aquí se vuelve a poner la de verdad.)"""
    from storageweb import create_app
    from storageweb.web import templating
    path = write_config({})
    app = create_app(str(path))
    templating._bytecode_cache(app)
    with app.test_request_context("/login"):
        app.jinja_env.get_template("auth/login.html")
    assert sorted((tmp_path / "data" / "cache" / "templates").glob("*.cache"))
    again = create_app(str(path))
    templating._bytecode_cache(again)
    compiled = []
    real = again.jinja_env.compile
    again.jinja_env.compile = lambda *a, **k: compiled.append(1) or real(*a, **k)
    with again.test_request_context("/login"):
        again.jinja_env.get_template("auth/login.html")
    assert not compiled
