"""Validación del id_token en el proveedor OAuth2 (sin red ni Flask)."""
import base64
import time

import pytest

from storageweb.providers import SSOError
from storageweb.providers.entraid.sso import get_sso_library
from storageweb.providers.entraid import oauth2
from storageweb.providers.entraid.common import endpoints
from tests.sso_helpers import CLIENT_ID, TENANT, base_claims, entraid_cfg, make_jwt


def test_decode_jwt_invalid():
    for bad in ["abc", "a.b", "a.!!!.c", f"x.{base64.urlsafe_b64encode(b'[1]').decode()}.y"]:
        with pytest.raises(SSOError):
            oauth2.validate_id_token(bad, entraid_cfg(), "n")
        assert oauth2.unverified_claims(bad) == {}


def test_valid_token():
    claims = oauth2.validate_id_token(make_jwt(base_claims("n")), entraid_cfg(), "n")
    assert claims["oid"] == "oid-juan"


@pytest.mark.parametrize("bad", [
    {"aud": "otra-app"},
    {"iss": "https://login.microsoftonline.com/otro/v2.0"},
    {"exp": -3600},                     # segundos desde ahora, al ejecutarlo: la batería dura más de una hora
    {"exp": "nunca"},
    {"nbf": 3600},
    {"nonce": "otro"},
])
def test_invalid_claims(bad):
    bad = {k: int(time.time()) + v if k in ("exp", "nbf") and isinstance(v, int) else v for k, v in bad.items()}
    with pytest.raises(SSOError):
        oauth2.validate_id_token(make_jwt(base_claims("n", **bad)), entraid_cfg(), "n")


def test_clock_skew_tolerated():
    claims = base_claims("n", exp=int(time.time()) - oauth2.CLOCK_SKEW_SECONDS + 30)
    assert oauth2.validate_id_token(make_jwt(claims), entraid_cfg(), "n")


def test_the_tenant_may_be_written_in_capitals():
    """Microsoft escribe el emisor en minúsculas; el portal y quien lo copia, no siempre."""
    cfg = entraid_cfg(tenant_id="ABCDEF11-2222-3333-4444-555555555555")
    issuer = "https://login.microsoftonline.com/abcdef11-2222-3333-4444-555555555555/v2.0"
    assert oauth2.validate_id_token(make_jwt(base_claims("n", iss=issuer)), cfg, "n")


def test_audience_list_requires_azp():
    cfg = entraid_cfg()
    claims = base_claims("n", aud=[CLIENT_ID, "otra"])
    with pytest.raises(SSOError):
        oauth2.validate_id_token(make_jwt(claims), cfg, "n")
    claims["azp"] = CLIENT_ID
    assert oauth2.validate_id_token(make_jwt(claims), cfg, "n")["oid"] == "oid-juan"


def test_endpoints_from_tenant_and_overrides():
    ep = endpoints(entraid_cfg())
    assert ep["authorize"] == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/authorize"
    assert ep["token"].endswith("/oauth2/v2.0/token")
    custom = endpoints(entraid_cfg(token_url="https://idp/token", issuer="https://idp"))
    assert custom["token"] == "https://idp/token" and custom["issuer"] == "https://idp"


def test_begin_builds_pkce_request():
    url, flow = get_sso_library(entraid_cfg()).begin("https://app/cb")
    assert flow["sso_library"] == "oauth2" and 43 <= len(flow["code_verifier"]) <= 128
    assert "code_challenge_method=S256" in url and f"state={flow['state']}" in url


def test_unknown_provider():
    with pytest.raises(SSOError):
        get_sso_library(entraid_cfg(), "saml")
