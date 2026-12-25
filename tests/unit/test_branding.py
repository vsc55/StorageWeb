"""La marca (core/branding.py, sin Flask): guardar y validar el logo, la imagen del inicio de sesión aparte, y la hoja
de estilo y el color."""
import json

import pytest

from storageweb.core import branding
from storageweb.settings import load_config
from tests.helpers import config_file


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


JPEG = b"\xff\xd8\xff" + b"\0" * 64


def test_logo_save_validate_and_replace(cfg):
    assert branding.save_image(cfg, "logo", "Logo.PNG", PNG) == "logo.png"
    assert branding.save_image(cfg, "logo", "x.svg", b"<?xml version='1.0'?><svg xmlns='http://www.w3.org/2000/svg'/>") == "logo.svg"
    assert sorted(p.name for p in branding.brand_dir(cfg).iterdir()) == ["logo.svg"]
    for name, data in (("x.gif", PNG), ("x.png", b"no-png"), ("x.png", b""), ("x.png", PNG * 10000)):
        with pytest.raises(branding.BrandingError):
            branding.save_image(cfg, "logo", name, data)
    branding.remove_image(cfg, "logo")
    assert list(branding.brand_dir(cfg).iterdir()) == []


def test_login_image_is_separate_from_the_logo_and_allows_more(cfg):
    big = PNG * 10000                                                        # ~720 KB: demasiado para el logo
    assert branding.save_image(cfg, "logo", "l.png", PNG) == "logo.png"
    assert branding.save_image(cfg, "login_image", "Foto.JPEG", JPEG) == "login.jpg"
    assert branding.save_image(cfg, "login_image", "f.png", big) == "login.png"   # sustituye a login.jpg
    assert sorted(p.name for p in branding.brand_dir(cfg).iterdir()) == ["login.png", "logo.png"]
    with pytest.raises(branding.BrandingError):
        branding.save_image(cfg, "login_image", "f.png", PNG * 50000)          # más de 3 MB
    branding.remove_image(cfg, "login_image")
    assert sorted(p.name for p in branding.brand_dir(cfg).iterdir()) == ["logo.png"]


def test_stylesheet_and_color_validation(tmp_path):
    p = config_file(tmp_path, {"branding": {"primary_color": "#AA3300"}}, name="c.json")
    css = branding.stylesheet(load_config(p))
    assert "--primary: #aa3300" in css and "color-mix" in css
    assert "--primary-solid: #aa3300" in css            # los botones y lo que lleva letra encima también
    p.write_text(json.dumps({"branding": {"primary_color": "rojo"}}), encoding="utf-8")
    from storageweb.settings import ConfigError
    with pytest.raises(ConfigError):
        load_config(p)


@pytest.fixture
def cfg(tmp_path):
    return load_config(config_file(tmp_path, {"data_dir": str(tmp_path / "data")}))
