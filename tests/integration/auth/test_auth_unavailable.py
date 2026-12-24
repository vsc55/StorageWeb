"""Un método de inicio de sesión que no puede funcionar en este servidor (``AuthMethod.unavailable``: PAM en Windows o
sin python-pam) no se puede activar ni configurar: su pestaña solo dice por qué, y guardar la página no toca lo que
tuviera guardado."""
import re
import sys

import pytest

from storageweb import providers
from storageweb.providers.pam import method as pam_method
from tests.helpers import settings_form, signed_in, stored_settings
from tests.sso_helpers import ENTRAID_KEY, entraid_item


def _switch(html: str, key: str) -> str | None:
    """La casilla «Activado» de la tarjeta de ``key`` (``None`` si no la hay)."""
    found = re.search(rf'<input[^>]*name="{key}_enabled"[^>]*>', html)
    return found.group(0) if found else None


def test_pam_says_why_it_is_unavailable(monkeypatch):
    pam = providers.get("pam")
    if sys.platform == "win32":
        assert "Windows" in pam.unavailable()
    else:
        monkeypatch.setattr(pam_method, "available", lambda: False)
        assert "python-pam" in pam.unavailable()
        monkeypatch.setattr(pam_method, "available", lambda: True)
        assert pam.unavailable() is None
    assert providers.get("local").unavailable() is None
    # Un Entra ID (un proveedor de la lista OAuth2 / OIDC) funciona en cualquier servidor
    providers.sync({"auth": {"oidc": {"providers": [entraid_item()]}}})
    try:
        assert providers.get(ENTRAID_KEY).unavailable() is None
    finally:
        providers.sync({"auth": {"oidc": {"providers": []}}})


def test_an_unavailable_method_is_only_explained(make_app, monkeypatch):
    monkeypatch.setattr(type(providers.get("pam")), "unavailable", lambda self: "Solo en Linux y macOS.")
    app = make_app({"auth": {"pam": {"service": "sshd", "allowed_groups": ["ops"]}}})
    client, csrf = signed_in(app, "root", role="admin", csrf_url="/admin/settings/auth")
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    card = html[html.index('id="p-pam"'):html.index("</section>", html.index('id="p-pam"'))]
    assert "No disponible en este servidor" in card and "Solo en Linux y macOS." in card
    assert _switch(html, "pam") is None and 'name="pam_service"' not in html     # nada que activar ni configurar
    assert _switch(html, "local") is not None                                     # los demás, como siempre
    # Su pestaña lleva el porqué (forms.js le pone un icono de prohibido)
    assert 'data-tab-unavailable="No disponible en este servidor. Solo en Linux y macOS."' in html
    # Guardar la página no pisa lo guardado de PAM (sus campos no estaban)
    form = settings_form(client, "auth")
    assert not any(k.startswith("pam_") for k in form)
    client.post("/admin/settings/auth", data={**form, "_csrf": csrf})
    pam = stored_settings(app)["auth"]["pam"]
    assert pam["service"] == "sshd" and pam["allowed_groups"] == ["ops"]


@pytest.mark.skipif(sys.platform == "win32", reason="PAM no se puede activar en Windows (lo rechaza la validación)")
def test_an_enabled_unavailable_method_can_still_be_switched_off(make_app, monkeypatch):
    # Activado y luego falta python-pam: su tarjeta de siempre, con el porqué, y se puede desactivar
    monkeypatch.setattr(type(providers.get("pam")), "unavailable", lambda self: "Falta python-pam.")
    app = make_app({"auth": {"pam": {"enabled": True}}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert " disabled" not in _switch(html, "pam") and "checked" in _switch(html, "pam")
    assert "No disponible en este servidor. Falta python-pam." in html
