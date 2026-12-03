"""Cómo fijar un ajuste fuera de la web (settings/snippets.py): el trozo de config.json, la variable de entorno y
Docker Compose, con las mismas reglas que el cargador."""
import json

from storageweb.settings import snippets
from storageweb.settings.env import env_config, env_name
from storageweb.settings.layers import get_path


def test_config_json_nests_the_path():
    assert json.loads(snippets.config_json("preview.max_mb", 4)) == {"preview": {"max_mb": 4}}
    assert json.loads(snippets.config_json("app_name", "Ñandú")) == {"app_name": "Ñandú"}


def test_env_line_quotes_only_when_needed():
    assert snippets.env_line("preview.max_mb", 4) == "STORAGEWEB_PREVIEW__MAX_MB=4"
    assert snippets.env_line("preview.diagrams", False) == "STORAGEWEB_PREVIEW__DIAGRAMS=false"
    assert snippets.env_line("app_name", "Mi app") == "STORAGEWEB_APP_NAME='Mi app'"
    assert snippets.env_line("app_name", "it's") == "STORAGEWEB_APP_NAME='it'\\''s'"
    assert snippets.env_line("preview.blocked_extensions", ["env", "pem"]) == \
        """STORAGEWEB_PREVIEW__BLOCKED_EXTENSIONS='["env","pem"]'"""


def test_compose_uses_the_short_name_and_quotes():
    text = snippets.compose("network.public_url", "https://a.example")
    assert "STORAGEWEB_PUBLIC_URL: 'https://a.example'" in text and text.startswith("services:")
    assert snippets.aliases("network.public_url") == ["STORAGEWEB_PUBLIC_URL"]
    assert "STORAGEWEB_APP_NAME: 'it''s'" in snippets.compose("app_name", "it's")


def test_kind():
    assert [snippets.kind(v) for v in (True, 3, "x", [], {})] == ["bool", "number", "text", "list", "object"]


def test_what_it_writes_reads_back_the_same():
    """Lo que enseña, leído por el cargador del entorno, da el mismo valor."""
    for path, value in (("preview.max_mb", 4), ("preview.diagrams", False), ("app_name", "Mi app"),
                        ("preview.blocked_extensions", ["env", "pem"])):
        read = env_config({env_name(path): snippets.env_value(value)})
        assert get_path(read, path) == value, path
