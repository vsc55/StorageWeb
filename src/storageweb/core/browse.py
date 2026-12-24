"""Las columnas del explorador de archivos: cuáles hay (:data:`BROWSE_COLUMNS`), los datos de cada fila que no da el
listado (quién subió o editó, descargas, enlaces, cuándo se abrió: :func:`facts`), la disposición de cada persona
(columnas visibles, su orden y su ancho, en ``users.ui_prefs``: :func:`browse_layout`, :func:`save_browse_layout`, y lo que
cambió cada una respecto a la de serie, *Apariencia → Explorador*) y ordenar por esos datos (:func:`sort_entries`)."""
from __future__ import annotations

import json
from dataclasses import dataclass

from .. import changes
from ..clock import now_iso
from ..i18n import _, _l
from ..settings.defaults import BROWSE_COLUMN_KEYS, BROWSE_WIDTH_RANGE
from ..settings.errors import UserError
from ..text import fold, sha256_hex
from . import audit, links, people, recent, storage

# Lo que cambia un archivo o crea una carpeta: «Subido por», «Editado por», «Creada por»
AUTHOR_ACTIONS = ("upload", "copy", "edit", "mkdir")


def facts(conn, user, root: dict, rels) -> dict[str, dict]:
    """Lo que StorageWeb sabe de cada ruta de ``rels`` en ``root`` (el explorador: los detalles y sus columnas
    opcionales), por ruta: ``added`` (la última subida o creación) y ``edited`` (la última edición), cada una
    ``{at, username, user_uid, action}``; ``author`` (la más reciente de las dos), ``downloads`` (las descargas que guarda
    la auditoría), ``links`` (enlaces activos) y ``opened`` (cuándo la usó esta persona: Recientes). Cuatro
    consultas para todo el trozo. Lo puesto en el disco por otra vía no consta. La carpeta personal tiene el mismo
    objetivo (``home:/…``) para todos: ahí, solo cuenta lo de su dueño."""
    rels = list(rels)
    mine = storage.home_owner(user, root["key"]) is not None
    targets = {f"{root['address']}:/{rel}": rel for rel in rels}
    owner_uid = user["uid"] if mine else None
    out = {rel: {"added": None, "edited": None, "author": None, "downloads": 0, "links": 0, "opened": None} for rel in rels}
    for row in audit.last_on_targets(conn, targets, AUTHOR_ACTIONS, owner_uid):
        item = out[targets[row["target"]]]
        item["edited" if row["action"] == "edit" else "added"] = dict(row)
        if item["author"] is None or row["at"] > item["author"]["at"]:
            item["author"] = dict(row)
    for row in audit.count_on_targets(conn, targets, "download", owner_uid):
        out[targets[row["target"]]]["downloads"] = row["count"]
    for row in links.count_active_on(conn, root["key"], rels, now_iso(), user["id"] if mine else None):
        out[row["rel"]]["links"] = row["count"]
    for row in recent.times_of(conn, user["id"], root["key"], rels):
        out[row["rel"]]["opened"] = row["last_used_at"]
    return out


# --------------------------------------------------------------------------- las columnas del explorador
@dataclass(frozen=True)
class Column:
    """Una columna del explorador además de Nombre: su clave (la de ?sort= y la de lo guardado), su título, la clase
    de sus celdas y su ancho de serie en píxeles."""
    key: str
    label: object
    cls: str = ""
    width: int = 120


_COLUMNS = {c.key: c for c in (
    Column("type", _l("Type"), "", 110),
    Column("size", _l("Size"), "num", 110),
    Column("mtime", _l("Modified"), "col-date", 150),
    Column("added_by", _l("Uploaded by"), "", 160),
    Column("added_at", _l("Upload date"), "col-date", 150),
    Column("edited_by", _l("Edited by"), "", 160),
    Column("edited_at", _l("Edit date"), "col-date", 150),
    Column("downloads", _l("Downloads"), "num", 110),
    Column("links", _l("Shared"), "", 110),
    Column("favorite", _l("Favorite"), "", 100),
    Column("opened", _l("Used by you"), "col-date", 150),
    Column("copies", _l("Copies"), "num", 90),          # del índice de Buscar (web/views/files._with_copies)
)}
assert set(_COLUMNS) == set(BROWSE_COLUMN_KEYS), "core/files: una columna sin su clave en settings/defaults"
BROWSE_COLUMNS = tuple(_COLUMNS[k] for k in BROWSE_COLUMN_KEYS)     # en su orden de serie
BROWSE_KEYS = BROWSE_COLUMN_KEYS
NAME_WIDTH = 360                  # el ancho de serie de Nombre (lo que sobra va a la columna de sacrificio del final)
# Nombre es una columna más del orden (va donde se ponga), pero siempre se ve
NAME_COLUMN = Column("name", _l("Name"), "", NAME_WIDTH)
ORDER_KEYS = ("name", *BROWSE_KEYS)


def column(key: str) -> Column:
    """La columna ``key`` (también ``name``)."""
    return NAME_COLUMN if key == "name" else _COLUMNS[key]
BROWSE_SORTS = ("name", *BROWSE_KEYS)
FACT_SORTS = frozenset(BROWSE_KEYS) - {"size", "mtime"}     # las que ordena sort_entries (no storage.list_directory)
WIDTH_RANGE = BROWSE_WIDTH_RANGE


def builtin_width(key: str) -> int | None:
    """El ancho de serie de StorageWeb de una columna (``name``: Nombre); ``None`` si no existe."""
    return NAME_WIDTH if key == "name" else (_COLUMNS[key].width if key in _COLUMNS else None)


def clean_layout(raw, cfg: dict) -> dict | None:
    """Lo que manda la página (o lo guardado), validado: ``order`` (todas las claves, las que falten al final),
    ``shown`` (las visibles), ``widths`` (píxeles por clave, también ``name``: solo las que la persona cambió) y
    ``details`` (el panel de la derecha abierto). Lo que falte, lo de serie de este servidor
    (``tables.browse_columns``/``browse_details``). ``None`` si no es un objeto."""
    if not isinstance(raw, dict):
        return None
    st = cfg["tables"]
    order = [k for k in dict.fromkeys(str(k) for k in raw.get("order") or st["browse_columns"]) if k in ORDER_KEYS]
    if "name" not in order:                     # lo guardado antes de poder moverla: la primera, como era
        order.insert(0, "name")
    order += [k for k in ORDER_KEYS if k not in order]
    shown = raw.get("shown")
    shown = {str(s) for s in shown} if isinstance(shown, list) else set(st["browse_columns"])
    shown.add("name")                           # Nombre siempre se ve
    # Solo los anchos propios: uno igual al de serie de ahora no lo es (sigue a lo que se ponga en el servidor)
    widths = {}
    for key, value in (raw.get("widths") or {}).items() if isinstance(raw.get("widths"), dict) else ():
        if key in ORDER_KEYS and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = int(min(max(value, WIDTH_RANGE[0]), WIDTH_RANGE[1]))
            if value != st["browse_widths"].get(key, builtin_width(key)):
                widths[key] = value
    details = raw.get("details")
    return {"order": order, "shown": [k for k in order if k in shown], "widths": widths,
            "details": details if isinstance(details, bool) else st["browse_details"]}


def browse_layout(user, cfg: dict) -> dict:
    """Cómo ve esta persona el explorador (lo suyo, ``users.ui_prefs[browse]``, sobre lo de serie de este servidor;
    ``user=None``: solo lo de serie, para *Sistema → Apariencia*): ``columns`` (Nombre y las de
    :data:`BROWSE_COLUMNS` en su orden, cada una con ``visible``, ``keep`` —Nombre: siempre se ve—, ``width``,
    ``default_width`` —el de serie aquí— y ``builtin_width`` —el de StorageWeb—), ``shown`` (las claves visibles,
    en orden, Nombre incluida), ``name_width``/``name_default``, ``custom_widths``
    (alguna con su ancho propio) y ``details`` (el panel de la derecha abierto)."""
    mine = people.ui_pref(user, "browse") if user is not None else None
    layout = clean_layout(mine or {}, cfg)
    system = cfg["tables"]["browse_widths"]
    columns = [{"key": k, "label": column(k).label, "cls": column(k).cls,
                "width": layout["widths"].get(k, system.get(k, column(k).width)),
                "default_width": system.get(k, column(k).width), "builtin_width": column(k).width,
                "visible": k in layout["shown"], "keep": k == "name"}
               for k in layout["order"]]
    name_default = system.get("name", NAME_WIDTH)
    name_width = layout["widths"].get("name", name_default)
    # La revisión de lo que ve (lo suyo sobre lo de serie): cambia si cambia cualquiera de los dos; con ella el
    # explorador abierto sabe si lo que va a guardar parte de lo de ahora (files.layout_save) y si ponerse al día
    seen = {"columns": [(c["key"], c["visible"], c["width"]) for c in columns], "details": layout["details"]}
    revision = sha256_hex(json.dumps(seen, separators=(",", ":")))[:12]
    return {"revision": revision, "columns": columns, "shown": layout["shown"], "name_width": name_width,
            "name_default": name_default, "name_builtin": NAME_WIDTH, "custom_widths": bool(layout["widths"]),
            "own_widths": layout["widths"],
            "details": layout["details"], "custom": mine is not None}


def save_browse_layout(conn, user, raw, cfg: dict) -> dict:
    """Guarda la disposición del explorador de esta persona (``None`` o ``{"reset": true}``: la de serie)."""
    if raw is None or (isinstance(raw, dict) and raw.get("reset")):
        people.set_ui_pref(conn, user, "browse", None)
    else:
        clean = clean_layout(raw, cfg)
        if clean is None:
            raise UserError(_("The layout of the table is not valid."))
        # Igual que lo de serie: no es suyo (seguirá a lo que se ponga en el servidor)
        people.set_ui_pref(conn, user, "browse", None if clean == clean_layout({}, cfg) else clean)
    changes.bump(changes.layout_of(user["id"]), changes.LAYOUTS)
    return browse_layout(people.get_by_id(conn, user["id"]), cfg)


def layout_differences(layout: dict, cfg: dict) -> dict:
    """En qué se aparta una disposición (:func:`browse_layout`) de lo de serie de este servidor: ``keys`` (las
    columnas con otra visibilidad, posición o ancho propio, y ``name`` con ancho propio), ``columns`` (otras o en otro
    orden), ``widths`` (cuántos anchos propios) y ``details`` (el panel distinto)."""
    default = clean_layout({}, cfg)
    keys = set(layout["own_widths"])
    for key in ORDER_KEYS:
        mine = layout["shown"].index(key) if key in layout["shown"] else None
        base = default["shown"].index(key) if key in default["shown"] else None
        if mine != base:
            keys.add(key)
    return {"keys": keys, "columns": layout["shown"] != default["shown"], "widths": len(layout["own_widths"]),
            "details": layout["details"] != default["details"]}


def custom_layouts(conn, cfg: dict) -> list[dict]:
    """Quién tiene su propio explorador (``users.ui_prefs[browse]``), para *Sistema → Apariencia → Explorador*: la cuenta
    (``user``), las columnas que ve (``labels``) y :func:`layout_differences`."""
    out = []
    for user in people.with_ui_pref(conn, "browse"):
        layout = browse_layout(user, cfg)
        out.append({"user": user, "labels": [column(k).label for k in layout["shown"]],
                    **layout_differences(layout, cfg)})
    return out


def reset_layouts(conn, users) -> int:
    """Devuelve a lo de serie el explorador de esas personas (lo que hace *Volver a las columnas de serie*);
    cuántas tenían algo propio."""
    done = 0
    for user in users:
        if people.ui_pref(user, "browse") is not None:
            people.set_ui_pref(conn, user, "browse", None)
            changes.bump(changes.layout_of(user["id"]), changes.LAYOUTS)
            done += 1
    return done


def sort_entries(entries: list[dict], facts: dict[str, dict], key: str, descending: bool, *,
                 favorites: set[str] = frozenset(), name_of=None) -> list[dict]:
    """Ordena lo de una carpeta por una de :data:`FACT_SORTS` (``facts``: :func:`facts` de todas). Las carpetas
    siguen primero; lo que no tiene ese dato va al final en los dos sentidos; desempate por nombre. ``name_of(row)``:
    cómo se llama la persona de una fila de la auditoría (de serie, su nombre de cuenta)."""
    name_of = name_of or (lambda row: row["username"] or "")

    def value(e):
        f = facts.get(e["rel"]) or {}
        if key == "type":
            return "" if e["is_dir"] else fold(e.get("ext") or "")
        if key in ("added_by", "edited_by"):
            row = f.get("added" if key == "added_by" else "edited")
            return fold(name_of(row)) if row else None
        if key in ("added_at", "edited_at"):
            row = f.get("added" if key == "added_at" else "edited")
            return row["at"] if row else None
        if key == "opened":
            return f.get("opened")
        if key == "favorite":
            return 1 if e["rel"] in favorites else None
        return f.get(key) or None                           # downloads, links: 0 = sin dato

    ordered = sorted(entries, key=lambda e: e["name"].lower())
    known = [e for e in ordered if value(e) is not None]
    known.sort(key=value, reverse=descending)
    rest = [e for e in ordered if value(e) is None]
    return [e for e in known + rest if e["is_dir"]] + [e for e in known + rest if not e["is_dir"]]
