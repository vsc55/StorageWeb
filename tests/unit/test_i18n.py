"""Internacionalización sin Flask: idioma activo, catálogos, plurales, formatos."""
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from storageweb import i18n
from storageweb.core.permissions import PERMISSION_LABELS, ROLE_LABELS
from tests.helpers import load_tool

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "src" / "storageweb" / "web" / "templates"


@pytest.fixture
def locale():
    tokens = []

    def _set(code):
        tokens.append(i18n.set_locale(code))
    yield _set
    for token in reversed(tokens):
        i18n.reset_locale(token)


def test_no_text_of_a_page_has_something_the_browser_takes_for_a_tag():
    """En una plantilla, un texto traducido sale sin escapar (puede llevar ``<b>``): un «<token>» o un «<usuario>» que haya que
    leer se lo come el navegador. Va aparte, escapado (``%(user)s``, o un ``<code>`` con ``&lt;``)."""
    text, tag = re.compile(r'(?:_|gettext|ngettext|pgettext)\(\s*(?:"[^"]*",\s*)?"((?:[^"\\]|\\.)*)"'), re.compile(r"</?([A-Za-z][\w-]*)[^>]*>")
    wrong = [f"{path.relative_to(TEMPLATES).as_posix()}: <{name}>" for path in TEMPLATES.rglob("*.html")
             for said in text.findall(path.read_text(encoding="utf-8")) for name in tag.findall(said)
             if name not in ("b", "strong", "em", "i", "code", "kbd", "br", "a", "span")]
    assert not wrong, wrong


@pytest.mark.parametrize("tag, expected", [
    ("es", "es"), ("es-ES", "es"), ("es_MX.UTF-8", "es"), ("EN", "en"), ("en_US.utf8@euro", "en"),
    ("fr", None), ("C", None), ("C.UTF-8", None), ("", None), (None, None),
])
def test_normalize(tag, expected):
    assert i18n.normalize(tag) == expected


def test_from_environment(monkeypatch):
    for var in ("STORAGEWEB_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(var, raising=False)
    assert i18n.from_environment() == i18n.DEFAULT_LOCALE
    monkeypatch.setenv("LANG", "C.UTF-8")
    assert i18n.from_environment() == i18n.DEFAULT_LOCALE
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert i18n.from_environment() == "en"
    monkeypatch.setenv("STORAGEWEB_LANG", "es")
    assert i18n.from_environment() == "es"


def test_unknown_locale_falls_back(locale):
    locale("fr")
    assert i18n.get_locale() == i18n.DEFAULT_LOCALE


def test_gettext_switches_language(locale):
    locale("en")
    assert i18n._("Wrong user name or password.") == "Wrong user name or password."
    locale("es")
    assert i18n._("Wrong user name or password.") == "Usuario o contraseña incorrectos."
    assert i18n._("Folder «%(name)s» created.", name="X") == "Carpeta «X» creada."


def test_untranslated_text_returns_source(locale):
    locale("es")
    assert i18n._("Text that is not in the catalog") == "Text that is not in the catalog"


def test_lazy_labels_follow_active_language(locale):
    locale("es")
    assert str(ROLE_LABELS["admin"]) == "Administrador"
    assert str(PERMISSION_LABELS["upload"]) == "Subir archivos"
    locale("en")
    assert str(ROLE_LABELS["admin"]) == "Administrator"
    assert str(PERMISSION_LABELS["upload"]) == "Upload files"


@pytest.mark.parametrize("num, es, en", [
    (1, "Subido 1 archivo.", "1 file uploaded."),
    (3, "Subidos 3 archivos.", "3 files uploaded."),
])
def test_plurals(locale, num, es, en):
    locale("es")
    assert i18n.ngettext("%(num)d file uploaded.", "%(num)d files uploaded.", num) == es
    locale("en")
    assert i18n.ngettext("%(num)d file uploaded.", "%(num)d files uploaded.", num) == en


def test_format_size(locale):
    locale("es")
    assert i18n.format_size(1536) == "1,5 KB"
    assert i18n.format_size(10) == "10 B"
    locale("en")
    assert i18n.format_size(1536) == "1.5 KB"
    assert i18n.format_size(3 * 1024 ** 3) == "3.0 GB"


def test_format_datetime(locale):
    moment = datetime(2026, 3, 1, 14, 5)
    locale("es")
    es = i18n.format_datetime(moment)
    locale("en")
    en = i18n.format_datetime(moment)
    assert es != en and "14:05" in es and "2:05" in en
    assert i18n.format_datetime(None) == "—"
    assert i18n.format_datetime("2026-03-01T14:05:00+00:00")
    assert i18n.format_datetime("no es una fecha") == "no es una fecha"


@pytest.mark.parametrize("zone", [None, "Europe/Madrid", "Asia/Tokyo"])
@pytest.mark.parametrize("language", i18n.LOCALES)
def test_dates_are_those_of_babel(locale, language, zone):
    """Con los patrones ya preparados (``_datetime_format``) salen igual que pidiéndoselas a Babel."""
    from babel.dates import format_datetime
    locale(language)
    where = ZoneInfo(zone) if zone else timezone.utc
    token = i18n.set_timezone(where)
    try:
        for stamp in (0, 951_782_399, 1_711_846_800, 1_893_455_999):
            when = datetime.fromtimestamp(stamp, timezone.utc)
            for fmt in ("short", "medium", "long"):
                assert i18n.format_datetime(when, fmt) == format_datetime(when.astimezone(where), fmt, locale=language)
    finally:
        i18n.reset_timezone(token)


def test_core_errors_are_translated(locale):
    from storageweb.core.safe_paths import NameNotAllowed, safe_filename

    locale("en")
    with pytest.raises(NameNotAllowed, match="Invalid file name"):
        safe_filename("..")
    locale("es")
    with pytest.raises(NameNotAllowed, match="Nombre de archivo no válido"):
        safe_filename("..")


# --------------------------------------------------------------------------- catálogos

i18n_tool = load_tool("tools/i18n.py", "i18n_tool")


def test_catalogs_complete_and_up_to_date():
    problems = i18n_tool.check()
    assert problems == [], "\n".join(problems[:20]) + "\n(ejecuta: python tools/i18n.py update)"


def test_js_messages_are_in_catalog(locale):
    from storageweb.web.js_messages import JS_MESSAGES, catalog

    locale("es")
    translated = catalog()
    assert set(translated) == set(JS_MESSAGES)
    assert translated["Are you sure?"] == "¿Seguro?"


def test_js_messages_are_all_used():
    """Un texto de la lista que ya no está en ningún script ni plantilla se quita: viaja en cada página para nada."""
    from storageweb.web.js_messages import JS_MESSAGES

    web = TEMPLATES.parent
    used = "\n".join(path.read_text(encoding="utf-8") for path in
                     [*(web / "static" / "js").rglob("*.js"), *TEMPLATES.rglob("*.html")]).replace("\\", "")
    assert [text for text in JS_MESSAGES if text not in used] == []


def test_js_messages_are_translated_on_their_own(locale):
    """Cada texto del JavaScript se encuentra como texto suelto: uno que en el catálogo solo está como singular de un
    plural (ngettext de una plantilla) no se traduce y sale en inglés."""
    from storageweb import i18n
    from storageweb.web.js_messages import catalog

    locale("es")
    missing = []
    i18n.on_missing(missing.append)
    try:
        catalog()
    finally:
        i18n.on_missing(None)
    assert missing == []


_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)
_SPANISH = re.compile(r"[áéíóúñÁÉÍÓÚÑ¿¡]")


@pytest.mark.parametrize("template", sorted(TEMPLATES.rglob("*.html")), ids=lambda p: p.name)
def test_templates_have_no_hardcoded_spanish(template):
    """El texto visible debe pasar por _(): fuera de las etiquetas Jinja no puede quedar español."""
    text = _JINJA.sub("", template.read_text(encoding="utf-8"))
    found = sorted({line.strip() for line in text.splitlines() if _SPANISH.search(line)})
    assert not found, found
