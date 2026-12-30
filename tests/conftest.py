"""Fixtures comunes."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests import other_engine
from tests.helpers import deep_update, run_cli, signed_in


@pytest.fixture(autouse=True)
def spanish_locale():
    """Idioma activo fuera de las peticiones (core, CLI en proceso): español, como la configuración de los tests."""
    from storageweb import i18n

    token = i18n.set_locale("es")
    yield
    i18n.reset_locale(token)


@pytest.fixture(autouse=True)
def installed_as_expected(monkeypatch):
    """Lo instalado en esta máquina (componentes que faltan, metadatos de otra versión: un venv a medias) no cambia
    los avisos de los tests; el que prueba ese aviso pone lo suyo en ``diagnostics._installed_state``."""
    from storageweb.core import diagnostics

    monkeypatch.setattr(diagnostics, "_installed_state", lambda: (0, False, 0))


@pytest.fixture(autouse=True)
def roomy_disk(monkeypatch):
    """El disco de esta máquina, medio vacío: si estuviera casi lleno, saldría su aviso en los tests. El que prueba ese
    aviso pone lo suyo en ``server_folders.usage_of``."""
    from storageweb.core import server_folders

    monkeypatch.setattr(server_folders, "usage_of",
                        lambda path: shutil._ntuple_diskusage(200 * 1024**3, 80 * 1024**3, 120 * 1024**3))


@pytest.fixture(autouse=True)
def no_leftover_jobs():
    """Los trabajos y las búsquedas viven en la memoria del proceso (core/jobs.py, core/finder/runs.py), con el id de su
    cuenta:
    las de un test aparecerían en el siguiente, cuya base de datos repite los ids (el test de navegador las vería).
    Tampoco queda el proceso en pausa (``workload.py``): la primera tarea del siguiente esperaría para siempre."""
    from storageweb import workload
    from storageweb.core import jobs, processes, seats
    from storageweb.core.finder import runs

    jobs.clear_cache()
    yield
    jobs.clear_cache()
    processes.clear_cache()
    seats.clear_cache()
    runs.clear_cache()
    workload.clear_cache()


@pytest.fixture(autouse=True)
def no_leftover_providers():
    """Los proveedores de las listas (OIDC, Entra ID, SAML) se registran como métodos al leer unos ajustes
    (``providers.sync``): los de un test no deben quedar para el siguiente (dependería del orden)."""
    yield
    from storageweb import providers

    providers.sync({"auth": {"oidc": {"providers": []}, "saml": {"providers": []}}})


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """Nada sale a internet desde los tests: lo que pasa por ``storageweb.httpclient`` (los proveedores: OSV.dev, PyPI,
    npm, Telegram…, y los canales de aviso) contesta «inalcanzable», salvo al propio equipo (un servidor de prueba) o
    lo que un test ponga con ``tests/helpers.fake_http``."""
    import urllib.parse

    from storageweb import httpclient
    real = httpclient.transport

    def offline(method, url, headers, data, timeout, verify, max_bytes):
        if urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1"):
            return real(method, url, headers, data, timeout, verify, max_bytes)
        raise httpclient.HTTPFailure(f"{urllib.parse.urlsplit(url).hostname}: no internet in the tests")

    monkeypatch.setattr(httpclient, "transport", offline)


@pytest.fixture
def fresh_ipban():
    """Sin las reglas de IP que core/blocking guarda en memoria de otro test (antes y después)."""
    from storageweb.core import blocking
    blocking.invalidate()
    yield
    blocking.invalidate()


@pytest.fixture(autouse=True, scope="session")
def no_leftover_databases():
    """Con otro motor (``tests/other_engine.py``), las bases de las pruebas se borran del servidor al acabar."""
    yield
    other_engine.clean()


@pytest.fixture
def write_config(tmp_path: Path):
    made: dict[str, dict] = {}           # por carpeta de datos: dos aplicaciones con la misma comparten la base

    def _write(overrides: dict | None = None) -> Path:
        cfg = {
            "server": {"behind_proxy": False, "max_request_mb": 5},
            "data_dir": "data",
            "session": {"cookie_secure": False},
            "storage": {"home_template": "data/homes/{username}"},
            # Los tests comprueban los textos en español: se fija explícitamente (por defecto es inglés)
            "default_locale": "es",
            # Las fechas, como se guardan (UTC): las que los tests comprueban no dependen de la zona (de serie, Madrid)
            "timezone": "UTC",
            # En los tests de archivos el rol user tiene todos los permisos; los valores por
            # defecto (sin renombrar/borrar) se prueban aparte
            "permissions": {"user": {p: True for p in ("upload", "download", "mkdir", "rename", "delete")}},
            # La comprobación automática de vulnerabilidades sale a internet: en los tests, nunca sola
            "maintenance": {"schedule": {"vulnerability_check": 0}},
        }
        deep_update(cfg, overrides or {})
        if other_engine.URL and "database" not in cfg:
            if cfg["data_dir"] not in made:
                made[cfg["data_dir"]] = other_engine.new_database(with_tables=True)
            cfg |= made[cfg["data_dir"]]
        path = tmp_path / "config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return path
    yield _write
    if made:
        other_engine.give_back()


class SharedBytecode:
    """Las plantillas compiladas, compartidas por todas las apps de las pruebas (cada prueba crea la suya, y cada app
    las compilaba otra vez: más de la mitad del tiempo de una prueba típica). Es una ``jinja2.BytecodeCache`` en
    memoria; Jinja guarda con cada una la suma de su fuente y la vuelve a compilar si cambia. Todas las apps tienen
    el mismo entorno (las mismas extensiones; las herramientas de desarrollo solo cambian la clase de la plantilla,
    no el código compilado)."""

    def __new__(cls):
        import jinja2

        class Cache(jinja2.BytecodeCache):
            def __init__(self):
                self.codes: dict[str, bytes] = {}

            def load_bytecode(self, bucket):
                code = self.codes.get(bucket.key)
                if code is not None:
                    bucket.bytecode_from_string(code)

            def dump_bytecode(self, bucket):
                self.codes[bucket.key] = bucket.bytecode_to_string()

        return Cache()


@pytest.fixture(autouse=True, scope="session")
def shared_templates():
    """Cada app de las pruebas usa :class:`SharedBytecode` (la pone al preparar sus plantillas), y en ellas una variable
    o una clave que no existe es un error: sin esto sale vacía, y una renombrada a medias no se nota. Lo que puede
    faltar a propósito lo dice la plantilla (``|default``)."""
    from jinja2 import StrictUndefined

    from storageweb.web import templating

    cache = SharedBytecode()
    real = templating.init_templating

    def init_templating(app):
        real(app)
        app.jinja_env.bytecode_cache = cache
        app.jinja_env.undefined = StrictUndefined

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(templating, "init_templating", init_templating)
        yield cache


# El hash de las contraseñas en las pruebas: scrypt (el mismo formato y la misma comprobación), pero con un coste
# pequeño. Con el de serie cada hash tarda ~0,2 s, y cada prueba hace varios (crear la cuenta, entrar; diez códigos
# de recuperación al activar la verificación en dos pasos). ``check_password_hash`` lee el coste del propio hash.
TEST_HASH_METHOD = "scrypt:1024:8:1"
HASHING_MODULES = ("storageweb.providers.local", "storageweb.core.links", "storageweb.core.mfa.recovery")


@pytest.fixture(autouse=True, scope="session")
def cheap_password_hashes():
    import functools
    import importlib

    from werkzeug.security import generate_password_hash

    cheap = functools.partial(generate_password_hash, method=TEST_HASH_METHOD)
    with pytest.MonkeyPatch.context() as patch:
        for name in HASHING_MODULES:
            patch.setattr(importlib.import_module(name), "generate_password_hash", cheap)
        yield


@pytest.fixture
def make_app(write_config):
    """App de prueba. Los ajustes editables van a la base de datos (como si los hubiera guardado un
    admin desde la web) y en config.json solo queda lo de arranque: así se pueden cambiar en los tests.
    Para probar campos bloqueados por config.json, escribe el fichero con ``write_config``."""
    def _make(overrides: dict | None = None):
        from storageweb import create_app
        from storageweb.settings import runtime_part

        path = write_config(overrides)
        data = json.loads(path.read_text(encoding="utf-8"))
        runtime = runtime_part(data)
        path.write_text(json.dumps({k: v for k, v in data.items() if k not in runtime}), encoding="utf-8")
        app = create_app(str(path))
        app.testing = True
        from tests.helpers import APPS, store_settings
        store_settings(app, runtime)  # los ajustes a settings_values; carpetas, ubicaciones y cuotas, a sus tablas
        # Sus proveedores (OIDC, SAML), como al arrancar con ellos guardados: lo que se pruebe sin una petición los ve
        from storageweb import providers
        from storageweb.web.context import settings
        with app.app_context():
            providers.sync(settings())
        APPS.append(app)
        from tests import api_contract
        api_contract.attach(app)        # cada respuesta de la API, como la describe openapi.yaml
        made.append(app)
        return app

    made: list = []
    yield _make
    from tests import empty_texts
    from tests.helpers import APPS
    APPS.clear()                    # si no, quedan todas en memoria, y repasarla para a Python cada vez más segundos
    for app in made:
        app.extensions["storageweb.db_pool"].clear()        # en Windows, un archivo abierto no se puede borrar
    for path in {app.config["SW"]["database"] for app in made}:
        empty_texts.check(path)         # un texto sin valor es NULL, nunca vacío


@pytest.fixture
def app(make_app):
    return make_app()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def db_conn(tmp_path):
    """Conexión SQLite con el esquema aplicado, sin Flask (tests unitarios)."""
    from storageweb.db import connect, migrate

    conn = connect(str(tmp_path / "unit.db"))
    migrate(conn)
    yield conn
    conn.close()
    from tests import empty_texts
    empty_texts.check(tmp_path / "unit.db")


@pytest.fixture
def logged(app, client):
    """Cliente con el usuario 'ana' autenticado. Devuelve (client, csrf_token)."""
    return signed_in(app, "ana", client=client, display_name="Ana López")


@pytest.fixture
def admin(app, client):
    """Cliente con el administrador 'root' autenticado. Devuelve (client, csrf_token)."""
    return signed_in(app, "root", client=client, role="admin")


@pytest.fixture
def cli(write_config):
    """La CLI en otro proceso con el config.json de los tests: ``cli("user-create", "ana", ...)``. Exige que acabe
    bien salvo ``ok=False``; el resto de argumentos van a :func:`tests.helpers.run_cli`."""
    cfg = write_config()

    def run(*args, ok=True, **kw):
        return run_cli(cfg, *args, ok=ok, **kw)
    return run


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "data" / "homes" / "ana"


@pytest.fixture
def pam_simulated():
    """PAM con las cuentas de ejemplo de la simulación (providers/pam.simulate), en Windows y en Linux."""
    from storageweb.providers import pam
    pam.simulate(True)
    yield pam
    pam.simulate(False)
