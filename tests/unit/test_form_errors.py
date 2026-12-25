"""Los errores que ve una persona junto a su campo (settings/errors.py): los dos textos de un ConfigError, el técnico
(config.json, la API) y el del formulario, y el campo al que apuntan."""
from __future__ import annotations

import pytest

from storageweb.core.accounts import AccountError
from storageweb.settings.errors import ConfigError, UserError, in_form
from storageweb.settings.fields import in_words, label


def test_a_setting_path_is_said_with_its_visible_name():
    shown = label("network.public_url")
    assert shown != "network.public_url"
    text = in_words("network.public_url tiene que empezar por https://")
    assert text == f"«{shown}» tiene que empezar por https://"


@pytest.mark.parametrize("text", [
    "No se pudo leer config.json", "nas.example.com no responde", "https://nas.example.com/security.audit",
    "/srv/network.public_url/x", "sin nada que cambiar"])
def test_what_is_not_a_setting_stays_as_it_is(text):
    assert in_words(text) == text


def test_config_error_keeps_the_technical_text_apart():
    exc = ConfigError("network.public_url no vale", "network.public_url")
    assert str(exc) == "network.public_url no vale"
    assert exc.message == f"«{label('network.public_url')}» no vale"
    assert ConfigError("técnico", form_message="para la persona").message == "para la persona"


def test_in_form_points_to_the_field_and_drops_what_the_page_already_says():
    with pytest.raises(ConfigError) as caught, in_form("quota_mb", where="Carpeta 'Fotos'", label="Cuota (MB)"):
        raise ConfigError("Carpeta 'Fotos': storage.shares.quota_mb no es un número", "storage.shares.quota_mb")
    assert caught.value.form_field == "quota_mb"
    assert caught.value.message == "«Cuota (MB)» no es un número"
    assert str(caught.value).startswith("Carpeta 'Fotos': storage.shares.quota_mb")


def test_in_form_respects_what_the_error_already_says():
    with pytest.raises(ConfigError) as caught, in_form("path"):
        raise ConfigError("falta", form_field="address", form_message="Falta la dirección")
    assert (caught.value.form_field, caught.value.message) == ("address", "Falta la dirección")


def test_user_errors_say_their_field():
    assert UserError("no").form_field == ""
    assert AccountError("no", form_field="username").form_field == "username"
