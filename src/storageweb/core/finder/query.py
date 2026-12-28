"""La consulta de la página Buscar, escrita como texto: palabras del nombre y filtros ``clave:valor``.

    presupuesto acme ext:pdf,docx tipo:documento tamaño:>1MB modificado:<30d en:Proyectos/Acme
    contenido:"fase 1" -borrador -ext:tmp papelera:no
    duplicados: tamaño:>1MB

- Las palabras sueltas (y las frases entre comillas) van en el **nombre**, sin mayúsculas ni tildes; con «también
  dentro» (``search_content``), en el nombre o en el contenido.
- ``-`` delante quita lo que lo cumpla (``-borrador``, ``-ext:tmp``).
- Una clave que no se conoce («10:30», «C:\\…») es una palabra más.
- ``en:`` y ``papelera:`` no filtran cada archivo: dicen dónde se busca (:attr:`Query.places`, :attr:`Query.trash`).
- ``duplicados:`` (sin valor, o ``duplicados:si``) cambia lo que se busca: los archivos con copias idénticas
  (:attr:`Query.duplicates`, ``core/finder/duplicates.py``), con el resto como filtro de sus copias.

Las fichas de la página y las condiciones de la búsqueda avanzada escriben esto mismo: la dirección de la página
lleva siempre la consulta como texto (``q``), y con ella se puede compartir o guardar."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from ...clock import utcnow
from ...i18n import _, _l, get_locale
from ...settings.errors import UserError
from ...text import fold
from .. import preview

# --- claves (en castellano e inglés, sin tildes) -----------------------------------------------------------------------

KEYS = {"name": "name", "nombre": "name",
        "ext": "ext", "extension": "ext", "extensiones": "ext",
        "type": "kind", "tipo": "kind", "kind": "kind",
        "size": "size", "tamano": "size", "peso": "size",
        "modified": "modified", "modificado": "modified", "mod": "modified", "fecha": "modified", "date": "modified",
        "in": "in", "en": "in", "dentro": "in", "carpeta": "in", "folder": "in",
        "content": "content", "contenido": "content", "texto": "content", "text": "content",
        "trash": "trash", "papelera": "trash",
        "duplicates": "duplicates", "duplicados": "duplicates", "duplicado": "duplicates", "repetidos": "duplicates"}
# Cómo se escribe cada una al construir la consulta (fichas, condiciones, ejemplos), en el idioma de quien la ve; al
# leerla valen todas las de KEYS
WRITE = {"en": {"name": "name", "ext": "ext", "kind": "type", "size": "size", "modified": "modified", "in": "in",
                "content": "content", "trash": "trash", "duplicates": "duplicates"},
         "es": {"name": "nombre", "ext": "ext", "kind": "tipo", "size": "tamaño", "modified": "modificado", "in": "en",
                "content": "contenido", "trash": "papelera", "duplicates": "duplicados"}}
FIELD_LABELS = {"name": _l("Name"), "ext": _l("Extension"), "kind": _l("Type"), "size": _l("Size"),
                "modified": _l("Modified"), "in": _l("In"), "content": _l("Content"), "trash": _l("Trash"),
                "duplicates": _l("Duplicates")}
SCOPE_KEYS = frozenset({"in", "trash", "duplicates"})    # dicen dónde o qué se busca, no filtran cada archivo

# --- tipos de archivo ----------------------------------------------------------------------------------------------------

_CODE = ("py", "js", "mjs", "ts", "tsx", "jsx", "java", "kt", "c", "h", "cpp", "hpp", "cs", "go", "rs", "php", "rb",
         "pl", "sh", "bash", "ps1", "bat", "cmd", "html", "htm", "css", "scss", "json", "yaml", "yml", "xml", "sql",
         "toml", "ini", "cfg", "conf", "vue", "svelte", "swift", "lua", "r", "dart")
KIND_EXTENSIONS = {
    "document": ("pdf", "doc", "docx", "odt", "rtf", "txt", "md", "markdown", "pages", "tex", "epub"),
    "sheet": ("xls", "xlsx", "xlsm", "ods", "csv", "tsv", "numbers"),
    "slides": ("ppt", "pptx", "odp", "key"),
    "image": tuple(sorted(set(preview.IMAGES) | {"heic", "heif", "tif", "tiff", "psd", "raw", "cr2", "nef"})),
    "video": ("mp4", "m4v", "webm", "ogv", "mov", "avi", "mkv", "wmv", "mpg", "mpeg", "3gp"),
    "audio": ("mp3", "wav", "ogg", "oga", "opus", "m4a", "aac", "flac", "weba", "wma", "mid", "midi"),
    "archive": ("zip", "rar", "7z", "tar", "gz", "tgz", "bz2", "xz", "zst", "iso"),
    "code": _CODE,
}
KIND_SYNONYMS = {"document": "document", "documento": "document", "documentos": "document", "doc": "document",
                 "sheet": "sheet", "hoja": "sheet", "hojas": "sheet", "spreadsheet": "sheet", "excel": "sheet",
                 "slides": "slides", "presentacion": "slides", "presentaciones": "slides", "presentation": "slides",
                 "image": "image", "imagen": "image", "imagenes": "image", "foto": "image", "fotos": "image",
                 "video": "video", "videos": "video", "audio": "audio", "musica": "audio", "music": "audio",
                 "archive": "archive", "comprimido": "archive", "comprimidos": "archive", "zip": "archive",
                 "code": "code", "codigo": "code",
                 "folder": "folder", "carpeta": "folder", "carpetas": "folder", "dir": "folder",
                 "file": "file", "archivo": "file", "archivos": "file"}
KIND_LABELS = {"document": _l("Documents"), "sheet": _l("Spreadsheets"), "slides": _l("Presentations"),
               "image": _l("Images"), "video": _l("Videos"), "audio": _l("Audio"), "archive": _l("Compressed files"),
               "code": _l("Code"), "folder": _l("Folders"), "file": _l("Files")}
# Los valores que se escriben, en el idioma de quien los ve: los tipos, los modos de la papelera y «hoy»
WRITE_KIND = {"en": {k: k for k in KIND_LABELS},
              "es": {"document": "documento", "sheet": "hoja", "slides": "presentacion", "image": "imagen",
                     "video": "video", "audio": "audio", "archive": "comprimido", "code": "codigo",
                     "folder": "carpeta", "file": "archivo"}}
WRITE_TRASH = {"en": {"with": "yes", "without": "no", "only": "only"}, "es": {"with": "si", "without": "no", "only": "solo"}}
WRITE_TODAY = {"en": "today", "es": "hoy"}


def written(table: dict):
    """De ``WRITE`` y compañía, lo del idioma en curso (sin él, lo inglés)."""
    return table.get(get_locale(), table["en"])


# --- tamaños y fechas ----------------------------------------------------------------------------------------------------

UNITS = {"": 1, "b": 1, "k": 1024, "kb": 1024, "m": 1024 ** 2, "mb": 1024 ** 2, "g": 1024 ** 3, "gb": 1024 ** 3,
         "t": 1024 ** 4, "tb": 1024 ** 4}
_SIZE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([kmgt]?b?)$")
_AGO = re.compile(r"^(\d+)\s*(d|dias?|days?|s|w|semanas?|weeks?|m|mes|meses|months?|a|y|anos?|years?|h|horas?|hours?)$")
AGO_DAYS = {"d": 1, "s": 7, "w": 7, "m": 30, "a": 365, "y": 365, "h": 1 / 24}
WORD_DAYS = {"hoy": 0, "today": 0, "ayer": 1, "yesterday": 1, "semana": 7, "week": 7, "mes": 30, "month": 30,
             "ano": 365, "year": 365}
MATCHES = ("all", "any")
TRASH_MODES = {"si": "with", "yes": "with", "incluir": "with", "include": "with", "con": "with",
               "no": "without", "sin": "without", "nunca": "without",
               "solo": "only", "only": "only"}


class QueryError(UserError):
    """Un filtro que no se entiende: el texto para la persona."""


@dataclass(frozen=True)
class Term:
    key: str                  # name, ext, kind, size, modified, in, content, trash
    value: object             # name/content: el texto sin tildes; ext: tupla; kind: tupla; size/modified: (desde, hasta)
    raw: str                  # tal como está escrito (para quitarlo de la consulta)
    shown: str                # lo que se enseña en su ficha
    negate: bool = False

    @property
    def label(self) -> str:
        return str(FIELD_LABELS[self.key])

    @property
    def needs_text(self) -> bool:
        return self.key == "content"


@dataclass
class Query:
    """Una consulta ya entendida. ``terms``: sus condiciones, en orden; ``problems``: lo que no se entendió, para
    decirlo. Con :meth:`check` se mira si un archivo la cumple."""

    text: str = ""
    terms: list[Term] = field(default_factory=list)
    match: str = "all"                         # all: que se cumplan todas; any: alguna
    search_content: bool = False                       # las palabras del nombre, también en el contenido
    problems: list[str] = field(default_factory=list)

    @property
    def filters(self) -> list[Term]:
        return [t for t in self.terms if t.key not in SCOPE_KEYS]

    @property
    def places(self) -> list[str]:
        """Las carpetas de ``en:`` tal como están escritas («Proyectos/Acme»): las resuelve quien busca."""
        return [t.value for t in self.terms if t.key == "in" and not t.negate]

    @property
    def trash(self) -> str:
        """``with`` (de serie: también lo que hay en la papelera), ``without`` u ``only``."""
        for term in reversed(self.terms):
            if term.key == "trash":
                return term.value
        return "with"

    @property
    def duplicates(self) -> bool:
        """Si se buscan duplicados (``duplicados:``): los filtros dicen entonces qué copias cuentan."""
        return any(t.key == "duplicates" and not t.negate for t in self.terms)

    @property
    def empty(self) -> bool:
        return not self.filters and not self.duplicates

    @property
    def wants_text(self) -> bool:
        """Si alguna condición mira dentro de los archivos."""
        return any(t.needs_text for t in self.filters) or (self.search_content and any(t.key == "name" for t in self.filters))

    def words(self) -> list[str]:
        """Las palabras y frases del nombre y del contenido que se buscan (para resaltarlas)."""
        return [t.value for t in self.filters if t.key in ("name", "content") and not t.negate]

    def without(self, term: Term) -> str:
        """La consulta sin ese filtro (la X de su ficha)."""
        return " ".join(t.raw for t in self.terms if t is not term)

    # --- comprobar una entrada -------------------------------------------------------------------------------------------

    def check(self, entry: dict, text: str | None = None, now: datetime | None = None) -> bool | None:
        """Si la entrada (``name``, ``is_dir``, ``size``, ``mtime``) cumple la consulta: ``True``/``False`` o ``None`` si
        hace falta su contenido para saberlo y ``text`` es ``None`` (sin leer). ``text = ""``: no tiene texto o no se
        puede leer."""
        now = now or utcnow()
        positive, negative = [], []
        for term in self.filters:
            (negative if term.negate else positive).append(term)
        for term in negative:            # lo que se quita, siempre
            hit = self._one(term, entry, text, now)
            if hit is None:
                return None
            if hit:
                return False
        if not positive:
            return True
        results = [self._one(t, entry, text, now) for t in positive]
        if self.match == "any":
            if any(r is True for r in results):
                return True
            return None if any(r is None for r in results) else False
        if any(r is False for r in results):
            return False
        return None if any(r is None for r in results) else True

    def _one(self, term: Term, entry: dict, text: str | None, now: datetime) -> bool | None:
        """Si el archivo cumple una condición, sin contar el «-» de delante. ``None``: hace falta su texto y no se ha
        leído (``text`` es ``None``)."""
        key, value = term.key, term.value
        if key == "name":
            if value in fold(entry["name"]):
                return True
            if self.search_content and not entry["is_dir"]:
                return None if text is None else value in text
            return False
        if key == "content":
            if entry["is_dir"]:
                return False
            return None if text is None else value in text
        if key == "ext":
            return not entry["is_dir"] and preview.extension(entry["name"]) in value
        if key == "kind":
            return any(_is_kind(entry, k) for k in value)
        if key == "size":
            if entry["is_dir"]:
                return False
            low, high = value
            size = int(entry.get("size") or 0)
            return (low is None or size >= low) and (high is None or size <= high)
        if key == "modified":
            mtime = entry.get("mtime")
            if mtime is None:
                return False
            when = datetime.fromtimestamp(float(mtime), timezone.utc)
            low, high = value
            return (low is None or when >= low) and (high is None or when < high)
        return False


def _is_kind(entry: dict, kind: str) -> bool:
    if kind == "folder":
        return bool(entry["is_dir"])
    if kind == "file":
        return not entry["is_dir"]
    return not entry["is_dir"] and preview.extension(entry["name"]) in KIND_EXTENSIONS[kind]


# --- leer la consulta ------------------------------------------------------------------------------------------------

_TOKEN = re.compile(r'(-?)(?:([^\s:"]+):)?("([^"]*)"?|\S+)')


def parse(text: str, *, match: str = "all", search_content: bool = False, zone=None, now: datetime | None = None) -> Query:
    """La consulta escrita como :class:`Query`. ``zone``: la zona horaria de las fechas («2026-11», «hoy»); ``now``
    para las pruebas. Lo que no se entiende va a ``problems`` (un texto por filtro) y no filtra."""
    text = (text or "").strip()
    parsed = Query(text=text, match=match if match in MATCHES else "all", search_content=search_content)
    now = now or utcnow()
    zone = zone or timezone.utc
    for m in _TOKEN.finditer(text):
        raw = m.group(0)
        negate = m.group(1) == "-"
        key_raw = m.group(2)
        quoted = m.group(4) is not None
        value = m.group(4) if quoted else m.group(3)
        key = KEYS.get(fold(key_raw)) if key_raw else None
        if not key_raw and not quoted and value.endswith(":") and KEYS.get(fold(value[:-1].lstrip("-"))) == "duplicates":
            parsed.terms.append(Term("duplicates", True, raw, "", negate))      # «duplicados:» sin valor
            continue
        if key_raw and key is None:            # «10:30», «C:\…»: una palabra más, entera
            key, value, quoted = "name", raw[1:] if negate else raw, False
        key = key or "name"
        if not value.strip():
            continue
        try:
            term = _term(key, value.strip(), raw, negate, zone, now)
        except QueryError as exc:
            parsed.problems.append(exc.message)
            continue
        parsed.terms.append(term)
    return parsed


def _term(key: str, value: str, raw: str, negate: bool, zone, now: datetime) -> Term:
    """Una condición a partir de su clave y su valor; ``raw`` es como se escribió, para el mensaje. ``QueryError`` si
    el valor no vale para esa clave."""
    if key in ("name", "content"):
        return Term(key, fold(value), raw, value, negate)
    if key == "ext":
        exts = tuple(e for e in (fold(p).strip().lstrip(".") for p in value.split(",")) if e)
        if not exts:
            raise QueryError(_("«%(text)s»: which extension?", text=raw))
        return Term(key, exts, raw, ", ".join(exts), negate)
    if key == "kind":
        kinds = []
        for part in value.split(","):
            kind = KIND_SYNONYMS.get(fold(part).strip())
            if kind is None:
                raise QueryError(_("«%(text)s»: unknown type. Use document, sheet, slides, image, video, audio, "
                                   "archive, code, folder or file.", text=raw))
            kinds.append(kind)
        return Term(key, tuple(kinds), raw, ", ".join(str(KIND_LABELS[k]) for k in kinds), negate)
    if key == "size":
        low, high = parse_size(value, raw)
        return Term(key, (low, high), raw, value.replace(" ", ""), negate)
    if key == "modified":
        return Term(key, parse_when(value, raw, zone, now), raw, value, negate)
    if key == "in":
        return Term(key, value.strip("/"), raw, value.strip("/"), negate)
    if key == "duplicates":
        if TRASH_MODES.get(fold(value)) not in ("with", "only"):
            raise QueryError(_("«%(text)s»: write duplicates: alone.", text=raw))
        return Term(key, True, raw, "", negate)
    if key == "trash":
        mode = TRASH_MODES.get(fold(value))
        if mode is None:
            raise QueryError(_("«%(text)s»: use trash:yes, trash:no or trash:only.", text=raw))
        return Term(key, mode, raw, {"with": _("included"), "without": _("not included"), "only": _("only")}[mode])
    raise QueryError(raw)


def _bytes(text: str, raw: str) -> int:
    m = _SIZE.match(fold(text).replace(" ", ""))
    if not m:
        raise QueryError(_("«%(text)s»: a size is written like 500KB, 10MB or 1.5GB.", text=raw))
    unit = m.group(2) if m.group(2) in UNITS else m.group(2).rstrip("b")
    return int(float(m.group(1).replace(",", ".")) * UNITS.get(unit, 1))


def parse_size(value: str, raw: str = "") -> tuple[int | None, int | None]:
    """``>10MB`` → (10 MB, None); ``<1MB``; ``1-5MB`` o ``1MB-5MB`` (entre, ambos incluidos); ``10MB`` → al menos."""
    raw = raw or value
    text = value.replace(" ", "")
    if text.startswith((">=", "<=")):
        n = _bytes(text[2:], raw)
        return (n, None) if text[0] == ">" else (None, n)
    if text.startswith((">", "<")):
        n = _bytes(text[1:], raw)
        return (n + 1, None) if text[0] == ">" else (None, max(n - 1, 0))
    if "-" in text[1:]:
        low_text, high_text = text.split("-", 1)
        unit = re.sub(r"^[\d.,]+", "", high_text)
        if low_text and not re.sub(r"^[\d.,]+", "", low_text):
            low_text += unit                     # «1-5MB»: la unidad de la segunda vale para la primera
        low, high = _bytes(low_text, raw), _bytes(high_text, raw)
        return (min(low, high), max(low, high))
    return (_bytes(text, raw), None)


def _day_start(day: date, zone) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=zone).astimezone(timezone.utc)


def _period(text: str, zone) -> tuple[datetime, datetime] | None:
    """«2026», «2026-11» o «2026-11-04» (también con /): de su principio al principio del siguiente, en ``zone``."""
    parts = re.split(r"[-/]", text)
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    try:
        if len(nums) == 1 and 1900 <= nums[0] <= 9999:
            return _day_start(date(nums[0], 1, 1), zone), _day_start(date(nums[0] + 1, 1, 1), zone)
        if len(nums) == 2:
            y, m = nums
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            return _day_start(date(y, m, 1), zone), _day_start(nxt, zone)
        if len(nums) == 3:
            day = date(*nums)
            return _day_start(day, zone), _day_start(day + timedelta(days=1), zone)
    except ValueError:
        return None
    return None


def parse_when(value: str, raw: str, zone, now: datetime) -> tuple[datetime | None, datetime | None]:
    """``<7d`` (hace menos de 7 días), ``>30d`` (hace más), ``hoy``, ``ayer``, ``semana``, ``mes``, ``año``,
    ``2026-11`` (ese mes), ``2026-01..2026-03`` (entre), ``>2026-01-01`` (después), ``<2026-01-01`` (antes)."""
    text = fold(value).replace(" ", "")
    bad = QueryError(_("«%(text)s»: a date is written like <7d, >30d, today, 2026-11 or 2026-01..2026-03.", text=raw))
    if ".." in text:
        first, last = text.split("..", 1)
        a, b = _period(first, zone), _period(last, zone)
        if not a or not b:
            raise bad
        return min(a[0], b[0]), max(a[1], b[1])
    sign = text[0] if text[:1] in "<>" else ""
    body = text[1:].lstrip("=") if sign else text
    today = _day_start(now.astimezone(zone).date(), zone)
    if body in WORD_DAYS:
        days = WORD_DAYS[body]
        if body in ("ayer", "yesterday") and not sign:
            return today - timedelta(days=1), today
        start = today - timedelta(days=days)
        return (None, start) if sign == ">" else (start, None)
    m = _AGO.match(body)
    if m:
        days = int(m.group(1)) * AGO_DAYS[m.group(2)[0]]
        start = now - timedelta(days=days)
        return (None, start) if sign == ">" else (start, None)
    period = _period(body, zone)
    if period is None:
        raise bad
    if sign == ">":
        return period[1], None
    if sign == "<":
        return None, period[0]
    return period


# --- escribir la consulta (fichas y condiciones) -------------------------------------------------------------------------

def quote(value: str) -> str:
    value = value.replace('"', "").strip()
    return f'"{value}"' if any(c.isspace() for c in value) or ":" in value else value


def token(key: str, value: str, negate: bool = False) -> str:
    """Un filtro escrito: ``token("ext", "pdf")`` → ``ext:pdf``; el nombre, sin clave."""
    value = value.strip()
    if key == "duplicates":
        return ("-" if negate else "") + f"{written(WRITE)[key]}:"
    if not value:
        return ""
    if key == "name":
        return ("-" if negate else "") + (quote(value) if any(c.isspace() for c in value) else value)
    return ("-" if negate else "") + f"{written(WRITE)[key]}:{quote(value)}"


def join(*parts: str) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())
