"""Lo que el servidor propone y obliga a la extensión de VS Code de quien sincroniza con él (página *Seguridad →
Extensión de VS Code*), para esas carpetas: a todo el mundo (``vscode.proposed``: lo que propone, el valor de serie que
cada persona puede cambiar; ``vscode.required``: lo que obliga) y, por encima, a algunos grupos (``vscode.groups``: una
lista por prioridad, la de más arriba manda; cada uno dice de cada ajuste si lo propone, lo obliga, lo deja a cada
persona o hace como para todo el mundo). La API (``GET /api/v1/clients/vscode/settings``) da a cada persona lo que le
toca ya resuelto (:func:`resolve`).

**Nada de la extensión se escribe aquí**: qué ajustes son, su forma (tipo, valores, mínimo, valor de serie) y sus textos
se leen de la propia extensión, su única fuente (``vsix.extension_file``: ``clients/vscode`` en una copia del
repositorio o el .vsix que trae una instalación): ``package.json`` (``contributes.configuration``, por categorías —el
tema de cada uno—: los de ámbito ``resource``, menos los de ``storageweb.folderLink``, la vinculación de cada
carpeta), ``package.nls*.json`` (sus descripciones, los textos de sus valores y los de sus temas) y
``policies/policies.nls*.json`` (sus títulos, los de sus directivas). Un ajuste nuevo de la extensión aparece aquí solo.
Es la misma regla que ``policy.SERVER_SETTINGS`` de la extensión, que vuelve a validar lo que recibe y nunca acepta otra
cosa (un servidor no fija el registro ni decide sobre otros servidores).
"""
from __future__ import annotations

import hashlib
import json

from .. import vsix
from .. import uids
from . import checks
from ..i18n import _, get_locale
from .errors import ConfigError

FIELD = "vscode.required"     # (el de los errores de un valor; cada lista dice el suyo)
PREFIX = "storageweb."
# Lo que hace con un ajuste: cada persona decide, lo propone (el valor de serie) o lo obliga; un grupo, además, como para
# todo el mundo (no lo dice)
FREE, PROPOSED, REQUIRED, INHERIT = "free", "proposed", "required", "inherit"


def _json(rel: str) -> dict:
    text = vsix.extension_file(rel)
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _nls(base: str, lang: str) -> dict:
    """Los textos de ``base`` (``package.nls``, ``policies/policies.nls``) en ese idioma, con el inglés debajo."""
    english = _json(f"{base}.json")
    return english if lang == "en" else {**english, **_json(f"{base}.{lang}.json")}


def _categories(pkg: dict) -> list[dict]:
    """Las categorías de ``contributes.configuration`` (una lista de ``{title, properties}``; o un solo objeto)."""
    found = (pkg.get("contributes") or {}).get("configuration") or []
    return [c for c in (found if isinstance(found, list) else [found]) if isinstance(c, dict)]


def settings() -> dict[str, dict]:
    """Los ajustes que el servidor puede fijar, por su clave (sin ``storageweb.``), con su forma del package.json y el
    título de su categoría en ``_topic`` (``%cfg.group.sync%``), en el orden de allí. Vacío si la extensión no está en
    esta instalación."""
    pkg = _json("package.json")
    folder_link = set((pkg.get("storageweb") or {}).get("folderLink") or [])
    out = {}
    for cat in _categories(pkg):
        for full, schema in (cat.get("properties") or {}).items():
            key = full[len(PREFIX):]
            if full.startswith(PREFIX) and schema.get("scope") == "resource" and key not in folder_link:
                out[key] = {**schema, "_topic": cat.get("title") or ""}
    return out


def known() -> bool:
    """Si esta instalación sabe qué ajustes tiene la extensión (sin ella, lo guardado no se puede comprobar aquí)."""
    return bool(settings())


def _value(key: str, schema: dict, raw, field: str = FIELD):
    """Un valor comprobado con su forma, o ``ConfigError`` con por qué no vale."""
    kind = schema.get("type")
    if kind == "boolean":
        if isinstance(raw, bool):
            return raw
        raise ConfigError(_("%(field)s.%(key)s must be true or false", field=field, key=key), field)
    if kind in ("number", "integer"):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ConfigError(_("%(field)s.%(key)s must be a number", field=field, key=key), field)
        if kind == "integer" and int(raw) != raw:
            raise ConfigError(_("%(field)s.%(key)s must be a whole number", field=field, key=key), field)
        if "minimum" in schema and raw < schema["minimum"]:
            raise ConfigError(_("%(field)s.%(key)s must be at least %(min)s", field=field, key=key,
                                min=schema["minimum"]), field)
        if "maximum" in schema and raw > schema["maximum"]:
            raise ConfigError(_("%(field)s.%(key)s must be at most %(max)s", field=field, key=key,
                                max=schema["maximum"]), field)
        return int(raw) if float(raw).is_integer() else raw
    if kind == "string":
        if not isinstance(raw, str):
            raise ConfigError(_("%(field)s.%(key)s must be a text", field=field, key=key), field)
        value = raw.strip()
        if schema.get("enum") and value not in schema["enum"]:
            raise ConfigError(_("%(field)s.%(key)s must be one of: %(values)s", field=field, key=key,
                                values=", ".join(schema["enum"])), field)
        return value
    if kind == "array":
        if not isinstance(raw, list) or any(not isinstance(x, str) for x in raw):
            raise ConfigError(_("%(field)s.%(key)s must be a list of texts", field=field, key=key), field)
        return [x.strip() for x in raw if x.strip()]
    raise ConfigError(_("%(field)s.%(key)s cannot be set", field=field, key=key), field)


def clean_values(raw, field: str) -> dict:
    """Ajuste → valor comprobado: solo ajustes que el servidor puede fijar, cada uno con su forma. Si esta instalación
    no trae la extensión, solo que sea un objeto (la extensión lo comprueba al recibirlo)."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(_("%(field)s must be an object: setting → value", field=field), field)
    allowed = settings()
    if not allowed:
        return dict(raw)
    out = {}
    for key, value in raw.items():
        if key not in allowed:
            raise ConfigError(_("%(field)s: «%(key)s» is not a setting of the extension that the server can set",
                                field=field, key=key), field)
        out[key] = _value(key, allowed[key], value, field)
    return out


def clean(vscode: dict) -> dict:
    """La sección ``vscode`` comprobada: lo que propone y obliga a todo el mundo (un ajuste no puede estar en los dos) y
    los grupos (cada uno una vez, por su uid; lo que propone, obliga o deja a cada persona, sin repetir un ajuste)."""
    proposed = clean_values(vscode.get("proposed"), "vscode.proposed")
    required = clean_values(vscode.get("required"), "vscode.required")
    both = sorted(set(proposed) & set(required))
    if both:
        raise ConfigError(_("vscode: «%(key)s» cannot be proposed and required at the same time", key=both[0]),
                          "vscode.required")
    raw = vscode.get("groups") or []
    if not isinstance(raw, list):
        raise ConfigError(_("vscode.groups must be a list"), "vscode.groups")
    groups, seen = [], set()
    for item in raw:
        if not isinstance(item, dict) or not uids.is_uuid(str(item.get("group_uid") or "")):
            raise ConfigError(_("vscode.groups: each one needs the uid of its group (group_uid)"), "vscode.groups")
        uid = str(item["group_uid"]).lower()
        if uid in seen:
            raise ConfigError(_("vscode.groups: the group %(uid)s is twice", uid=uid), "vscode.groups")
        seen.add(uid)
        entry = {"group_uid": uid, "proposed": clean_values(item.get("proposed"), "vscode.groups"),
                 "required": clean_values(item.get("required"), "vscode.groups"),
                 # Sin herencia: lo que no dice no es lo de todo el mundo sino de cada persona
                 "inherit": item.get("inherit", True) is not False}
        free = item.get("free") or []
        if not isinstance(free, list) or any(not isinstance(k, str) for k in free):
            raise ConfigError(_("vscode.groups: free must be a list of settings"), "vscode.groups")
        allowed = settings()
        entry["free"] = [k for k in dict.fromkeys(free) if not allowed or k in allowed]
        keys = list(entry["proposed"]) + list(entry["required"]) + entry["free"]
        if len(keys) != len(set(keys)):
            raise ConfigError(_("vscode.groups: a setting can only be proposed, required or free once per group"),
                              "vscode.groups")
        groups.append(entry)
    allowed = vscode.get("allowed_server_ids") or []
    if not isinstance(allowed, list) or any(not isinstance(x, str) or not checks.SERVER_ID_RE.fullmatch(x.strip())
                                            for x in allowed):
        raise ConfigError(_("vscode.allowed_server_ids: each one is the identifier of a server (8 to 64 letters, digits, "
                            "«.», «_» or «-»)"), "vscode.allowed_server_ids")
    return {"proposed": proposed, "required": required, "groups": groups, "exclusive": bool(vscode.get("exclusive")),
            "allowed_server_ids": list(dict.fromkeys(x.strip() for x in allowed))}


def _decides(entry: dict, key: str) -> tuple[str, object] | None:
    """Lo que dice un perfil (todo el mundo o un grupo) de un ajuste: (modo, valor) o ``None`` si no dice nada. Un
    grupo que no hereda (``inherit`` falso) dice de todo: lo que no propone ni obliga, lo deja a cada persona."""
    if key in entry.get("required", {}):
        return REQUIRED, entry["required"][key]
    if key in entry.get("proposed", {}):
        return PROPOSED, entry["proposed"][key]
    if key in entry.get("free", []) or entry.get("inherit", True) is False:
        return FREE, None
    return None


def resolve(vscode: dict, groups: set[str]) -> tuple[dict, dict]:
    """Lo que le toca a una persona con esos grupos (uids): (lo que se le propone, lo que se le obliga). Por cada
    ajuste, el primer grupo suyo de la lista que diga algo de él; si ninguno, lo de todo el mundo."""
    mine = [g for g in vscode.get("groups") or [] if g["group_uid"] in groups]
    keys = set(settings()) or {k for e in [vscode, *mine] for k in (*e.get("proposed", {}), *e.get("required", {}))}
    proposed, required = {}, {}
    for key in keys:
        said = next((d for d in (_decides(g, key) for g in mine) if d), None) or _decides(vscode, key)
        if said and said[0] == PROPOSED:
            proposed[key] = said[1]
        elif said and said[0] == REQUIRED:
            required[key] = said[1]
    return proposed, required


def revision(values: dict) -> str:
    """Una huella de lo que se fija: la extensión sabe así si cambió."""
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _text(nls: dict, ref) -> str:
    """«%cfg.pollSeconds%» → su texto (Markdown)."""
    ref = str(ref or "")
    return str(nls.get(ref[1:-1], ref)) if ref.startswith("%") and ref.endswith("%") else ref


def group_entry(vscode: dict, group_uid: str) -> dict:
    """El perfil de un grupo (vacío si aún no está en la lista)."""
    return next((g for g in vscode.get("groups") or [] if g["group_uid"] == group_uid),
                {"group_uid": group_uid, "proposed": {}, "required": {}, "free": [], "inherit": True})


def items(vscode: dict, group_uid: str | None = None) -> list[dict]:
    """Cada ajuste para la página, en el idioma de ahora, del perfil de todo el mundo o de un grupo: su clave, su forma,
    su título, su tema, su descripción (Markdown), los textos de sus valores, lo que hace (``mode``: free, proposed,
    required o, en un grupo, inherit) y con qué valor, y lo de todo el mundo (``everyone_mode``/``everyone_value``)."""
    lang = get_locale()
    texts, titles = _nls("package.nls", lang), _nls("policies/policies.nls", lang)
    entry = group_entry(vscode, group_uid) if group_uid else None
    out = []
    for key, schema in settings().items():
        everyone = _decides(vscode, key) or (FREE, None)
        said = (_decides(entry, key) or (INHERIT, None)) if entry is not None else everyone
        # Los textos de sus valores: los cortos (enumItemLabels) o, si no tiene, sus descripciones
        labels = [_text(texts, ref) for ref in (schema.get("enumItemLabels") or schema.get("markdownEnumDescriptions")
                                                or schema.get("enumDescriptions") or [])]
        value = said[1] if said[0] in (PROPOSED, REQUIRED) else (
            everyone[1] if said[0] == INHERIT and everyone[0] in (PROPOSED, REQUIRED) else schema.get("default"))
        out.append({
            "key": key, "type": schema.get("type"), "minimum": schema.get("minimum"), "maximum": schema.get("maximum"),
            # El título es el de su directiva (la misma clave con mayúscula: logLevel → LogLevel)
            "title": titles.get(key[:1].upper() + key[1:]) or key,
            "topic": _text(texts, schema.get("_topic")),
            "description": _text(texts, schema.get("markdownDescription") or schema.get("description")),
            "default": schema.get("default"),
            "choices": [(v, labels[i] if i < len(labels) else v) for i, v in enumerate(schema.get("enum") or [])],
            "mode": said[0], "value": value,
            "everyone_mode": everyone[0],
            "everyone_value": everyone[1] if everyone[0] in (PROPOSED, REQUIRED) else schema.get("default"),
        })
    return out
