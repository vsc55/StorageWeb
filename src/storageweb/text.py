"""Texto: comparar sin mayúsculas ni tildes, sacar de un nombre una clave legible, el navegador que dice un
User-Agent, base64url, huellas SHA-256, las caducidades que se ofrecen y tablas en CSV sin fórmulas. Sin dependencias ni
Flask: lo usan ``core`` (buscar archivos, las claves de los roles, los ``id`` de los encabezados de Markdown, enlaces,
tokens y sesiones), ``providers`` (OAuth/PKCE) y ``web``."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import unicodedata
from collections.abc import Iterable

CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")        # los de control: ni en un nombre de archivo ni en una línea de registro


def fold(text: str) -> str:
    """Sin mayúsculas ni tildes: «Informe Año» → «informe ano» (``casefold``: «Straße» → «strasse»)."""
    decomposed = unicodedata.normalize("NFKD", str(text))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


_DIGITS = re.compile(r"(\d+)")


def natural_key(text: str) -> tuple:
    """Para ordenar como una persona: los números por su valor («arch14» antes que «arch136») y el resto sin mayúsculas
    ni tildes (:func:`fold`), como el orden de las tablas en el navegador (``Intl.Collator`` con ``numeric``)."""
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part)
                 for part in _DIGITS.split(fold(text)) if part)


def slug(text: str, limit: int = 0) -> str:
    """Minúsculas sin tildes y guiones: «Diseño gráfico» → ``diseno-grafico``; ``limit`` corta (sin dejar un guion
    al final). Vacío si no queda nada."""
    plain = re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")
    return plain[:limit].rstrip("-") if limit else plain


def ua_summary(user_agent: str | None) -> str:
    """«Chrome · Windows» a partir del User-Agent (para la lista de sesiones)."""
    ua = user_agent or ""
    browser = next((name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"),
                                           ("Chrome/", "Chrome"), ("Safari/", "Safari"), ("curl/", "curl"),
                                           ("python", "Python")) if key in ua), "")
    system = next((name for key, name in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iOS"),
                                          ("iPad", "iOS"), ("Mac OS X", "macOS"), ("Linux", "Linux")) if key in ua), "")
    return " · ".join(x for x in (browser, system) if x) or (ua[:40] or "—")


def sha256_hex(text: str) -> str:
    """La huella SHA-256 de un texto (lo que se guarda de un token o de un enlace, nunca el secreto)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def b64url_encode(raw: bytes) -> str:
    """base64url sin relleno (JWT, PKCE, WebAuthn)."""
    return base64.urlsafe_b64encode(bytes(raw)).decode("ascii").rstrip("=")


def b64url_decode(text: str) -> bytes:
    """base64url con o sin relleno a bytes; ``ValueError`` (``binascii.Error``) si no lo es."""
    text = str(text)
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def pkce_challenge(verifier: str) -> str:
    """El ``code_challenge`` S256 de un ``code_verifier`` (RFC 7636)."""
    return b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())


def offered_days(choices: tuple[int, ...], max_days: int = 0) -> list[int]:
    """Las caducidades que se ofrecen (días, de menor a mayor): con un máximo, las que no lo pasan y el propio
    máximo; sin máximo, todas y además «nunca» (0)."""
    if not max_days:
        return [*choices, 0]
    days = [d for d in choices if d <= max_days]
    return days if max_days in days else [*days, max_days]


def csv_names(value: str | None) -> set[str]:
    """Los nombres de un texto separado por comas, como se guardan los grupos de una cuenta (``"it,rrhh"``)."""
    return {x for x in (value or "").split(",") if x}


def clean_names(values) -> list[str]:
    """Nombres sin espacios alrededor, en minúsculas, sin repetir y ordenados (para guardarlos o compararlos)."""
    return sorted({str(v).strip().lower() for v in values or [] if str(v).strip()})


def initials(name: str) -> str:
    """Dos letras para un avatar: la primera de las dos primeras palabras («Recursos humanos» → «RH», «ana.garcia» →
    «AG») o, con una sola, sus dos primeras («Ventas» → «VE»)."""
    name = str(name or "").strip()
    parts = [p for p in re.split(r"[\s._-]+", name) if p]
    return ("".join(p[0] for p in parts[:2]) if len(parts) > 1 else name[:2]).upper()


# Lo que Excel o LibreOffice tomarían por una fórmula al abrir el CSV. Hay textos que vienen de fuera (el usuario que
# alguien escribió al intentar entrar, el User-Agent de quien abre un enlace, el nombre de un archivo): «=HYPERLINK(…)»
# o «=cmd|…» se ejecutarían en el equipo de quien abre la hoja. Con un apóstrofo delante se ven como texto.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value):
    """``value`` tal cual, salvo un texto que empiece como una fórmula: con ``'`` delante."""
    return "'" + value if isinstance(value, str) and value.startswith(FORMULA_START) else value


def csv_text(header: list[str], rows: Iterable[Iterable]) -> str:
    """Una tabla en CSV, con BOM para que Excel respete los acentos y sin fórmulas (:func:`csv_cell`)."""
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows([csv_cell(value) for value in row] for row in rows)
    return out.getvalue()
