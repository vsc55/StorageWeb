"""Hablar con un proveedor OpenID Connect: su descubrimiento (``.well-known/openid-configuration``), sus claves de
firma (JWKS), el canje del código por los tokens, el id_token (firma, emisor, destinatario, caducidad, nonce) y los
datos de la persona (userinfo). Todo por :mod:`storageweb.httpclient`.

A diferencia de Entra ID (ADR 0004), aquí **se comprueba la firma** del id_token con las claves del proveedor: el
emisor lo escribe quien administra y puede ser cualquiera. Algoritmos: RS256/384/512, PS256/384/512, ES256/384 y,
firmado con el secreto del cliente, HS256/384/512; nunca ``none``.

El descubrimiento y las claves se guardan en memoria (una hora y un día); un proveedor que no contesta no se vuelve a
preguntar hasta pasado ``RETRY_AFTER_SECONDS``. La página de ajustes nunca conecta al abrirse: lo que enseña es lo último que se
supo (:func:`last_check`)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import urllib.parse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from ... import httpclient
from ...clock import now_iso
from ...text import b64url_decode, pkce_challenge
from ..base import BASE_SCOPES, SSOError

WELL_KNOWN = "/.well-known/openid-configuration"
DISCOVERY_CACHE_SECONDS = 3600
KEYS_CACHE_SECONDS = 24 * 3600
REFRESH_EVERY_SECONDS = 300          # una clave desconocida vuelve a pedir las claves, como mucho cada 5 minutos
RETRY_AFTER_SECONDS = 60             # un proveedor que no contestó no se vuelve a preguntar hasta pasado este tiempo
CLOCK_SKEW_SECONDS = 300
FLOW_MAX_AGE_SECONDS = 600
MAX_TOKEN = 32_000

_HASHES = {"256": hashes.SHA256, "384": hashes.SHA384, "512": hashes.SHA512}
_CURVES = {"P-256": (ec.SECP256R1, 32), "P-384": (ec.SECP384R1, 48), "P-521": (ec.SECP521R1, 66)}

_lock = threading.Lock()
_documents: dict[str, tuple[float, dict]] = {}     # emisor → (cuándo, el documento de descubrimiento)
_keys: dict[str, tuple[float, dict]] = {}          # jwks_uri → (cuándo, {kid: jwk})
_failed: dict[str, float] = {}                     # dirección → cuándo falló
_checks: dict[str, dict] = {}                      # emisor → lo último que se supo ({"ok", "at", "error", …})


def clear_cache() -> None:
    """Olvida lo guardado (tests, restaurar una copia)."""
    with _lock:
        _documents.clear()
        _keys.clear()
        _failed.clear()
        _checks.clear()


def scopes_for(section: dict) -> list[str]:
    """Los permisos que se piden: los de OpenID Connect (``openid profile email``) y los suyos; los de un proveedor que
    solo es OAuth2 (``openid`` falso: GitHub), solo los suyos."""
    out = list(BASE_SCOPES) if section.get("openid", True) else []
    for scope in section.get("scopes") or []:
        if scope not in out:
            out.append(scope)
    return out


def _note(issuer: str, **found) -> None:
    with _lock:
        _checks[issuer] = {"at": now_iso(), **found}


def last_check(issuer: str) -> dict | None:
    """Lo último que se supo del descubrimiento de ``issuer`` (sin conectar): ``{"ok", "at", "error"?, "document"?}``."""
    with _lock:
        return _checks.get((issuer or "").strip())


def _get_json(url: str, timeout: float) -> dict:
    """GET de JSON; :class:`SSOError` (``unreachable``, ``http_error``, ``invalid_response``) si no se puede."""
    found = httpclient.fetch_json(url, timeout=timeout)
    if not found["ok"]:
        error = found["error"]
        code = "unreachable" if error == "unreachable" else ("invalid_response" if error == "not_json" else "http_error")
        raise SSOError(code, found.get("detail") or (f"HTTP {found['status']}" if "status" in found else error))
    if not isinstance(found["data"], dict):
        raise SSOError("invalid_response", "the answer is not a JSON object")
    return found["data"]


def discover(issuer: str, timeout: float = 10, *, fresh: bool = False) -> dict:
    """El documento de descubrimiento del emisor (guardado :data:`DISCOVERY_CACHE_SECONDS`). :class:`SSOError` si no contesta,
    no es OpenID Connect o dice ser de otro emisor."""
    issuer = (issuer or "").strip()
    if not issuer.lower().startswith(("https://", "http://")):
        raise SSOError("invalid_issuer", "the issuer must be an https:// address")
    now = time.monotonic()
    with _lock:
        cached = _documents.get(issuer)
        failed = _failed.get(issuer)
    if cached is not None and not fresh and now - cached[0] < DISCOVERY_CACHE_SECONDS:
        return cached[1]
    if failed is not None and not fresh and now - failed < RETRY_AFTER_SECONDS:
        raise SSOError("unreachable", "the provider did not answer a moment ago")
    try:
        doc = _get_json(issuer.rstrip("/") + WELL_KNOWN, timeout)
        if not doc.get("authorization_endpoint") or not doc.get("token_endpoint"):
            raise SSOError("invalid_response", "the discovery document has no authorization or token endpoint")
        # OpenID Connect Discovery §4.3: el emisor del documento es exactamente el configurado (con o sin la «/» final)
        if str(doc.get("issuer") or "").rstrip("/") != issuer.rstrip("/"):
            raise SSOError("invalid_issuer", f"the document is of another issuer: {doc.get('issuer')}")
    except SSOError as exc:
        with _lock:
            _failed[issuer] = time.monotonic()
        _note(issuer, ok=False, error=exc.code, detail=exc.description[:200])
        raise
    with _lock:
        _documents[issuer] = (time.monotonic(), doc)
        _failed.pop(issuer, None)
    _note(issuer, ok=True, document=summary(doc))
    return doc


def summary(doc: dict) -> dict:
    """Lo que interesa enseñar de un documento de descubrimiento."""
    return {"issuer": doc.get("issuer", ""), "authorize": doc.get("authorization_endpoint", ""),
            "token": doc.get("token_endpoint", ""), "userinfo": doc.get("userinfo_endpoint", ""),
            "logout": doc.get("end_session_endpoint", ""), "jwks": doc.get("jwks_uri", ""),
            "algorithms": list(doc.get("id_token_signing_alg_values_supported") or []),
            "scopes": list(doc.get("scopes_supported") or []), "claims": list(doc.get("claims_supported") or []),
            "auth_methods": list(doc.get("token_endpoint_auth_methods_supported") or []),
            "frontchannel": bool(doc.get("frontchannel_logout_supported"))}


def endpoints(section: dict, *, with_discovery: bool = True) -> dict:
    """Las direcciones del proveedor: las escritas en sus ajustes y, para las que faltan, las de su descubrimiento
    (sin ``with_discovery``, solo si ya se tiene). ``{"issuer", "authorize", "token", "userinfo", "jwks", "logout",
    "auth_methods"}``."""
    doc: dict = {}
    overrides = {k: section.get(f"{k}_url") or "" for k in ("authorize", "token", "userinfo", "jwks", "logout")}
    # Sin descubrimiento si tiene escritas las que necesita: entrar y el token (y, con OpenID Connect, las claves para
    # comprobar el id_token; un proveedor que solo es OAuth2 no tiene id_token ni descubrimiento: GitHub)
    oauth2_only = not section.get("openid", True)
    if not (overrides["authorize"] and overrides["token"]) or not (overrides["jwks"] or oauth2_only):
        if with_discovery:
            doc = discover(section["issuer"], float(section.get("timeout_seconds") or 15))
        else:
            with _lock:
                cached = _documents.get((section.get("issuer") or "").strip())
            doc = cached[1] if cached else {}
    found = summary(doc) if doc else {}
    return {"issuer": found.get("issuer") or section.get("issuer", ""),
            **{k: overrides[k] or found.get(k, "") for k in overrides},
            "auth_methods": found.get("auth_methods", [])}


# --------------------------------------------------------------------------- las claves y la firma

def _jwks(url: str, timeout: float, *, refresh: bool = False) -> dict:
    """Las claves de firma del proveedor, por su ``kid``, con caché. ``refresh``: se busca una que no está, así que
    se vuelven a pedir, pero no más de una vez cada ``REFRESH_EVERY_SECONDS``: un token inventado no puede hacer que
    se pregunte sin parar.

    Si acaba de fallar se usan las que había; sin ninguna, ``SSOError``."""
    now = time.monotonic()
    with _lock:
        cached = _keys.get(url)
        failed = _failed.get(url)
    if cached is not None and now - cached[0] < (REFRESH_EVERY_SECONDS if refresh else KEYS_CACHE_SECONDS):
        return cached[1]
    if failed is not None and now - failed < RETRY_AFTER_SECONDS:
        if cached is not None:
            return cached[1]
        raise SSOError("unreachable", "the signing keys could not be read a moment ago")
    try:
        found = _get_json(url, timeout).get("keys")
    except SSOError:
        with _lock:
            _failed[url] = time.monotonic()
        raise
    keys = {}
    for i, k in enumerate(found if isinstance(found, list) else []):
        if isinstance(k, dict) and k.get("kty") in ("RSA", "EC") and k.get("use", "sig") == "sig":
            keys[str(k.get("kid") or f"#{i}")] = k
    if not keys:
        with _lock:
            _failed[url] = time.monotonic()
        raise SSOError("no_keys", "the provider published no signing keys")
    with _lock:
        _keys[url] = (time.monotonic(), keys)
        _failed.pop(url, None)
    return keys


def _int(value: str) -> int:
    return int.from_bytes(b64url_decode(value), "big")


def _check_signature(alg: str, jwk: dict | None, secret: str, signed: bytes, signature: bytes) -> None:
    """Comprueba la firma de un token: vuelve sin más si es buena y, si no, ``SSOError``. ``signed`` es lo firmado
    (``cabecera.cuerpo``). Con ``HS…`` la clave es el secreto de la aplicación; con las demás, ``jwk``, que tiene que
    ser del tipo que pide ``alg``. ``none`` no se acepta."""
    family, size = alg[:2], alg[2:]
    digest = _HASHES.get(size)
    if digest is None:
        raise SSOError("invalid_signature", f"unsupported algorithm {alg}")
    try:
        if family == "HS":
            if not secret:
                raise SSOError("invalid_signature", "an HMAC-signed token needs the client secret")
            expected = hmac.new(secret.encode("utf-8"), signed, getattr(hashlib, f"sha{size}")).digest()
            if not hmac.compare_digest(expected, signature):
                raise SSOError("invalid_signature", "the signature does not match")
            return
        if jwk is None:
            raise SSOError("invalid_signature", "no key of the provider signs it")
        if family in ("RS", "PS") and jwk.get("kty") == "RSA":
            key = rsa.RSAPublicNumbers(_int(jwk["e"]), _int(jwk["n"])).public_key()
            pad = (padding.PKCS1v15() if family == "RS"
                   else padding.PSS(mgf=padding.MGF1(digest()), salt_length=digest().digest_size))
            key.verify(signature, signed, pad, digest())
            return
        if family == "ES" and jwk.get("kty") == "EC" and jwk.get("crv") in _CURVES:
            curve, length = _CURVES[jwk["crv"]]
            key = ec.EllipticCurvePublicNumbers(_int(jwk["x"]), _int(jwk["y"]), curve()).public_key()
            if len(signature) != 2 * length:
                raise SSOError("invalid_signature", "bad ECDSA signature length")
            der = encode_dss_signature(int.from_bytes(signature[:length], "big"),
                                       int.from_bytes(signature[length:], "big"))
            key.verify(der, signed, ec.ECDSA(digest()))
            return
    except (InvalidSignature, KeyError, ValueError, TypeError) as exc:
        raise SSOError("invalid_signature", "the signature does not match") from exc
    raise SSOError("invalid_signature", f"the key does not fit the algorithm {alg}")


def verify_id_token(token: str, section: dict, endpoints: dict, nonce: str) -> dict:
    """Los claims del id_token si lo firmó el proveedor y es para esta aplicación, ahora y en este inicio de sesión
    (emisor, destinatario, azp, exp/nbf con :data:`CLOCK_SKEW_SECONDS`, nonce); :class:`SSOError` si no."""
    parts = str(token or "").split(".")
    if len(parts) != 3 or len(token) > MAX_TOKEN:
        raise SSOError("invalid_id_token", "malformed JWT")
    try:
        header = json.loads(b64url_decode(parts[0]))
        claims = json.loads(b64url_decode(parts[1]))
        signature = b64url_decode(parts[2])
    except (ValueError, TypeError) as exc:
        raise SSOError("invalid_id_token", "the JWT cannot be decoded") from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise SSOError("invalid_id_token", "malformed JWT")
    alg = str(header.get("alg") or "")
    if alg[:2] not in ("RS", "PS", "ES", "HS"):
        raise SSOError("invalid_signature", f"unsupported algorithm {alg or 'none'}")
    jwk = None
    if alg[:2] != "HS":
        if not endpoints.get("jwks"):
            raise SSOError("no_keys", "the provider has no signing keys (jwks_uri)")
        timeout = float(section.get("timeout_seconds") or 15)
        kid = header.get("kid")
        keys = _jwks(endpoints["jwks"], timeout)
        if kid is None and len(keys) == 1:
            jwk = next(iter(keys.values()))
        else:
            jwk = keys.get(str(kid)) or _jwks(endpoints["jwks"], timeout, refresh=True).get(str(kid))
    _check_signature(alg, jwk, section.get("client_secret") or "", f"{parts[0]}.{parts[1]}".encode("ascii"),
                     signature)

    if str(claims.get("iss") or "").rstrip("/") != str(endpoints.get("issuer") or "").rstrip("/"):
        raise SSOError("invalid_issuer", f"unexpected issuer: {claims.get('iss')}")
    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if section["client_id"] not in audiences:
        raise SSOError("invalid_audience", "the token is not for this application")
    if len(audiences) > 1 and claims.get("azp") not in (None, section["client_id"]):
        raise SSOError("invalid_audience", "azp does not match")
    now = time.time()
    try:
        exp = float(claims["exp"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SSOError("invalid_id_token", "exp is missing") from exc
    if exp < now - CLOCK_SKEW_SECONDS:
        raise SSOError("token_expired", "the token expired")
    if float(claims.get("nbf", 0) or 0) > now + CLOCK_SKEW_SECONDS:
        raise SSOError("token_not_yet_valid", "the token is not valid yet")
    if not nonce or not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SSOError("invalid_nonce", "nonce does not match")
    return claims


# --------------------------------------------------------------------------- el flujo

def begin(section: dict, redirect_uri: str) -> tuple[str, dict]:
    """La dirección del proveedor (Authorization Code + PKCE S256) y el ``flow`` que se guarda en la sesión."""
    found = endpoints(section)
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(64)
    params = {"client_id": section["client_id"], "response_type": "code", "redirect_uri": redirect_uri,
              "scope": " ".join(scopes_for(section)), "state": state, "nonce": nonce,
              "code_challenge": pkce_challenge(verifier), "code_challenge_method": "S256"}
    if section.get("prompt"):
        params["prompt"] = section["prompt"]
    sep = "&" if "?" in found["authorize"] else "?"
    flow = {"state": state, "nonce": nonce, "code_verifier": verifier, "redirect_uri": redirect_uri,
            "created": int(time.time())}
    return f"{found['authorize']}{sep}{urllib.parse.urlencode(params)}", flow


def _token(section: dict, endpoints: dict, data: dict) -> dict:
    """El canje en el endpoint de token. El secreto va en el cuerpo (``client_secret_post``) salvo que el proveedor
    solo admita ``client_secret_basic``; sin secreto, un cliente público (solo PKCE)."""
    headers = {"Accept": "application/json"}
    secret = section.get("client_secret") or ""
    methods = endpoints.get("auth_methods") or []
    if secret and methods and "client_secret_post" not in methods and "client_secret_basic" in methods:
        raw = f"{urllib.parse.quote(section['client_id'], safe='')}:{urllib.parse.quote(secret, safe='')}"
        headers["Authorization"] = "Basic " + base64.b64encode(raw.encode("utf-8")).decode("ascii")
    elif secret:
        data = {**data, "client_secret": secret}
    try:
        answer = httpclient.fetch(endpoints["token"], form=data, headers=headers,
                                  timeout=float(section.get("timeout_seconds") or 15))
    except httpclient.HTTPFailure as exc:
        raise SSOError("network_error", str(exc)) from exc
    try:
        found = answer.json()
    except ValueError as exc:
        raise SSOError("http_error" if not answer.ok else "invalid_response",
                       f"HTTP {answer.status} from the token endpoint") from exc
    if not isinstance(found, dict):
        raise SSOError("invalid_response", "the token endpoint did not answer an object")
    if "error" in found or not answer.ok:
        raise SSOError(str(found.get("error") or "http_error"), str(found.get("error_description") or "")[:300])
    return found


def userinfo(section: dict, endpoints: dict, access_token: str) -> dict:
    """Los datos de la persona del endpoint userinfo, con el token de acceso; ``{}`` si no hay endpoint."""
    if not endpoints.get("userinfo") or not access_token:
        return {}
    try:
        answer = httpclient.fetch(endpoints["userinfo"], headers={"Authorization": f"Bearer {access_token}",
                                                                  "Accept": "application/json"},
                                  timeout=float(section.get("timeout_seconds") or 15))
        found = answer.json() if answer.ok else None
    except (httpclient.HTTPFailure, ValueError) as exc:
        raise SSOError("userinfo_failed", str(exc)[:200]) from exc
    if not isinstance(found, dict):
        raise SSOError("userinfo_failed", "the userinfo endpoint did not answer an object")
    return found


def complete(section: dict, flow: dict, args: dict, wanted: tuple[str, ...]) -> dict:
    """Valida la vuelta del proveedor y devuelve los claims de la persona: los del id_token y, si falta alguno de
    ``wanted`` (los claims de nombre, correo y grupos) o no hay id_token (OAuth2 sin OpenID Connect), los de userinfo
    (que tiene que ser de la misma persona: el mismo ``sub``)."""
    if not hmac.compare_digest(str(args.get("state", "")), str(flow.get("state", ""))):
        raise SSOError("invalid_state", "state does not match")
    if time.time() - flow.get("created", 0) > FLOW_MAX_AGE_SECONDS:
        raise SSOError("flow_expired", "the sign-in expired")
    if args.get("error"):
        raise SSOError(str(args["error"])[:80], str(args.get("error_description", ""))[:300])
    code = args.get("code")
    if not code:
        raise SSOError("missing_code", "no authorization code")
    found = endpoints(section)
    token = _token(section, found, {"grant_type": "authorization_code", "client_id": section["client_id"],
                                    "code": code, "redirect_uri": flow["redirect_uri"],
                                    "code_verifier": flow["code_verifier"]})
    claims: dict = {}
    if token.get("id_token") and section.get("openid", True):
        claims = verify_id_token(token["id_token"], section, found, flow["nonce"])
    elif not found.get("userinfo"):
        raise SSOError("missing_id_token", "no id_token (is the openid scope missing?) and no userinfo endpoint")
    if not claims or any(c and claims.get(c) is None for c in wanted):
        info = userinfo(section, found, str(token.get("access_token") or ""))
        if claims and info.get("sub") not in (None, claims.get("sub")):
            raise SSOError("userinfo_failed", "userinfo is of another person")
        # Lo del id_token manda (está firmado); lo que no trae (o trae vacío), de userinfo
        claims = {**info, **{k: v for k, v in claims.items() if v is not None}} if claims else info
    return claims


def logout_url(section: dict, post_logout_redirect_uri: str) -> str:
    """El cierre de sesión en el proveedor (RP-Initiated Logout), o ``""`` si no tiene."""
    try:
        end = endpoints(section)["logout"]
    except SSOError:
        return ""
    if not end:
        return ""
    sep = "&" if "?" in end else "?"
    return f"{end}{sep}{urllib.parse.urlencode({'client_id': section['client_id'], 'post_logout_redirect_uri': post_logout_redirect_uri})}"


def origin(url: str) -> str:
    parts = urllib.parse.urlsplit(url or "")
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme in ("https", "http") and parts.netloc else ""
