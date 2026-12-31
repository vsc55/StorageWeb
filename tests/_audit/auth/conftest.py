"""Fixtures de la auditoría de autenticación: las de SSO de tests/integration, y el estado en memoria limpio."""
import pytest

from tests.integration.conftest import entraid_app, token_endpoint  # noqa: F401 (fixtures reutilizadas)


@pytest.fixture(autouse=True)
def _clean_memory():
    """Lo que vive en memoria del proceso (caché de WebDAV, reglas de IP) no pasa de un test a
    otro."""
    from storageweb.core import blocking
    from storageweb.web import guards
    blocking.invalidate()
    guards._DAV_CACHE.clear()
    yield
    blocking.invalidate()
    guards._DAV_CACHE.clear()
