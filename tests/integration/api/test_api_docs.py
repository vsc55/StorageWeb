"""El explorador de la API (/api/v1/docs) y la especificación que lee (/api/v1/openapi.yaml)."""
import base64
import hashlib
import re
from pathlib import Path

import yaml

from tests.helpers import load_tool, signed_in, update_settings

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "src" / "storageweb" / "web" / "api" / "openapi.yaml"


def test_explorer_for_signed_in_people(app):
    anon = app.test_client()
    assert anon.get("/api/v1/docs").status_code == 302                         # a la entrada
    assert anon.get("/api/v1/openapi.yaml").status_code == 302
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    page = client.get("/api/v1/docs")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "vendor/scalar/standalone.js" in html and "js/api-docs.js" in html
    assert 'data-openapi-url="/api/v1/openapi.yaml"' in html and "data-csrf=" in html
    # Su propia CSP: estilos en línea (los de Scalar), pero scripts y conexiones solo de este servidor
    csp = page.headers["Content-Security-Policy"]
    assert "style-src 'self' 'unsafe-inline'" in csp and "script-src 'self';" in csp
    assert "connect-src 'self'" in csp and "frame-ancestors 'none'" in csp
    spec = client.get("/api/v1/openapi.yaml")
    assert spec.status_code == 200 and spec.mimetype == "application/yaml"
    assert spec.data.replace(b"\r\n", b"\n") == SPEC.read_bytes().replace(b"\r\n", b"\n")
    assert yaml.safe_load(spec.data)["openapi"].startswith("3.")
    # Un token no lo abre (no es la API)
    from tests.helpers import api_token
    token = api_token(app, "ana")
    assert app.test_client().get("/api/v1/openapi.yaml", headers={"Authorization": f"Bearer {token}"}).status_code \
        == 403


def test_explorer_can_be_turned_off(app):
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    assert "Explorar y probar la API" in client.get("/profile/tokens").get_data(as_text=True)
    update_settings(app, security={"api_explorer_enabled": False})
    assert client.get("/api/v1/docs").status_code == 404
    assert client.get("/api/v1/openapi.yaml").status_code == 404
    assert "Explorar y probar la API" not in client.get("/profile/tokens").get_data(as_text=True)


def test_docs_site_explorer_uses_the_vendored_scalar():
    """docs/referencia/explorador.html carga Scalar de jsDelivr: la misma versión que tools/vendor.py y la huella
    (SRI) del fichero copiado. Al actualizar Scalar, este test recuerda cambiar también esa página."""
    vendor = load_tool("tools/vendor.py")
    version = vendor.PACKAGES["scalar"]["version"]
    page = (ROOT / "docs" / "referencia" / "explorador.html").read_text(encoding="utf-8")
    assert f"@scalar/api-reference@{version}/dist/browser/standalone.js" in page
    js = (vendor.VENDOR / "scalar" / "standalone.js").read_bytes()
    sri = "sha384-" + base64.b64encode(hashlib.sha384(js).digest()).decode()
    assert re.search(r'integrity="([^"]+)"', page).group(1) == sri
