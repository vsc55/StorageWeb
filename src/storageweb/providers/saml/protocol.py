"""El protocolo SAML 2.0 de StorageWeb como proveedor de servicio: la petición de entrada (``AuthnRequest``, por
HTTP-Redirect y, si se pide, firmada) y la respuesta del proveedor (``Response``, por HTTP-POST), que se acepta solo si:

* la firma XML (XML-DSig) es de uno de sus certificados (``signxml``: sin HMAC ni SHA-1) y lo que se lee es **lo que
  firmó** (el elemento que devuelve la comprobación, nunca el documento entero: así no cabe un *signature wrapping*);
* su estado es correcto, va a esta dirección (``Destination``, ``Recipient``), es para StorageWeb (``Audience``), del
  emisor de sus metadatos (``Issuer``), en su plazo (``NotBefore``/``NotOnOrAfter``, con margen), responde a la
  petición de este inicio de sesión (``InResponseTo``) y no se ha usado antes (el ID de la aserción).

Las aserciones cifradas no se admiten (dilo el proveedor: StorageWeb no publica un certificado de cifrado). El XML de
fuera no puede traer DTD (``xmlsafe`` antes de lxml, que además no resuelve entidades ni va a la red)."""
from __future__ import annotations

import base64
import binascii
import re
import secrets
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape, quoteattr

from ... import xmlsafe
from ..base import SSOError
from .metadata import POST, IdP, in_use

SAMLP = "urn:oasis:names:tc:SAML:2.0:protocol"
SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
DS = "http://www.w3.org/2000/09/xmldsig#"
SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
TRANSIENT = "urn:oasis:names:tc:SAML:2.0:nameid-format:transient"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
SKEW = timedelta(minutes=5)
MAX_RESPONSE = 1 << 20
# Lo que dice que se pidió algo más que la contraseña (AD FS, Entra ID, y los de OASIS de dos factores)
MFA_CONTEXTS = ("multipleauthn", "multifactor", "twofactor", "mobiletwofactor", "mfa")


def available() -> str | None:
    """Por qué no se puede usar SAML aquí (falta ``signxml``, el extra ``[saml]``), o ``None``."""
    try:
        import signxml  # noqa: F401,PLC0415
        from lxml import etree  # noqa: F401,PLC0415
    except ImportError:
        return "signxml"
    return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _instant(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_instant(text: str | None) -> datetime | None:
    if not text:
        return None
    # Con más de 6 decimales (AD FS manda 7) fromisoformat no puede
    text = re.sub(r"(\.\d{6})\d+", r"\1", text.strip()).replace("Z", "+00:00")
    try:
        found = datetime.fromisoformat(text)
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- el certificado de StorageWeb

def new_sp_keypair(name: str) -> tuple[str, str]:
    """Una clave RSA y su certificado autofirmado (10 años) para firmar las peticiones: ``(clave PEM, certificado PEM)``."""
    from cryptography import x509  # noqa: PLC0415
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: PLC0415
    from cryptography.x509.oid import NameOID  # noqa: PLC0415
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"StorageWeb SAML {name}"[:64])])
    now = _now()
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650)).sign(key, hashes.SHA256()))
    pem_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode("ascii")
    return pem_key, cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def certificate_days(pem: str) -> int | None:
    from cryptography import x509  # noqa: PLC0415
    try:
        cert = x509.load_pem_x509_certificate(pem.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return None
    return (cert.not_valid_after_utc - _now()).days


# --------------------------------------------------------------------------- la petición

def authn_request(idp: IdP, *, acs: str, entity_id: str, relay: str, sign_key: str = "", force: bool = False,
                  name_id_format: str = "") -> tuple[str, str]:
    """La dirección del proveedor con la petición (HTTP-Redirect) y su ID (lo que debe traer ``InResponseTo``)."""
    request_id = "_" + secrets.token_hex(20)
    policy = (f'<samlp:NameIDPolicy Format={quoteattr(name_id_format)} AllowCreate="true"/>' if name_id_format
              else '<samlp:NameIDPolicy AllowCreate="true"/>')
    forced = ' ForceAuthn="true"' if force else ""
    xml = (f'<samlp:AuthnRequest xmlns:samlp="{SAMLP}" xmlns:saml="{SAML}" ID="{request_id}" Version="2.0" '
           f'IssueInstant="{_instant(_now())}" Destination={quoteattr(idp.sso_redirect)} '
           f'AssertionConsumerServiceURL={quoteattr(acs)} ProtocolBinding="{POST}"{forced}>'
           f"<saml:Issuer>{escape(entity_id)}</saml:Issuer>{policy}</samlp:AuthnRequest>")
    deflated = zlib.compress(xml.encode("utf-8"))[2:-4]           # DEFLATE crudo (sin la cabecera ni el adler32)
    query = urllib.parse.urlencode({"SAMLRequest": base64.b64encode(deflated).decode("ascii"), "RelayState": relay})
    if sign_key:
        from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
        from cryptography.hazmat.primitives.asymmetric import padding  # noqa: PLC0415
        query += "&" + urllib.parse.urlencode({"SigAlg": RSA_SHA256})
        key = serialization.load_pem_private_key(sign_key.encode("ascii"), password=None)
        signature = key.sign(query.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        query += "&" + urllib.parse.urlencode({"Signature": base64.b64encode(signature).decode("ascii")})
    sep = "&" if "?" in idp.sso_redirect else "?"
    return f"{idp.sso_redirect}{sep}{query}", request_id


# --------------------------------------------------------------------------- la respuesta

_used_lock = threading.Lock()
_used: dict[str, float] = {}          # ID de aserción → hasta cuándo se recuerda (no se acepta dos veces)


def _first_use(assertion_id: str, until: float) -> bool:
    now = time.time()
    with _used_lock:
        for key in [k for k, t in _used.items() if t < now]:
            _used.pop(key, None)
        if assertion_id in _used:
            return False
        _used[assertion_id] = max(until, now + 600)
        return True


def _verify(data: bytes, idp: IdP, only: str = ""):
    """El elemento firmado de ``data`` (la firma, hija directa de su raíz) si la hizo uno de los certificados del
    proveedor; :class:`SSOError` (``invalid_signature``) si no. Con ``only`` (la huella SHA-1 del certificado en uso,
    que anota StorageWeb con Entra ID) y ese certificado en sus metadatos, **solo ese**: los demás de la aplicación
    siguen publicados hasta que se borran (uno comprometido, uno viejo) y no valen; una firma de uno de ellos es
    ``other_certificate`` (si se cambió el activo en Entra ID, *Reparar la aplicación* anota el nuevo). Si ya no está
    (se borró allí), todos los de sus metadatos."""
    from signxml import InvalidInput, InvalidSignature, SignatureMethod, XMLVerifier  # noqa: PLC0415
    from signxml.exceptions import SignXMLException  # noqa: PLC0415
    from signxml.verifier import SignatureConfiguration  # noqa: PLC0415
    methods = frozenset(m for m in SignatureMethod if not m.name.startswith(("HMAC", "DSA")) and "SHA1" not in m.name)
    config = SignatureConfiguration(location="./", expect_references=1, signature_methods=methods)
    active = in_use(idp, only)
    trusted = [active] if active else list(idp.certificates)
    last = None
    for cert in trusted:
        try:
            found = XMLVerifier().verify(data, x509_cert=cert.pem(), expect_config=config)
            return found.signed_xml
        except (InvalidSignature, InvalidInput, SignXMLException, ValueError) as exc:
            last = exc
    for cert in [c for c in idp.certificates if c is not active] if active else []:
        try:
            XMLVerifier().verify(data, x509_cert=cert.pem(), expect_config=config)
        except (InvalidSignature, InvalidInput, SignXMLException, ValueError):
            continue
        raise SSOError("other_certificate", f"signed with {cert.thumbprint}, not with the certificate in use "
                                            f"{active.thumbprint}")
    raise SSOError("invalid_signature", f"the signature is not of a certificate of the provider: {last}"[:300])


def read_response(encoded: str, idp: IdP, *, acs: str, entity_id: str, request_id: str, only: str = "") -> dict:
    """Comprueba la respuesta (``SAMLResponse`` en base64) y devuelve lo de la persona: ``{"name_id",
    "name_id_format", "attributes": {nombre: [valores]}, "session_index", "authn_context"}``. :class:`SSOError` si no
    vale (el código dice por qué). ``only``: la huella del certificado en uso (:func:`_verify`)."""
    from lxml import etree  # noqa: PLC0415
    try:
        raw = base64.b64decode(encoded or "", validate=False)
    except (binascii.Error, ValueError) as exc:
        raise SSOError("invalid_response", "SAMLResponse is not base64") from exc
    if not raw or len(raw) > MAX_RESPONSE:
        raise SSOError("invalid_response", "empty or too large SAMLResponse")
    try:
        xmlsafe.parse(raw)                   # sin DTD, en ninguna codificación
        root = etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except (ET.ParseError, etree.XMLSyntaxError) as exc:
        raise SSOError("invalid_response", f"not valid XML: {exc}"[:200]) from exc
    if root.tag != f"{{{SAMLP}}}Response":
        raise SSOError("invalid_response", "not a SAML Response")
    status = root.find(f"{{{SAMLP}}}Status/{{{SAMLP}}}StatusCode")
    code = status.get("Value", "") if status is not None else ""
    if code != SUCCESS:
        inner = status.find(f"{{{SAMLP}}}StatusCode") if status is not None else None
        raise SSOError("status", (inner.get("Value") if inner is not None else code).rsplit(":", 1)[-1][:80])
    if root.find(f"{{{SAML}}}EncryptedAssertion") is not None:
        raise SSOError("encrypted_assertion", "encrypted assertions are not supported")
    if root.get("Destination") and root.get("Destination") != acs:
        raise SSOError("invalid_destination", f"Destination {root.get('Destination')}")
    if root.get("InResponseTo") and root.get("InResponseTo") != request_id:
        raise SSOError("invalid_state", "InResponseTo does not match this sign-in")

    # La firma: de la respuesta entera (y la aserción, dentro de lo firmado) o de la aserción
    if root.find(f"{{{DS}}}Signature") is not None:
        signed = _verify(raw, idp, only)
        assertions = signed.findall(f"{{{SAML}}}Assertion")
    else:
        found = root.findall(f"{{{SAML}}}Assertion")
        if len(found) != 1 or found[0].find(f"{{{DS}}}Signature") is None:
            raise SSOError("invalid_signature", "neither the response nor its assertion is signed")
        assertions = [_verify(etree.tostring(found[0]), idp, only)]
    if len(assertions) != 1:
        raise SSOError("invalid_response", "exactly one assertion is expected")
    assertion = assertions[0]

    issuer = (assertion.findtext(f"{{{SAML}}}Issuer") or "").strip()
    if issuer != idp.entity_id:
        raise SSOError("invalid_issuer", f"issuer {issuer}")
    now = _now()
    conditions = assertion.find(f"{{{SAML}}}Conditions")
    if conditions is None:
        raise SSOError("invalid_response", "no Conditions")
    not_before, not_after = (_parse_instant(conditions.get("NotBefore")), _parse_instant(conditions.get("NotOnOrAfter")))
    if (not_before and not_before > now + SKEW) or (not_after and not_after <= now - SKEW):
        raise SSOError("expired", "outside the validity of the assertion")
    audiences = [(a.text or "").strip() for a in conditions.findall(f".//{{{SAML}}}Audience")]
    if entity_id not in audiences:
        raise SSOError("invalid_audience", "the assertion is not for StorageWeb")
    subject = assertion.find(f"{{{SAML}}}Subject")
    confirmed = False
    for confirmation in subject.findall(f"{{{SAML}}}SubjectConfirmation") if subject is not None else ():
        data = confirmation.find(f"{{{SAML}}}SubjectConfirmationData")
        if confirmation.get("Method") != "urn:oasis:names:tc:SAML:2.0:cm:bearer" or data is None:
            continue
        until = _parse_instant(data.get("NotOnOrAfter"))
        if data.get("Recipient") == acs and data.get("InResponseTo") == request_id and until and until > now - SKEW:
            confirmed = True
    if not confirmed:
        raise SSOError("invalid_subject", "no bearer confirmation for this sign-in and this address")
    assertion_id = assertion.get("ID", "")
    if not assertion_id or not _first_use(assertion_id, (not_after or now + timedelta(hours=1)).timestamp()):
        raise SSOError("replay", "this assertion was already used")

    name_id = subject.find(f"{{{SAML}}}NameID") if subject is not None else None
    attributes: dict[str, list[str]] = {}
    for attr in assertion.findall(f".//{{{SAML}}}AttributeStatement/{{{SAML}}}Attribute"):
        values = [(v.text or "").strip() for v in attr.findall(f"{{{SAML}}}AttributeValue")]
        attributes.setdefault(attr.get("Name", ""), []).extend(v for v in values if v)
    authn = assertion.find(f".//{{{SAML}}}AuthnStatement")
    return {"name_id": (name_id.text or "").strip() if name_id is not None else "",
            "name_id_format": name_id.get("Format", "") if name_id is not None else "",
            "attributes": attributes, "session_index": authn.get("SessionIndex", "") if authn is not None else "",
            "authn_context": (authn.findtext(f".//{{{SAML}}}AuthnContextClassRef") or "") if authn is not None else ""}


def two_step(context: str) -> bool | None:
    """Si el proveedor dice que pidió más que la contraseña (su ``AuthnContextClassRef``); ``None`` si no lo dice."""
    text = (context or "").lower()
    if not text:
        return None
    return any(word in text for word in MFA_CONTEXTS) or None
