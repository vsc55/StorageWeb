"""Funciones auxiliares compartidas por los tests."""
from __future__ import annotations

import base64
import functools
import importlib.util
import os
import re
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path

from werkzeug.security import generate_password_hash

PASSWORD = "contraseña-segura"
ROOT = Path(__file__).resolve().parents[1]  # la raíz del repositorio


APPS: list = []  # las aplicaciones que crea make_app en esta prueba (U y G buscan en la última)


def _public(table: str, x) -> str:
    """Identificador público (``uid``) de un usuario o grupo: de la fila si se pasa una, o buscando su id numérico
    en la última aplicación creada."""
    if hasattr(x, "keys") and "uid" in x.keys():
        return x["uid"]
    from storageweb.web.context import get_db
    with APPS[-1].app_context():
        row = get_db().execute(f"SELECT uid FROM {table} WHERE id = ?", (int(x),)).fetchone()
    assert row is not None, f"{table} {x} no existe"
    return row["uid"]


def U(x) -> str:  # noqa: N802 (corto a propósito: va dentro de las direcciones de las pruebas)
    """Identificador público del usuario (fila o id numérico): el de /admin/users/<uid>."""
    return _public("users", x)


def G(x) -> str:  # noqa: N802
    """Identificador público del grupo (fila o id numérico): el de /admin/groups/<uid>."""
    return _public("groups", x)


def P(name: str) -> str:  # noqa: N802
    """El uid del proveedor de inicio de sesión de prueba ``name`` (OIDC, Entra ID, SAML: un UUID, siempre el mismo
    para ese nombre): los proveedores se identifican por su uid (su clave, oidc-<uid> o saml-<uid>); las pruebas los
    nombran así para leerlas mejor."""
    import uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"storageweb-test-provider:{name}"))


def L(name: str) -> str:  # noqa: N802
    """El uid de la ubicación de prueba ``name`` (un UUID, siempre el mismo para ese nombre): las ubicaciones se
    identifican por su uid, también en config.json; las pruebas las nombran así para leerlas mejor."""
    import uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"storageweb-test-location:{name}"))


def S(name: str) -> str:  # noqa: N802
    """El uid de la carpeta compartida de prueba ``name`` (un UUID, siempre el mismo para ese nombre): las carpetas
    compartidas se identifican por su uid (ADR 0024; su nombre es su dirección); las pruebas las nombran así."""
    import uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"storageweb-test-share:{name}"))


def stored_settings(app, profile: str = "default") -> dict:
    """Los ajustes web guardados del perfil, tal cual (los secretos, cifrados si se guardaron desde la web), con las
    carpetas, ubicaciones y cuotas de grupo de sus tablas (solo si hay)."""
    from storageweb.settings import store
    from storageweb.web.context import get_db
    with app.app_context():
        doc = store.read_doc(get_db(), profile)
        entities = {k: v for k, v in store.read_entities(get_db(), profile).items() if v}
    for section, key in (field.split(".") for field in store.ENTITY_PATHS):
        if key in entities:
            doc.setdefault(section, {})[key] = entities[key]
    return doc


def store_settings(app, doc: dict, profile: str = "default") -> None:
    """Deja los ajustes web del perfil exactamente como ``doc`` (como si los hubiera guardado un admin); las
    carpetas, ubicaciones y cuotas de grupo que traiga van a sus tablas."""
    from storageweb.settings import store
    from storageweb.web.context import get_db
    with app.app_context():
        conn = get_db()
        current = store.read_entities(conn, profile)
        settings_only = {k: dict(v) if isinstance(v, dict) else v for k, v in doc.items()}
        wanted = {}
        for section, key in (field.split(".") for field in store.ENTITY_PATHS):
            wanted[key] = settings_only.get(section, {}).pop(key, {} if key == "group_quotas" else [])
            if not settings_only.get(section, True):
                settings_only.pop(section)
        store.apply_entities(conn, profile, current, wanted, "tests")
        store.put_doc(conn, profile, settings_only, "tests")


def update_settings(app, profile: str = "default", **sections) -> None:
    """Cambia ajustes web: ``update_settings(app, quotas={"enforce": False}, app_name="X")``."""
    current = stored_settings(app, profile)
    for name, value in sections.items():
        if isinstance(value, dict):
            current.setdefault(name, {}).update(value)
        else:
            current[name] = value
    store_settings(app, current, profile)


def deep_update(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_update(base[key], value)
        else:
            base[key] = value
    return base


def PU(username: str) -> str:  # noqa: N802
    """El uid que :func:`add_user` da a la persona de prueba ``username`` (un UUID, siempre el mismo para ese nombre):
    así una prueba la escribe en una carpeta compartida (que nombra a las personas por su uid) antes de crearla."""
    import uuid
    fixed = uuid.uuid5(uuid.NAMESPACE_URL, f"storageweb-test-person:{username}")
    return str(uuid.UUID(bytes=fixed.bytes, version=4))        # con forma de v4, como los que da uids.new()


def add_user(app, username: str, password: str | None = PASSWORD, source: str = "local",
             role: str = "user", **kw) -> int:
    """Crea la cuenta ``username``, con el uid fijo :func:`PU` (en vez de uno aleatorio)."""
    from storageweb.db.repositories import users
    from storageweb.web.context import get_db

    with app.app_context():
        conn = get_db()
        user_id = users.create(conn, username=username, source=source, role=role,
                               password_hash=generate_password_hash(password) if password else None, **kw)
        conn.execute("UPDATE users SET uid = ? WHERE id = ?", (PU(username), user_id))
        conn.commit()
        return user_id


def visible(html: str) -> str:
    """HTML sin el catálogo JSON de textos del JavaScript (contiene textos que no se muestran)."""
    return re.sub(r'<script type="application/json" id="i18n-messages">.*?</script>', "", html, flags=re.S)


def csrf_from(html: str) -> str:
    match = re.search(r'name="csrf-token" content="([^"]+)"', html)
    assert match, "no se encontró el token CSRF en la página"
    return match.group(1)


def get_csrf(client, url: str = "/login") -> str:
    return csrf_from(client.get(url).get_data(as_text=True))


def login(client, username: str, password: str = PASSWORD, next_url: str = ""):
    token = get_csrf(client)
    return client.post("/login", data={"username": username, "password": password,
                                       "_csrf": token, "next": next_url})


def signed_in(app, username: str = "ana", *, csrf_url: str | None = "/f/home/", create: bool = True,
              password: str = PASSWORD, client=None, **user_kw):
    """Crea la cuenta (salvo ``create=False``; ``user_kw`` va a :func:`add_user`), inicia sesión en un cliente nuevo
    (o en ``client``) y lee el token CSRF de ``csrf_url`` (``None``: no visita ninguna página y el token es ``None``).
    Devuelve ``(client, token)``."""
    if create:
        add_user(app, username, password, **user_kw)
    client = client or app.test_client()
    resp = login(client, username, password)
    assert resp.status_code == 302, f"{username} no pudo iniciar sesión"
    return client, (get_csrf(client, csrf_url) if csrf_url else None)


def get_user(app, username: str = "ana"):
    """La fila de ``users`` de ``username`` (o ``None``)."""
    from storageweb.db.repositories import users
    from storageweb.web.context import get_db
    with app.app_context():
        return users.get_by_username(get_db(), username)


def api_token(app, username: str = "ana", *, scope: str = "write", name: str = "dav", days: int = 0) -> str:
    """Crea un token de API de ``username`` y devuelve su valor en claro."""
    from storageweb.core import tokens
    from storageweb.db.repositories import users
    from storageweb.web.context import get_db
    with app.app_context():
        plain, _id = tokens.create(get_db(), users.get_by_username(get_db(), username), label=name, scope=scope,
                                   days=days)
    return plain


def basic_auth(user: str, secret: str) -> dict:
    """Cabecera ``Authorization: Basic`` (WebDAV con usuario y token o contraseña)."""
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()}


def last_audit(app, action: str):
    """La última fila de la auditoría con esa acción (o ``None``)."""
    from storageweb.web.context import get_db
    with app.app_context():
        return get_db().execute("SELECT * FROM audit_log WHERE action = ? ORDER BY id DESC LIMIT 1",
                                (action,)).fetchone()


def last_detail(app, action: str):
    """El ``detail`` de la última fila de la auditoría con esa acción (o ``None``)."""
    row = last_audit(app, action)
    return row["detail"] if row else None


def audit_actions(app, n: int = 20) -> list[str]:
    """Las acciones de los ``n`` últimos eventos de la auditoría, del más reciente al más antiguo."""
    from storageweb.db.repositories import audit
    from storageweb.web.context import get_db
    with app.app_context():
        return [r["action"] for r in audit.recent(get_db(), n)]


def config_file(tmp_path, data: dict, name: str = "config.json") -> Path:
    """Escribe ``data`` como el config.json ``tmp_path / name`` y devuelve su ruta."""
    import json
    path = Path(tmp_path) / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def backup_tar(members: dict[str, bytes], manifest: dict | None = None) -> bytes:
    """Un .tar.gz con forma de copia de seguridad hecho a mano: ``manifest.json`` (si se da) y ``members``."""
    import io
    import json
    import tarfile
    if manifest is not None:
        members = {"manifest.json": json.dumps(manifest).encode(), **members}
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def automatic_backup(app, days: int) -> str:
    """Una copia automática de hace ``days`` días en la carpeta de las copias; devuelve su nombre."""
    from storageweb import __version__
    from storageweb.clock import utcnow
    from storageweb.core import backups
    from storageweb.core.backups import archive
    from storageweb.web.context import boot_config
    with app.app_context():
        folder = backups.backup_dir(boot_config())
    folder.mkdir(parents=True, exist_ok=True)
    at = utcnow() - timedelta(days=days)
    path = folder / f"{archive.PREFIX}{at:%Y%m%d-%H%M%S}{archive.SUFFIX}"
    manifest = {"format": 1, "storageweb_version": __version__, "schema_version": 1, "created_at": at.isoformat()}
    path.write_bytes(backup_tar({"storageweb.db": b"x"}, manifest))
    return path.name


# --------------------------------------------------------------------------- CLI y herramientas

def cli_env(lang: str = "es", **over) -> dict:
    """Entorno para lanzar la CLI en otro proceso: textos en ``lang`` y el paquete de ``src/`` aunque no esté
    instalado. ``over`` cambia variables; con ``None``, la quita."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "STORAGEWEB_LANG": lang,
           "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT / "src"), os.environ.get("PYTHONPATH")]))}
    for key, value in over.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env


def run_cli(config, *args, lang: str = "es", input: str | None = None, env: dict | None = None,
            ok: bool | None = None) -> subprocess.CompletedProcess:
    """``python -m storageweb --config <config> <args>`` en otro proceso. Con ``ok=True`` exige que acabe bien."""
    res = subprocess.run([sys.executable, "-m", "storageweb", "--config", str(config), *args], input=input,
                         capture_output=True, text=True, encoding="utf-8", cwd=ROOT,
                         env=env if env is not None else cli_env(lang))
    if ok:
        assert res.returncode == 0, res.stderr
    return res


def load_tool(relpath: str, name: str | None = None):
    """Carga un script del repositorio (``tools/gen_docs.py``…) como módulo, sin instalarlo."""
    path = ROOT / relpath
    spec = importlib.util.spec_from_file_location(name or path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.cache
def node() -> str | None:
    """Node 18 o posterior de este equipo (tools/nodejs.py: ``STORAGEWEB_NODE``, el PATH…), o ``None``."""
    return load_tool("tools/nodejs.py").find_node(18)


@functools.cache
def browser() -> str | None:
    """Edge o Chrome de este equipo (``findBrowser`` de tools/cdp.mjs, con :func:`node`), o ``None``."""
    return load_tool("tools/nodejs.py").find_browser(node()) if node() else None


@contextmanager
def serve_in_thread(app, threads: int = 4, **options):
    """Sirve ``app`` con Waitress en un hilo, en un puerto libre de 127.0.0.1. Devuelve el puerto. ``options``: las
    de Waitress (p. ej. ``cli.server.waitress_options``, que ya lleva ``threads``)."""
    from waitress.server import create_server

    from storageweb.cli.server import check_bodies
    server = create_server(app, host="127.0.0.1", port=0, **{"threads": threads, **options})
    if "storageweb.receiving" in getattr(app, "extensions", ()):
        check_bodies(server, app)
    closing = threading.Event()

    def run():
        try:
            server.run()
        except OSError:
            if not closing.is_set():   # al cerrar, el select del bucle puede ver el socket ya cerrado
                raise
    threading.Thread(target=run, daemon=True).start()
    try:
        yield server.effective_port
    finally:
        closing.set()
        server.close()


def settings_form(client, section: str = "general") -> dict:
    """Lee el formulario de /admin/settings/<section> tal como lo enviaría el navegador."""
    return page_form(client, f"/admin/settings/{section}")


class _FormReader(HTMLParser):
    """Lo que enviaría el navegador al pulsar «Guardar» en el formulario ``settings-form`` de una página.

    Como el navegador: sin controles desactivados (ni dentro de un ``<fieldset disabled>``), sin el
    contenido de ``<template>``, solo las casillas marcadas y, de cada ``<select>``, la opción elegida
    (o la primera); y también los controles de fuera que lo señalan con ``form="<su id>"`` (Auditoría: el
    formulario va detrás de las pestañas).
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.owned: dict[str, dict[str, list[str]]] = {}     # de quién es cada control: «» = el de ajustes
        self.in_form = False
        self.form_id = None
        self.template = 0
        self.disabled_fieldsets = 0
        self.fieldsets: list[bool] = []
        self.select: dict | None = None
        self.textarea: dict | None = None

    @property
    def data(self) -> dict[str, list[str]]:
        found = {k: list(v) for k, v in self.owned.get("", {}).items()}
        for name, values in self.owned.get(f"#{self.form_id}", {}).items() if self.form_id else ():
            found.setdefault(name, []).extend(values)
        return found

    def _owner(self, a) -> str | None:
        if a.get("form"):
            return "#" + a["form"]
        return "" if self.in_form else None

    def _add(self, owner, name, value):
        self.owned.setdefault(owner, {}).setdefault(name, []).append(value)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and "settings-form" in (a.get("class") or "").split() and "data-watch" in a:
            self.in_form, self.form_id = True, a.get("id")
            return
        if tag == "template":
            self.template += 1
        elif tag == "fieldset":
            disabled = "disabled" in a
            self.fieldsets.append(disabled)
            self.disabled_fieldsets += disabled
        if self.template or self.disabled_fieldsets:
            return
        owner = self._owner(a)
        if owner is None:
            return
        off = "disabled" in a
        if tag == "input" and a.get("name") and not off:
            kind = a.get("type", "text")
            if kind in ("checkbox", "radio"):
                if "checked" in a:
                    self._add(owner, a["name"], a.get("value", "on"))    # value="" se envía vacío, como el navegador
            elif kind not in ("submit", "button", "file", "reset"):
                self._add(owner, a["name"], a.get("value") or "")
        elif tag == "select" and a.get("name") and not off:
            self.select = {"owner": owner, "name": a["name"], "first": None, "chosen": None}
        elif tag == "option" and self.select is not None:
            value = a.get("value", "")
            if self.select["first"] is None:
                self.select["first"] = value
            if "selected" in a:
                self.select["chosen"] = value
        elif tag == "textarea" and a.get("name") and not off:
            self.textarea = {"owner": owner, "name": a["name"], "text": ""}

    def handle_data(self, data):
        if self.textarea is not None:
            self.textarea["text"] += data

    def handle_endtag(self, tag):
        if tag == "form" and self.in_form:
            self.in_form = False
        elif tag == "template" and self.template:
            self.template -= 1
        elif tag == "fieldset" and self.fieldsets:
            self.disabled_fieldsets -= self.fieldsets.pop()
        elif tag == "select" and self.select is not None:
            chosen = self.select["chosen"] if self.select["chosen"] is not None else self.select["first"]
            self._add(self.select["owner"], self.select["name"], chosen or "")
            self.select = None
        elif tag == "textarea" and self.textarea is not None:
            self._add(self.textarea["owner"], self.textarea["name"], self.textarea["text"])
            self.textarea = None


def page_form(client, url: str) -> dict:
    """Lee el formulario de ajustes (``settings-form``) de una página tal como lo enviaría el navegador."""
    reader = _FormReader()
    reader.feed(client.get(url).get_data(as_text=True))
    assert reader.data, f"{url} no tiene formulario de ajustes"
    return reader.data


class Asked(list):
    """Lo pedido a :func:`fake_http`: ``(method, url, body)`` por petición; ``headers``, las cabeceras de cada una."""

    def __init__(self):
        super().__init__()
        self.headers: list[dict] = []


def fake_http(monkeypatch, answer):
    """La red de las pruebas, en su único punto (``storageweb.httpclient.transport``): ``answer(method, url, body)``
    devuelve ``(código, datos)`` o ``(código, datos, cabeceras)`` — un dict o una lista se mandan como JSON, unos
    bytes tal cual — o una excepción (``HTTPFailure``: no hubo respuesta). Devuelve lo pedido (:class:`Asked`)."""
    import json

    from storageweb import httpclient

    asked = Asked()

    def transport(method, url, headers, data, timeout, verify, max_bytes):
        asked.append((method, url, data))
        asked.headers.append(dict(headers))
        got = answer(method, url, data)
        if isinstance(got, Exception):
            raise got
        status, payload, *rest = got
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        return httpclient.Response(status, body, dict(rest[0]) if rest else {})

    monkeypatch.setattr(httpclient, "transport", transport)
    return asked


def audit_log_part(html: str) -> str:
    """De la página de *Seguridad → Auditoría*, solo la pestaña Registro (la tabla y sus filtros): Ahora, en la
    misma página, también nombra sucesos, y detrás de la tabla van los nombres de los datos de un detalle."""
    start = html.index('id="audit-log"')
    return html[start:html.index('id="audit-keys"', start)]


def notify_cfg(**notifications) -> dict:
    """Unos ajustes efectivos mínimos para las notificaciones: los de serie de ``notifications`` con lo que se dé por
    canal (``email={...}`` se combina con el suyo; un valor que no es un dict lo sustituye)."""
    import copy
    from storageweb.settings import DEFAULTS
    cfg = {"app_name": "StorageWeb", "default_locale": "es", "timezone": "UTC", "network": {"public_url": ""},
           "branding": {"primary_color": ""}, "notifications": copy.deepcopy(DEFAULTS["notifications"])}
    for key, value in notifications.items():
        if isinstance(value, dict):
            cfg["notifications"][key].update(value)
        else:
            cfg["notifications"][key] = value
    return cfg


def no_links(page, anchor=""):
    """Para ``delivery``/``render``: sin dirección pública, ningún enlace."""
    return None


def db_user(conn, name="ana", **kw):
    """Una cuenta local creada directamente en la base de datos (tests sin Flask, con ``db_conn``): su fila."""
    from storageweb.db.repositories import users
    return users.get_by_id(conn, users.create(conn, username=name, source="local", **{"role": "user", **kw}))
