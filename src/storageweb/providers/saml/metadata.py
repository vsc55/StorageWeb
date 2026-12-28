"""Los metadatos SAML 2.0: leer los del proveedor de identidad (de su dirección o subidos), que dicen su Entity ID,
dónde se entra y se sale y con qué certificados firma; y escribir los de StorageWeb (el proveedor de servicio), que se
importan en él. El XML de fuera se lee sin DTD (``xmlsafe``); se descarga por :mod:`storageweb.httpclient`."""
from __future__ import annotations

import base64
import binascii
import hashlib
import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from xml.sax.saxutils import escape, quoteattr

from cryptography import x509

from ... import httpclient, xmlsafe
from ...clock import utcnow
from ...i18n import _
from ...settings.errors import UserError

MD = "urn:oasis:names:tc:SAML:2.0:metadata"
DS = "http://www.w3.org/2000/09/xmldsig#"
REDIRECT = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
POST = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
MAX_BYTES = 2 << 20          # unos metadatos de AD FS son grandes (muchos tipos de notificación), pero no tanto


class MetadataError(UserError):
    """Los metadatos no se pueden leer o no son los de un proveedor de identidad SAML 2.0 (``message`` para la persona)."""


@dataclass(frozen=True)
class Certificate:
    """Un certificado de firma del proveedor. ``fingerprint``, SHA-256, sirve para saber si es el mismo que otro."""

    der: bytes
    subject: str
    not_after: datetime

    @property
    def days_left(self) -> int:
        return (self.not_after - utcnow()).days

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.der).hexdigest()

    @property
    def thumbprint(self) -> str:
        """Su huella SHA-1 (hexadecimal, minúsculas): la que usa Entra ID para decir cuál firma."""
        return hashlib.sha1(self.der).hexdigest()  # noqa: S324 (huella X.509, no seguridad)

    def pem(self) -> str:
        body = base64.b64encode(self.der).decode("ascii")
        return "-----BEGIN CERTIFICATE-----\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) \
            + "\n-----END CERTIFICATE-----\n"


@dataclass(frozen=True)
class IdP:
    """Lo que dicen los metadatos de un proveedor de identidad."""
    entity_id: str
    sso_redirect: str = ""
    sso_post: str = ""
    slo: str = ""
    certificates: tuple[Certificate, ...] = field(default_factory=tuple)
    name_id_formats: tuple[str, ...] = ()
    wants_signed_requests: bool = False

    @property
    def sso(self) -> str:
        return self.sso_redirect or self.sso_post


def in_use(idp: IdP | None, thumbprint: str) -> Certificate | None:
    """El certificado de ``idp`` cuya huella SHA-1 es ``thumbprint`` (el que firma, anotado por StorageWeb con Entra
    ID), o ``None`` si no se sabe o ya no está en sus metadatos."""
    wanted = (thumbprint or "").strip().lower()
    if not (idp and wanted):
        return None
    return next((c for c in idp.certificates if c.thumbprint == wanted), None)


def _certificate(text: str) -> Certificate | None:
    try:
        der = base64.b64decode("".join((text or "").split()), validate=True)
        cert = x509.load_der_x509_certificate(der)
    except (binascii.Error, ValueError):
        return None
    return Certificate(der, cert.subject.rfc4514_string(), cert.not_valid_after_utc)


def parse(data: bytes | str) -> IdP:
    """Los metadatos de un proveedor de identidad (``EntityDescriptor`` con ``IDPSSODescriptor``, o el primero de un
    ``EntitiesDescriptor``). :class:`MetadataError` si no lo son o no traen dónde entrar ni un certificado de firma."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    try:
        root = xmlsafe.parse(raw)
    except ET.ParseError as exc:
        raise MetadataError(_("They are not valid XML: %(error)s", error=str(exc)[:200])) from exc
    entities = [root] if root.tag == f"{{{MD}}}EntityDescriptor" else root.findall(f".//{{{MD}}}EntityDescriptor")
    for entity in entities:
        idp = entity.find(f"{{{MD}}}IDPSSODescriptor")
        if idp is None:
            continue
        sso = {s.get("Binding"): s.get("Location", "") for s in idp.findall(f"{{{MD}}}SingleSignOnService")}
        slo = next((s.get("Location", "") for s in idp.findall(f"{{{MD}}}SingleLogoutService")
                    if s.get("Binding") == REDIRECT), "")
        certs = []
        for key in idp.findall(f"{{{MD}}}KeyDescriptor"):
            if key.get("use", "signing") != "signing":
                continue
            for node in key.findall(f".//{{{DS}}}X509Certificate"):
                found = _certificate(node.text or "")
                if found is not None and found.der not in [c.der for c in certs]:
                    certs.append(found)
        found = IdP(entity_id=entity.get("entityID", ""), sso_redirect=sso.get(REDIRECT, ""), sso_post=sso.get(POST, ""),
                    slo=slo, certificates=tuple(certs),
                    name_id_formats=tuple((n.text or "").strip() for n in idp.findall(f"{{{MD}}}NameIDFormat")),
                    wants_signed_requests=idp.get("WantAuthnRequestsSigned") == "true")
        if not found.entity_id or not found.sso_redirect:
            raise MetadataError(_("The metadata have no entity ID or no sign-in address with the HTTP-Redirect "
                                     "binding."))
        if not found.certificates:
            raise MetadataError(_("The metadata have no signing certificate."))
        return found
    raise MetadataError(_("They are not the metadata of a SAML 2.0 identity provider (IDPSSODescriptor)."))


_lock = threading.Lock()
_parsed: dict[str, IdP] = {}


def idp_of(xml: str) -> IdP | None:
    """Los metadatos guardados de un proveedor, leídos una vez (por su huella); ``None`` si no hay o no valen."""
    if not xml:
        return None
    key = hashlib.sha256(xml.encode("utf-8")).hexdigest()
    with _lock:
        found = _parsed.get(key)
    if found is None:
        try:
            found = parse(xml)
        except MetadataError:
            return None
        with _lock:
            _parsed[key] = found
    return found


def fetch(url: str, timeout: float = 15) -> str:
    """Los metadatos de ``url`` (``https://``) como texto. :class:`MetadataError` si no se pueden traer o no valen."""
    if not (url or "").lower().startswith("https://"):
        raise MetadataError(_("The metadata address must start with https://"))
    try:
        answer = httpclient.fetch(url, headers={"Accept": "application/samlmetadata+xml, application/xml, text/xml"},
                                  timeout=timeout, max_bytes=MAX_BYTES)
    except httpclient.HTTPFailure as exc:
        raise MetadataError(_("The metadata could not be downloaded: %(error)s", error=str(exc)[:200])) from exc
    if not answer.ok:
        raise MetadataError(_("The metadata could not be downloaded: HTTP %(status)s", status=answer.status))
    text = answer.body.decode("utf-8", errors="replace")
    parse(text)
    return text


def sp_metadata(entity_id: str, acs_url: str, certificate_pem: str = "", sign_requests: bool = False) -> str:
    """Los metadatos de StorageWeb como proveedor de servicio: su Entity ID, su dirección de vuelta (ACS, HTTP-POST) y,
    si firma las peticiones, su certificado."""
    key = ""
    if certificate_pem:
        body = "".join(line for line in certificate_pem.splitlines() if "CERTIFICATE" not in line)
        key = (f'<md:KeyDescriptor use="signing"><ds:KeyInfo><ds:X509Data><ds:X509Certificate>{escape(body)}'
               "</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<md:EntityDescriptor xmlns:md="{MD}" xmlns:ds="{DS}" entityID={quoteattr(entity_id)}>'
            f'<md:SPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol" '
            f'AuthnRequestsSigned="{"true" if sign_requests else "false"}" WantAssertionsSigned="true">{key}'
            f'<md:AssertionConsumerService Binding="{POST}" Location={quoteattr(acs_url)} index="0" isDefault="true"/>'
            "</md:SPSSODescriptor></md:EntityDescriptor>\n")
