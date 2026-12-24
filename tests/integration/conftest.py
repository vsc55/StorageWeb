"""Fixtures de los tests de integración (aplicación Flask completa)."""
import pytest

from storageweb.core import backends
from storageweb.providers.entraid import oauth2
from tests.fakes import FakeS3
from tests.sso_helpers import base_claims, entraid_auth, entraid_cfg, make_jwt


@pytest.fixture
def s3(monkeypatch):
    """Las ubicaciones S3 hablan con un S3 en memoria (tests/fakes.py); devuelve ese ``FakeS3``."""
    fake = FakeS3()
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "s3", lambda loc: fake)
    backends.clear_clients()
    yield fake
    backends.clear_clients()


@pytest.fixture
def token_endpoint(monkeypatch):
    """Sustituye la llamada HTTP al endpoint de token. Configura .response o .claims."""
    class Endpoint:
        calls: list = []
        response = None
        claims_extra: dict = {}

        def __call__(self, url, data, timeout):
            self.calls.append({"url": url, "data": data, "timeout": timeout})
            if self.response is not None:
                return self.response
            return {"id_token": make_jwt(base_claims(self.nonce, **self.claims_extra)),
                    "access_token": "at", "token_type": "Bearer"}

    ep = Endpoint()
    ep.calls = []
    monkeypatch.setattr(oauth2, "_http_post", ep)
    return ep


@pytest.fixture
def entraid_app(make_app):
    def _make(**entraid):  # la dirección de vuelta sale de la dirección pública
        return make_app({"network": {"public_url": "https://files.ejemplo.com"}, "auth": entraid_auth(**entraid_cfg(**entraid))})
    return _make
