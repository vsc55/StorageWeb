"""La documentación no se queda atrás respecto al código."""
import re
from pathlib import Path

import pytest

from tests.helpers import load_tool

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

yaml = pytest.importorskip("yaml")

gen_docs = load_tool("tools/gen_docs.py")
docs_redirects = load_tool("tools/docs_redirects.py")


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
