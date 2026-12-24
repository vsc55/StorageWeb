"""Comprobación de la configuración de Entra ID sin que nadie inicie sesión.

1. **Tenant**: descarga los metadatos OIDC (``.well-known/openid-configuration``).
2. **Aplicación y dirección de vuelta**: pide ``/authorize`` con ``prompt=none`` sin seguir la
   redirección. Si Entra redirige a nuestra URI, la aplicación existe y la URI está registrada;
   si no, la página de error trae el código ``AADSTS`` que explica el motivo.
3. **Secreto**: pide un token de aplicación (``client_credentials``) al endpoint de token. No se
   usa para nada más.

Con endpoints propios (otro proveedor OIDC) solo se comprueban los metadatos del ``issuer``.
"""
from __future__ import annotations

import urllib.parse

from ... import httpclient
from ...i18n import _, _l, format_datetime
from . import oauth2
from .common import app_token_request, custom_endpoints, endpoints, MS_LOGIN


def _http_get(url: str, timeout: float) -> tuple[int, dict, str]:
    """GET sin seguir redirecciones (:mod:`storageweb.httpclient`): (estado, cabeceras, el principio del cuerpo,
    donde va el código ``AADSTS``). Lanza OSError si no hay respuesta."""
    try:
        answer = httpclient.fetch(url, headers={"Accept": "application/json, text/html"}, timeout=timeout,
                                  max_bytes=PAGE_BYTES)
    except httpclient.HTTPFailure as exc:
        raise OSError(str(exc)) from exc
    return answer.status, answer.headers, answer.body[:PAGE_CHARS].decode("utf-8", "replace")


PAGE_BYTES = 4 << 20          # la página de error de Microsoft (con su script) no llega
PAGE_CHARS = 200_000          # lo que se mira de ella


def _result(key: str, ok: bool | None, message: str) -> dict:
    return {"key": key, "ok": ok, "message": message}


def _uses_microsoft(section: dict) -> bool:
    return not custom_endpoints(section)


# Permisos de aplicación (sin usuario) que usa StorageWeb, para qué y la clave de su resultado
APP_PERMISSIONS = {
    "Group.Read.All": _l("to show group names instead of Object IDs"),
    "User.Read.All": _l("to disable accounts deleted or disabled in Entra ID, refresh groups between sign-ins and "
                        "read the groups of users in more than 200"),
    "Application.Read.All": _l("to know whether the application requires assignment, and so who can sign in, when "
                               "importing people"),
}
PERMISSION_KEYS = {"Group.Read.All": "groups", "User.Read.All": "users", "Application.Read.All": "applications"}
# Los que mejoran algo pero no hacen falta: sin ellos, una nota (no un fallo); «Reparar la aplicación» los añade
OPTIONAL_PERMISSIONS = {"Application.Read.All"}


def _app_roles(access_token: str) -> set[str]:
    """Permisos de aplicación concedidos (con consentimiento de administrador): el claim ``roles`` del token."""
    try:
        return set(oauth2.unverified_claims(access_token).get("roles") or [])
    except Exception:  # noqa: BLE001 (un token raro no debe romper la comprobación)
        return set()


def _login_scopes(section: dict, last_login: dict | None) -> dict:
    """Los permisos de inicio de sesión (delegados) solo se ven cuando alguien entra: se comparan con los que
    Microsoft concedió en el último inicio de sesión (``core.accounts.login_state.last_login_scopes``)."""
    wanted = [s for s in oauth2.scopes_for(section) if s != "offline_access"]
    if not last_login or not isinstance(last_login.get("scopes"), list):
        return {**_result("login_scopes", None, _("Sign-in permissions (%(scopes)s): they are checked when someone "
                                                   "signs in with Microsoft.", scopes=", ".join(wanted))), "info": True}
    granted = {str(s).lower() for s in last_login["scopes"]}
    missing = [s for s in wanted if s.lower() not in granted]
    when = format_datetime(last_login.get("at") or "")
    if not missing and last_login.get("source") == "consent":
        return _result("login_scopes", True, _("Sign-in permissions with admin consent (%(scopes)s), given when "
                                                "StorageWeb registered or repaired the application (%(when)s).",
                                                scopes=", ".join(wanted), when=when))
    if not missing:
        return _result("login_scopes", True, _("Sign-in permissions granted (%(scopes)s), according to the last "
                                                "sign-in (%(when)s).", scopes=", ".join(wanted), when=when))
    return {**_result("login_scopes", False, _("Sign-in permissions missing: %(missing)s (last sign-in: "
                                                 "%(when)s). They need admin consent.",
                                                 missing=", ".join(missing), when=when)), "fixable": True}


def metadata_result(url: str, timeout: float) -> dict:
    """El tenant (o el emisor) existe y responde: descarga sus metadatos OIDC. Lo usan esta comprobación y la del correo
    de las notificaciones por Microsoft 365."""
    try:
        status, _headers, _body = _http_get(url, timeout)
    except OSError as exc:
        return _result("metadata", False, _("Could not reach %(url)s: %(error)s", url=url, error=exc))
    if status == 200:
        return _result("metadata", True, _("The tenant exists and answers."))
    return _result("metadata", False, _("The tenant does not exist or does not answer (HTTP %(status)s).",
                                        status=status))


def applying_result(key: str, perm: str) -> dict:
    """Un permiso de aplicación recién concedido (al registrar o reparar) que todavía no llega a los tokens de
    Microsoft (tarda unos minutos): pendiente, no un fallo; se vuelve a comprobar solo. Lo usan esta prueba y la del
    correo de las notificaciones."""
    return {**_result(key, None, _("Microsoft is still applying the permission %(perm)s (it can take a few minutes). "
                                   "It is checked again automatically.", perm=perm)), "pending": True}


def secret_result(token: dict, secret_is_new: bool = False) -> dict:
    """Qué dice del secreto la respuesta de Microsoft a un token de aplicación (``client_credentials``): válido,
    caducado o incorrecto (se arreglan con un secreto nuevo: ``fixable``) o recién creado y aún activándose
    (``pending``: se vuelve a comprobar solo)."""
    if token.get("access_token"):
        return _result("secret", True, _("The client secret is valid."))
    description = str(token.get("error_description", ""))
    if "AADSTS7000222" in description:
        return {**_result("secret", False, _("The client secret has expired: create a new one.")), "fixable": True}
    if "AADSTS7000215" in description and secret_is_new:
        # Un secreto recién creado tarda en valer en todos los servidores de Microsoft: no es un error todavía
        return {**_result("secret", None, _("Microsoft is still activating the new client secret (it can take a "
                                            "minute). It is checked again automatically.")), "pending": True}
    if "AADSTS7000215" in description:
        return {**_result("secret", False, _("The client secret is not valid (copy the value, not the ID).")),
                "fixable": True}
    return _result("secret", False, _("The token endpoint answered: %(error)s",
                                      error=(description.splitlines() or [token.get("error", "?")])[0]))


def check(section: dict, redirect_uri: str, secret_is_new: bool = False, last_login: dict | None = None) -> list[dict]:
    """Devuelve una lista de resultados ``{key, ok (True/False/None), message}``."""
    timeout = float(section.get("timeout_seconds") or 10)
    eps = endpoints(section)
    results = []

    # 1. metadatos
    if _uses_microsoft(section):
        metadata_url = f"{MS_LOGIN}/{section.get('tenant_id', '')}/v2.0/.well-known/openid-configuration"
    else:
        metadata_url = eps["issuer"].rstrip("/") + "/.well-known/openid-configuration"
    results.append(metadata_result(metadata_url, timeout))
    if not results[-1]["ok"]:
        return results

    if not _uses_microsoft(section):
        results.append(_result("redirect", None, _("Custom endpoints: the application and the secret are checked on "
                                                   "the first sign-in.")))
        return results

    # 2. aplicación y dirección de vuelta
    query = urllib.parse.urlencode({"client_id": section.get("client_id", ""), "redirect_uri": redirect_uri,
                                    "response_type": "code", "scope": "openid", "prompt": "none",
                                    "state": "storageweb-check"})
    try:
        status, headers, body = _http_get(f"{eps['authorize']}?{query}", timeout)
    except OSError as exc:
        status, headers, body = 0, {}, str(exc)
    location = headers.get("Location") or headers.get("location") or ""
    if status in (301, 302, 303) and location.startswith(redirect_uri):
        results.append(_result("client", True, _("The application exists in the tenant.")))
        results.append(_result("redirect", True, _("The return address is registered in the application.")))
    elif "AADSTS700016" in body:
        results.append(_result("client", False, _("The client ID does not exist in this tenant.")))
    elif "AADSTS50011" in body:
        results.append(_result("client", True, _("The application exists in the tenant.")))
        results.append({**_result("redirect", False, _("The return address (Redirect URI) %(uri)s is not registered in the "
                                                       "application (Authentication → Web).", uri=redirect_uri)),
                        "fixable": True})
    else:
        results.append(_result("redirect", None, _("The return address could not be checked (HTTP %(status)s).",
                                                   status=status)))

    # 3. secreto
    if not section.get("client_secret"):
        results.append(_result("secret", False, _("There is no client secret.")))
        return results
    try:
        token = app_token_request(section, timeout)
    except Exception as exc:  # noqa: BLE001 (cualquier fallo de red se muestra tal cual)
        results.append(_result("secret", None, _("The secret could not be checked: %(error)s", error=exc)))
        return results
    results.append(secret_result(token, secret_is_new))
    if token.get("access_token"):
        from .directory import can_read_groups, can_read_users  # noqa: PLC0415 (evita un import circular)
        roles = _app_roles(token["access_token"])
        works = {"Group.Read.All": can_read_groups, "User.Read.All": can_read_users}
        # 4. permisos de aplicación: cada uno que usa StorageWeb, y si funciona de verdad
        for perm, purpose in APP_PERMISSIONS.items():
            key = PERMISSION_KEYS.get(perm, perm)
            if perm not in roles and secret_is_new:
                results.append(applying_result(key, perm))       # recién concedido: llega en unos minutos
                continue
            if perm not in roles and perm in OPTIONAL_PERMISSIONS:
                results.append({**_result(key, None, _(
                    "Application permission %(perm)s is not granted: it is optional (%(purpose)s); «Repair the "
                    "application» adds it.", perm=perm, purpose=purpose)), "info": True})
                continue
            if perm not in roles:
                results.append({**_result(key, False,
                                          _("Application permission %(perm)s is not granted with admin consent "
                                            "(%(purpose)s).", perm=perm, purpose=purpose)), "fixable": True})
                continue
            ok, detail = works[perm](token["access_token"]) if perm in works else (True, "")
            results.append({**_result(key, ok,
                                      _("Application permission %(perm)s granted (%(purpose)s).", perm=perm,
                                        purpose=purpose) if ok
                                      else _("Application permission %(perm)s is granted but does not work yet: "
                                             "%(error)s", perm=perm, error=detail)), "fixable": not ok})
        extra = sorted(roles - set(APP_PERMISSIONS))
        if extra:
            results.append({**_result("extra_permissions", None, _(
                "The application also has application permissions that StorageWeb does not use: %(perms)s. Remove "
                "them in the Entra admin center if nothing else needs them (least privilege).",
                perms=", ".join(extra))), "info": True})
    # 5. permisos de inicio de sesión (delegados) y claims del id_token, según el último inicio de sesión
    results.append(_login_scopes(section, last_login))
    claims = _login_claims(last_login)
    if claims is not None:
        results.append(claims)
    return results


def _login_claims(last_login: dict | None) -> dict | None:
    """Si el id_token del último inicio de sesión traía ``sid`` (sin él, cerrar sesión en Microsoft no cierra la de
    StorageWeb). ``None`` si aún no se sabe."""
    if not last_login or last_login.get("source") != "login" or not isinstance(last_login.get("claims"), list):
        return None
    when = format_datetime(last_login.get("at") or "")
    if "sid" in last_login["claims"]:
        return _result("claims", True, _("The ID token includes the session (sid): signing out of Microsoft also "
                                         "closes StorageWeb (last sign-in: %(when)s).", when=when))
    return {**_result("claims", False, _("The ID token does not include the session (sid) claim: signing out of "
                                         "Microsoft will not close StorageWeb (last sign-in: %(when)s).", when=when)),
            "fixable": True}


def repairs(results: list[dict]) -> dict | None:
    """Lo que «Reparar automáticamente» puede arreglar de los fallos encontrados (``None`` si nada):
    ``{"new_secret": bool}`` (el resto se revisa y arregla siempre)."""
    fixable = [r for r in results if r.get("ok") is False and r.get("fixable")]
    if not fixable:
        return None
    return {"new_secret": any(r["key"] == "secret" for r in fixable)}


def summary(results: list[dict]) -> bool | None:
    """True si todo bien, False si algo falla, None si quedó algo sin comprobar (los avisos informativos, como
    los permisos de más o los de inicio de sesión que aún no se han podido ver, no cuentan)."""
    if any(r["ok"] is False for r in results):
        return False
    return True if all(r["ok"] for r in results if not r.get("info")) else None



# --------------------------------------------------------------------------- una aplicación SAML

SAML_CERT_WARN_DAYS = 30


def check_saml(section: dict) -> list[dict]:
    """*Probar conexión* de un proveedor SAML de Entra ID, sin que nadie inicie sesión: pide los metadatos de su
    aplicación (solo los da si el tenant y la aplicación existen y la aplicación es SAML) y mira que sean de ese
    tenant, que su certificado de firma valga y que sea el guardado (si Entra lo cambió, nadie podría entrar hasta
    releerlos). Lo que hay en Entra (el Entity ID, la dirección de vuelta) solo lo ve *Reparar la aplicación*, que
    inicia sesión. Resultados ``{key, ok, message}``; ``fixable``: lo arregla *Reparar*."""
    from ..saml import metadata  # noqa: PLC0415 (SAML es opcional)
    from .register import saml_metadata_url  # noqa: PLC0415
    tenant, app_id = section.get("entraid_tenant_id") or "", section.get("entraid_client_id") or ""
    if not (tenant and app_id):
        return [_result("ids", False, _("Write its tenant ID and its client ID."))]
    try:
        idp = metadata.parse(metadata.fetch(saml_metadata_url(tenant, app_id)))
    except metadata.MetadataError as exc:
        return [_result("metadata", False, _("Entra ID did not give the metadata of the application (%(error)s): check "
                                             "the tenant ID and the client ID, and that its single sign-on is "
                                             "SAML.", error=exc.message))]
    results = [_result("metadata", True, _("Entra ID gives the metadata of the application."))]
    issuer_ok = tenant.lower() in idp.entity_id.lower()
    results.append(_result("issuer", issuer_ok, _("They are of the tenant %(tenant)s.", tenant=tenant) if issuer_ok
                           else _("They are of another tenant (%(entity)s).", entity=idp.entity_id)))
    certs = sorted(idp.certificates, key=lambda c: c.not_after, reverse=True)
    if not certs:
        results.append({**_result("certificate", False, _("The application has no signing certificate.")),
                        "fixable": True})
        return results
    # El que firma: el de la huella anotada si sigue en sus metadatos; si no, el que más dura
    cert = metadata.in_use(idp, section.get("entraid_cert_thumbprint") or "") or certs[0]
    if cert.days_left < 0:
        results.append({**_result("certificate", False, _("Its signing certificate expired on %(date)s.",
                                                          date=format_datetime(cert.not_after))), "fixable": True})
    elif cert.days_left <= SAML_CERT_WARN_DAYS:
        results.append({**_result("certificate", False, _("Its signing certificate expires on %(date)s: renew it.",
                                                          date=format_datetime(cert.not_after))), "fixable": True})
    else:
        results.append(_result("certificate", True, _("Its signing certificate is valid until %(date)s.",
                                                      date=format_datetime(cert.not_after))))
    try:
        saved = {c.fingerprint for c in metadata.parse(section.get("metadata_xml") or "").certificates}
    except metadata.MetadataError:
        saved = set()
    same = cert.fingerprint in saved
    results.append({**_result("saved", same, _("It is the saved one.") if same else _(
        "It is not the saved one: read the metadata again, or nobody can sign in.")), "fixable": not same})
    return results
