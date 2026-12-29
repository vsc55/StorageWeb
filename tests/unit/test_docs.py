"""La documentación no se queda atrás respecto al código."""
import ast
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers import load_tool

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

yaml = pytest.importorskip("yaml")

gen_docs = load_tool("tools/gen_docs.py")
docs_redirects = load_tool("tools/docs_redirects.py")
docs_vendor = load_tool("tools/docs_vendor.py")


def test_every_option_is_described():
    from storageweb.settings.fields import FIELDS as DESCRIPTIONS

    documented = gen_docs.documented_keys()
    assert documented - set(DESCRIPTIONS) == set(), "opciones sin entrada en settings/fields/"
    assert set(DESCRIPTIONS) - documented == set(), "descripciones de opciones que ya no existen"


def test_generated_reference_is_up_to_date():
    assert gen_docs.main(["--check"]) == 0, "ejecuta: python tools/gen_docs.py"


def test_openapi_names_real_permissions():
    """El permiso que pide cada operación (``x-permission``) es uno de los que hay."""
    from storageweb.core.permissions import PERMISSIONS
    wrong = []
    for path, item in gen_docs.load_openapi()["paths"].items():
        for method in (m for m in gen_docs.METHODS if m in item):
            says = item[method].get("x-permission", "")
            names = [says] if re.fullmatch(r"[a-z_]+", says) else re.findall(r"[a-z_]+(?= \+ )|(?<= \+ )[a-z_]+", says)
            wrong += [f"{method} {path}: {name}" for name in names if name not in PERMISSIONS]
    assert not wrong, "\n".join(wrong)


def _fields(node: dict, where: str):
    """Cada campo descrito en ``node`` y en lo que lleva dentro: (dónde, el campo)."""
    for name, field in node.get("properties", {}).items():
        yield f"{where}.{name}", field
        yield from _fields(field, f"{where}.{name}")
    for part in (*([node["items"]] if "items" in node else []), *node.get("oneOf", []), *node.get("allOf", [])):
        yield from _fields(part, where)


def _operations():
    for path, item in gen_docs.load_openapi()["paths"].items():
        for method in (m for m in gen_docs.METHODS if m in item):
            yield f"{method.upper()} {path}", item[method], item.get("parameters", [])


def _bodies(op: dict):
    """Lo que se envía y lo que se recibe si va bien: (qué es, su descripción)."""
    yield from ((f"petición {kind}", media) for kind, media in op.get("requestBody", {}).get("content", {}).items())
    for code, answer in op["responses"].items():
        if code.startswith("2"):
            yield from ((f"{code} {kind}", media) for kind, media in answer.get("content", {}).items())


def test_openapi_describes_everything():
    """Ninguna operación, parámetro ni campo se queda sin explicar, y ninguna clave desconocida: en un ``{…}`` de
    YAML, una coma sin comillas parte el texto y el resto pasa a ser otra clave."""
    spec = gen_docs.load_openapi()
    known = {"type", "description", "example", "enum", "items", "properties", "required", "format", "minimum",
             "maximum", "maxLength", "default", "additionalProperties", "oneOf", "allOf", "$ref"}
    fields = [f for name, schema in spec["components"]["schemas"].items() for f in _fields(schema, name)]
    wrong = []
    for where, op, common in _operations():
        wrong += [f"{where}: sin descripción"] if not op.get("description") else []
        wrong += [f"{where}: {p['name']} sin descripción" for p in (*common, *op.get("parameters", []))
                  if "$ref" not in p and not p.get("description")]
        for what, media in _bodies(op):
            fields += _fields(media.get("schema", {}), f"{where} {what}")
    wrong += [f"{where}: sin descripción" for where, field in fields
              if not field.get("description") and "$ref" not in field]
    wrong += [f"{where}: {sorted(set(field) - known)}" for where, field in fields if set(field) - known]
    assert not wrong, "\n".join(wrong)


def test_openapi_examples_are_right():
    """Cada cuerpo JSON tiene su ejemplo, y cumple lo que dice su propia descripción."""
    from tests import api_contract
    spec, wrong = gen_docs.load_openapi(), []
    for where, op, _common in _operations():
        for what, media in _bodies(op):
            if not what.endswith(gen_docs.JSON):
                continue
            example = gen_docs.example_of(spec, media)
            found = ["sin ejemplo"] if example is ... else api_contract.problems(example, media["schema"])
            wrong += [f"{where} {what}: {problem}" for problem in found]
    assert not wrong, "\n".join(wrong)


def test_openapi_matches_routes(app):
    """openapi.yaml describe exactamente la API (/api/v1 y /api/v1/admin, el estado del servicio y el canje de /connect): una ruta
    nueva ahí sin documentar, o una documentada que ya no existe, hace fallar esto. Las rutas de la web (/f/…,
    /download/…, /api/uploads del navegador) no son la API."""
    spec = gen_docs.load_openapi()
    documented = {(path, method.upper()) for path, item in spec["paths"].items()
                  for method in item if method in gen_docs.METHODS}
    actual = set()
    for rule in app.url_map.iter_rules():
        if rule.endpoint.partition(".")[0] not in ("api_v1", "api_v1_admin", "health") and rule.rule != "/connect/token":
            continue
        path = re.sub(r"<(?:[a-z]+:)?([a-z_]+)>", r"{\1}", rule.rule)
        if path.endswith("/{address}/"):            # /files/<address>/ es la raíz de /files/<address>/<path>
            path += "{path}"
        actual |= {(path, m) for m in rule.methods - {"HEAD", "OPTIONS"}}
    assert actual == documented


def test_audit_actions_are_documented():
    # audit.log(conn, "x"), _audit("x") y audit_event("x") (las vistas): las tres formas de registrar una acción
    pattern = re.compile(r"""(?:audit\.log\(\s*[\w()]+,\s*|_audit\(\s*|audit_event\(\s*)["']([a-z_]+)["']""")
    in_code = set()
    for path in (ROOT / "src" / "storageweb").rglob("*.py"):
        in_code |= set(pattern.findall(path.read_text(encoding="utf-8")))
    doc = (DOCS / "referencia" / "auditoria.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `([a-z_]+)` \|", doc, re.M))
    assert in_code, "no se encontraron acciones (¿ha cambiado la forma de llamar a audit.log?)"
    assert in_code - documented == set(), "acciones de auditoría sin documentar"


def _alerts_in_code() -> dict[str, set[str]]:
    """Los avisos que da el código (``alert(tono, clave, …)`` y ``Notice(…)`` de un proveedor): la clave sin lo que
    lleva detrás (``location_failing:…``) → los tonos escritos tal cual."""
    found: dict[str, set[str]] = {}
    for path in (ROOT / "src" / "storageweb").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "alert(" not in text and "Notice(" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call) or len(node.args) < 3:
                continue
            if getattr(node.func, "id", getattr(node.func, "attr", "")) not in ("alert", "Notice"):
                continue
            tone, key = node.args[0], node.args[1]
            key = key.left if isinstance(key, ast.BinOp) else key.values[0] if isinstance(key, ast.JoinedStr) else key
            if isinstance(key, ast.Constant):
                found.setdefault(key.value.split(":")[0], set()).update(
                    c.value for c in ([tone.body, tone.orelse] if isinstance(tone, ast.IfExp) else [tone])
                    if isinstance(c, ast.Constant))
    return found


def test_overview_alerts_are_documented():
    in_code = {**_alerts_in_code(), "quota_over": {"warn"}, "quota_near": {"info"}}       # su clave va en una variable
    rows = re.findall(r"^\| [^|]+ \| `([a-z_]+)(?::…)?` \| ([^|]+) \|",
                      (DOCS / "referencia" / "avisos.md").read_text(encoding="utf-8"), re.M)
    documented = dict(rows)
    assert len(in_code) > 50, "no se encontraron los avisos (¿ha cambiado la forma de darlos?)"
    assert len(rows) == len(documented), "un aviso sale dos veces"
    assert set(in_code) == set(documented)
    words = {"bad": "urgente", "warn": "atención", "info": "informativo"}
    wrong = [f"{key}: {documented[key]}" for key, tones in in_code.items()
             for tone in tones if words[tone] not in documented[key].lower()]
    assert not wrong, "\n".join(wrong)


def test_permissions_are_documented():
    """Las tres columnas de ✔ y ✘ salen de lo que hace el código."""
    from storageweb.core import permissions, tokens
    from storageweb.settings.defaults import DEFAULTS
    every = frozenset(permissions.PERMISSIONS)
    given = (permissions.ADMIN_PERMISSIONS, {p for p, on in DEFAULTS["permissions"]["user"].items() if on},
             permissions.effective_for_root(every, {"read_only": True}), tokens.READ_PERMISSIONS)
    page = (DOCS / "referencia" / "permisos.md").read_text(encoding="utf-8")
    rows = {key: tuple(cell.strip() == "✔" for cell in cells.split("|"))
            for key, cells in re.findall(r"^\| `([a-z_]+)` \| [^|]+ \| ([✔✘ |]+) \|$", page, re.M)}
    assert rows == {p: tuple(p in one for one in given) for p in every}


def test_notifications_are_documented():
    from storageweb.core.notifications.events import EVENTS
    page = (DOCS / "administracion" / "sistema" / "notificaciones.md").read_text(encoding="utf-8")
    rows = {key: default in ("todos", "sí")
            for key, default in re.findall(r"^\| [^|]+ \| `([a-z_]+)` \| (todos|ninguno|sí|no) \|", page, re.M)}
    assert rows == {e.key: e.default for e in EVENTS}


# Cómo se llama cada proveedor en la tabla «De un vistazo» de Integraciones (None: no sale del servidor)
INTEGRATIONS = {"entraid": "Microsoft Entra ID", "hibp": "Have I Been Pwned", "ldap": "LDAP y Active Directory",
                "local": None, "msteams": "Microsoft Teams", "npm": "npm", "oidc": "OpenID Connect", "osv": "OSV.dev",
                "pam": None, "pypi": "PyPI", "saml": "SAML", "smtp": "Correo por SMTP", "telegram": "Telegram",
                "webhook": "Webhook", "wordlists": "Listas de contraseñas comunes"}


def test_integrations_are_documented():
    """Cada servicio de fuera (proveedores, tipos de ubicación y SIEM) tiene su fila en Integraciones, y sale cada
    servidor al que va el código o al que lleva un enlace suyo."""
    from storageweb.core import backends  # noqa: F401 (registra los tipos de ubicación)
    from storageweb.settings import location_types
    from storageweb.settings.defaults import PASSWORD_COMMON_URLS, SMTP_SECURITY, SYSLOG_PORTS
    page = (DOCS / "arquitectura" / "integraciones.md").read_text(encoding="utf-8")
    table = page.split("## De un vistazo")[1].split("\n## ")[0]
    rows = dict(re.findall(r"^\| ([^|]+) \| ([^|]+) \|", table, re.M))
    folder = ROOT / "src" / "storageweb" / "providers"
    found = {p.parent.name for p in folder.glob("*/__init__.py")}
    assert found == set(INTEGRATIONS), "un proveedor nuevo: añade su fila a la página y su nombre a INTEGRATIONS"
    wanted = {name for name in INTEGRATIONS.values() if name} | {"SIEM", "Correo por Microsoft 365"}
    assert not wanted - set(rows), "sin fila en Integraciones"
    types = {f"Ubicación {schema.short_label}" for schema in location_types.all_schemas()}
    assert len(types) >= 6 and not {t for t in types if not any(row.startswith(t) for row in rows)}
    for name, ports in (("Correo por SMTP", SMTP_SECURITY), ("SIEM", SYSLOG_PORTS)):
        assert {str(port) for port in ports.values()} <= set(re.findall(r"\d+", rows[name])), name
    # Las plantillas de los proveedores OpenID Connect llevan direcciones de ejemplo: las explica su página
    code = [p.read_text(encoding="utf-8") for p in folder.rglob("*.py") if p.name != "presets.py"]
    hosts = {host for text in (*code, *(f'"{url}"' for url in PASSWORD_COMMON_URLS))
             for host in re.findall(r"[\"(]https://([a-z0-9.-]+\.[a-z]+)", text)}
    assert {"api.osv.dev", "graph.microsoft.com", "raw.githubusercontent.com"} <= hosts       # que se siguen viendo
    assert not {h for h in hosts if h not in page}


def test_the_security_page_gives_the_real_defaults():
    """La tabla «Lo que depende de la configuración» dice el valor predeterminado de cada ajuste: el de verdad."""
    from storageweb.settings.defaults import DEFAULTS
    page = (DOCS / "arquitectura" / "seguridad.md").read_text(encoding="utf-8")
    table = page.split("## Lo que depende de la configuración")[1].split("\n## ")[0]
    rows = re.findall(r"^\| [^|]+ \| `([a-z_.]+)` \| (?:`([^`]+)`|(vacío))", table, re.M)
    assert len(rows) == len(re.findall(r"^\| [^|]+ \| `", table, re.M)) > 10
    for key, given, empty in rows:
        value = DEFAULTS
        for part in key.split("."):
            value = value[part]
        shown = str(value).lower() if isinstance(value, bool) else str(value)
        assert (value in ("", [])) if empty else shown == given, f"{key}: {value!r}"


class _Loader(yaml.SafeLoader):
    pass


_Loader.add_multi_constructor("tag:yaml.org,2002:python/", lambda loader, suffix, node: None)


def _nav_files(nav) -> set[str]:
    out = set()
    for item in nav:
        if isinstance(item, str):
            out.add(item)
        elif isinstance(item, dict):
            for value in item.values():
                out |= _nav_files(value) if isinstance(value, list) else {value}
    return out


def test_all_pages_in_nav():
    config = yaml.load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"), Loader=_Loader)
    in_nav = _nav_files(config["nav"])
    pages = {p.relative_to(DOCS).as_posix() for p in DOCS.rglob("*.md")}
    # Páginas HTML propias (el explorador de la API): mkdocs las copia tal cual y la navegación las enlaza
    pages |= {p.relative_to(DOCS).as_posix() for p in DOCS.rglob("*.html") if "overrides" not in p.parts}
    assert pages - in_nav == set(), "páginas fuera de la navegación"
    assert in_nav - pages == set(), "la navegación apunta a páginas que no existen"


def test_moved_pages_lead_to_the_new_one(tmp_path, caplog):
    """Las direcciones antiguas (tools/docs_redirects.py) llevan a la página nueva, relativas y con su apartado."""
    assert docs_redirects.redirect_page("a/b.md", "c/index.md")[0] == "a/b/index.html"
    for old, new, url in (("a/b.md", "c/index.md", "../../c/"), ("a/b.md", "a/d.md", "../d/"), ("b.md", "index.md", "../"),
                          ("a/b.md", "c/d.md#uno", "../../c/d/#uno")):
        assert f'href="{url}"' in docs_redirects.redirect_page(old, new)[1]
    docs, site = tmp_path / "docs", tmp_path / "site"
    (docs / "c").mkdir(parents=True)
    (docs / "c" / "d.md").write_text("# D", encoding="utf-8")
    maps = {"vieja.md": "c/d.md", "otra.md": "no-existe.md", "c/d.md": "c/d.md"}
    docs_redirects.on_post_build({"docs_dir": str(docs), "site_dir": str(site), "extra": {"redirect_maps": maps}})
    assert [p.relative_to(site).as_posix() for p in site.rglob("*.html")] == ["vieja/index.html"]
    assert len(caplog.records) == 2 and all(r.name.startswith("mkdocs.") for r in caplog.records)    # --strict los cuenta


def test_the_docs_ask_nothing_to_google_fonts_nor_unpkg():
    """Las letras son las del sistema, y las páginas con diagramas cargan el Mermaid de ``static/vendor/`` antes que el
    programa del tema, que si no lo encuentra lo pide a unpkg.com (tools/docs_vendor.py)."""
    pytest.importorskip("mkdocs")
    config = yaml.load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"), Loader=_Loader)
    assert config["theme"]["font"] is False and "tools/docs_vendor.py" in config["hooks"]
    assert (docs_vendor.VENDOR / "mermaid" / "mermaid.min.js").is_file() and (DOCS / config["extra_css"][0]).is_file()
    page = SimpleNamespace(url="uso/api/")
    assert docs_vendor.on_page_content("<p>Hola</p>", page=page) == "<p>Hola</p>"
    drawn = docs_vendor.on_page_content('<pre class="mermaid"><code>flowchart LR</code></pre>', page=page)
    assert '<script src="../../assets/mermaid/mermaid.min.js"></script>' in drawn


def test_every_admin_page_has_its_help_page():
    """La documentación de la administración sigue sus zonas y páginas: cada pantalla tiene su página (el enlace
    «Ayuda»), que existe, y si apunta a un apartado, el apartado existe."""
    import unicodedata

    from storageweb.web import nav

    def slugify(text: str, sep: str) -> str:      # la de Markdown (toc), que da los anclajes: sin depender de ella
        text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
        return re.sub(rf"[{sep}\s]+", sep, re.sub(r"[^\w\s-]", "", text).strip().lower())

    keys = {nav.OVERVIEW.key, *nav.PAGES}
    assert keys - set(nav.HELP) == set(), "páginas de la administración sin su página en la documentación (nav.HELP)"
    assert set(nav.HELP) - keys == set(), "nav.HELP tiene páginas que ya no existen"
    for key, doc in nav.HELP.items():
        path, _sep, anchor = doc.partition("#")
        page = DOCS / path
        assert page.is_file(), f"{key}: {path} no existe"
        if anchor:
            titles = re.findall(r"^#{2,6} (.+)$", page.read_text(encoding="utf-8"), re.M)
            slugs = {slugify(re.sub(r"[`*_]", "", t), "-") for t in titles}
            assert anchor in slugs, f"{key}: {path} no tiene el apartado #{anchor}"
    assert nav.help_url("users") == nav.DOCS_URL + "administracion/personas/usuarios/"
    assert nav.help_url("overview") == nav.DOCS_URL + "administracion/"
    assert nav.help_url("preview") == nav.DOCS_URL + "administracion/sistema/vista-previa/"
    assert nav.help_url("apps") == nav.DOCS_URL + "administracion/seguridad/aplicaciones/"
