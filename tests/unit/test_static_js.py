"""Los JavaScript de la web van partidos por función (el explorador en app.js + js/files/, las listas de etiquetas
en admin/tag-list.js): que ninguno quede sin cargar y que cada página cargue lo que usa."""
import re
from pathlib import Path

import storageweb

WEB = Path(storageweb.__file__).parent / "web"
JS = WEB / "static" / "js"
TEMPLATES = WEB / "templates"

SCRIPT = re.compile(r"filename=['\"](js/[^'\"]+\.js)['\"]")


def _templates():
    return {p: p.read_text(encoding="utf-8") for p in TEMPLATES.rglob("*.html")}


def test_every_script_is_loaded_by_some_page():
    loaded = {m for text in _templates().values() for m in SCRIPT.findall(text)}
    own = {p.relative_to(JS.parent).as_posix() for p in JS.rglob("*.js") if "vendor" not in p.parts}
    assert not own - loaded, f"nadie los carga: {sorted(own - loaded)}"
    assert not loaded - own - {p for p in loaded if p.startswith("js/vendor/")}, "una plantilla carga un JS que no existe"


def test_a_page_with_tag_lists_loads_their_script():
    """Lo carga la propia plantilla o, si es una parte (``{% include %}``), la que la incluye."""
    templates = _templates()
    for path, text in templates.items():
        if "data-list" in text and "js/admin/tag-list.js" not in text:
            name = path.relative_to(TEMPLATES).as_posix()
            parents = [t for t in templates.values() if f'include "{name}"' in t]
            if name.startswith("admin/settings/auth/"):     # la tarjeta de cada método: auth.html la incluye por su clave
                parents += [t for t in templates.values() if 'include ["admin/settings/auth/" ~ m.key' in t]
            assert parents and all("js/admin/tag-list.js" in t for t in parents), (
                f"{path.name} usa data-list sin admin/tag-list.js")


def test_a_live_page_says_which_parts_change():
    """Una página que se pone al día sola toca solo lo que cambia (``live_parts``, static/js/patch.js), sin volver a
    montarse, y está en la prueba de navegador que lo comprueba. El explorador mezcla sus filas (``data-live-merge``) y
    Apariencia es un formulario."""
    others = {"files/browse.html", "admin/settings/appearance/_file_browser.html"}
    pages = {p.relative_to(TEMPLATES).as_posix(): text for p, text in _templates().items() if 'include "_live.html"' in text}
    without = {name for name, text in pages.items() if "set live_parts = " not in text}
    assert without == others, f"no dicen qué partes cambian: {sorted(without - others)}"
    tested = (Path(__file__).parents[1] / "browser" / "live-pages.test.mjs").read_text(encoding="utf-8")
    keys = {name: (Path(name).parent.name if name.endswith("/index.html") else Path(name).stem.strip("_")) for name in set(pages) - others - {"files/trash_item.html"}}
    assert not [name for name, key in keys.items() if key not in tested]


def test_the_file_browser_loads_its_modules_after_the_core():
    scripts = SCRIPT.findall((TEMPLATES / "files/browse.html").read_text(encoding="utf-8"))
    assert scripts[0] == "js/files/app.js", "app.js (crea SW.files) tiene que ir antes que sus módulos"
    assert set(scripts) == {"js/files/app.js", "js/files/upload.js", "js/files/transfer.js", "js/files/listing.js",
                            "js/files/thumbs.js", "js/files/links.js", "js/files/columns.js", "js/files/links-list.js",
                            "js/files/live-merge.js", "js/files/file-about.js"}
    for module in ("transfer", "listing", "thumbs", "links"):
        assert "window.SW.files" in (JS / "files" / f"{module}.js").read_text(encoding="utf-8")
