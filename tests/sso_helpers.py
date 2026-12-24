"""Utilidades para simular Entra ID y otros proveedores en los tests: id_token sin firma y el flujo de entrada; y un
Microsoft de mentira que firma de verdad (una clave RSA de prueba, sus claves públicas como las da
``/discovery/v2.0/keys`` y tokens de acceso RS256 para entrar desde VS Code con la cuenta de Windows,
``providers/entraid/access_token.py``), cuya clave firma también los id_token de los proveedores OIDC simulados."""
import base64
import json
import time
from urllib.parse import parse_qs, urlparse

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from tests.helpers import P

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT_ID = "cid-123"
ISSUER = f"https://login.microsoftonline.com/{TENANT}/v2.0"


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def make_jwt(claims: dict | None = None, **more) -> str:
    """Un id_token (o token de acceso) sin firma de verdad con esos claims: ``make_jwt({...})`` o
    ``make_jwt(roles=[...])``. StorageWeb no comprueba la firma (ADR 0004): solo lee los claims."""
    return f"{b64({'alg': 'RS256', 'typ': 'JWT'})}.{b64({**(claims or {}), **more})}.firma"


def base_claims(expected_nonce: str, **extra) -> dict:
    now = int(time.time())
    claims = {"aud": CLIENT_ID, "iss": ISSUER, "tid": TENANT, "iat": now, "nbf": now,
              "exp": now + 3600, "nonce": expected_nonce, "oid": "oid-juan",
              "preferred_username": "Juan@Contoso.com", "name": "Juan Pérez"}
    claims.update(extra)
    return claims


# El Entra ID de las pruebas: un proveedor de la lista OAuth2 / OIDC (auth.oidc.providers) con la plantilla «entraid»
# e id «entraid»: su clave (origen de las cuentas, dirección de vuelta) es «oidc-entraid»
ENTRAID = P("entraid")          # el uid del Entra ID de las pruebas (un proveedor de la lista OIDC)
ENTRAID_KEY = f"oidc-{ENTRAID}"   # su clave: la del origen de sus cuentas


def entraid_cfg(**extra) -> dict:
    """Sus ajustes (los de un Entra ID: tenant, cliente, secreto…)."""
    cfg = {"enabled": True, "sso_library": "oauth2", "tenant_id": TENANT, "client_id": CLIENT_ID,
           "client_secret": "secreto"}
    cfg.update(extra)
    return cfg


def entraid_item(**extra) -> dict:
    """Su elemento de ``auth.oidc.providers`` (sin ``entraid_cfg``: solo lo que se dé)."""
    return {"uid": ENTRAID, "label": "Entra ID", "preset": "entraid", **extra}


def entraid_auth(**extra) -> dict:
    """El apartado ``auth`` con ese Entra ID: ``{"auth": entraid_auth(tenant_id="t")}``."""
    return {"oidc": {"providers": [entraid_item(**extra)]}}


def entraid_settings(**extra) -> dict:
    """Los ajustes de ese Entra ID validados (con sus valores de serie), como los da el cargador."""
    from storageweb.providers.oidc import method as oidc
    section = {"providers": [entraid_item(**extra)]}
    oidc._validate(section, {})
    return section["providers"][0]


def entraid_section(cfg: dict) -> dict:
    """Sus ajustes en unos ajustes efectivos (``settings()``)."""
    return next(i for i in cfg["auth"]["oidc"]["providers"] if i["uid"] == ENTRAID)


def start_login(client, token_endpoint, next_url=""):
    resp = client.get(f"/auth/{ENTRAID_KEY}/login?next={next_url}")
    assert resp.status_code == 302
    url = urlparse(resp.location)
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    token_endpoint.nonce = q["nonce"]
    return url, q


def finish_login(client, state, **params):
    query = "&".join(f"{k}={v}" for k, v in {"code": "codigo", "state": state, **params}.items())
    return client.get(f"/auth/{ENTRAID_KEY}/callback?{query}")


def sso_login(client, token_endpoint, next_url="", **claims):
    """Inicio de sesión completo con Entra ID: el id_token lleva ``claims`` además de los de :func:`base_claims`
    (sin ``claims``, solo esos). Devuelve la respuesta de la vuelta (``/auth/oidc-entraid/callback``)."""
    token_endpoint.claims_extra = claims
    _, q = start_login(client, token_endpoint, next_url)
    return finish_login(client, q["state"])


# --------------------------------------------------------------------------- tokens firmados de verdad

VSCODE = "aebc6443-996d-45c2-90f0-388ff96faa56"     # el cliente de Microsoft de VS Code
KID = "clave-de-prueba"
SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)    # una firma que no corresponde


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _int(value: int) -> str:
    return _b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))


def jwks() -> dict:
    """Las claves públicas (la de :data:`SIGNING_KEY`), como las da un proveedor."""
    numbers = SIGNING_KEY.public_key().public_numbers()
    return {"keys": [{"kty": "RSA", "use": "sig", "kid": KID, "n": _int(numbers.n), "e": _int(numbers.e)}]}


def signed(body: dict, *, kid: str = KID, alg: str = "RS256", key=None) -> str:
    """Un JWT con ``body`` firmado con la clave de prueba (``key=OTHER_KEY`` para una firma que no corresponde)."""
    head = _b64(json.dumps({"alg": alg, "typ": "JWT", "kid": kid}).encode())
    payload = _b64(json.dumps(body).encode())
    signature = (key or SIGNING_KEY).sign(f"{head}.{payload}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{payload}.{_b64(signature)}"


def desktop_claims(**extra) -> dict:
    """Los de un token de acceso v2 de Microsoft para StorageWeb pedido por VS Code."""
    now = int(time.time())
    found = {"aud": CLIENT_ID, "iss": ISSUER, "tid": TENANT, "iat": now, "nbf": now, "exp": now + 3600,
             "oid": "oid-juan", "preferred_username": "Juan@Contoso.com", "name": "Juan Pérez",
             "scp": "access_as_user", "azp": VSCODE, "ver": "2.0"}
    found.update(extra)
    return found


def desktop_token(*, kid: str = KID, alg: str = "RS256", key=None, **extra) -> str:
    """Ese token de acceso, firmado (:func:`signed`)."""
    return signed(desktop_claims(**extra), kid=kid, alg=alg, key=key)


def fake_microsoft(monkeypatch) -> list:
    """Las claves públicas de Microsoft salen de aquí, no de internet; devuelve la lista de direcciones pedidas."""
    from storageweb.providers.entraid import access_token
    asked: list = []

    def request(method, url, **_kw):
        asked.append(url)
        return 200, jwks()
    monkeypatch.setattr(access_token, "_request", request)
    access_token.clear_cache()
    return asked
