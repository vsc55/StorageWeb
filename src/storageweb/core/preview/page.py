"""Lo que enseña *Sistema → Vista previa* además de sus campos, solo datos: *Ahora* (lo abierto en el visor por tipo y
por columna, lo descargado y cuánto se podría haber visto, lo más descargado que no se puede ver —con si se puede
añadir a la lista—, lo más abierto, quién usa más el visor y la cronología), *¿Se abre este archivo?* (con las listas
escritas, aunque no estén guardadas) y la tarea de las miniaturas. Sale de la auditoría (``download``: ``view`` en el
visor, vacío al descargar desde la web) y del historial de la tarea; nunca recorre carpetas."""
from __future__ import annotations

from ...db.types import Connection
from ...clock import parse_iso, zone_of
from ...i18n import _, _l
from .. import audit, maintenance, periods
from ..audit.details import parent_target, split_target, value_of
from . import MEDIA_SETTINGS, _MEDIA_KIND, extension, kind_of, media_kind

STORY_SCAN = 20000
STORY_SHOWN = 12
RUN_GAP_MINUTES = 15
TOP_SHOWN = 5
UNVIEWABLE_SHOWN = 6
THUMB_TASK = "thumbnail_cleanup"
# Lo que se abre en el visor, por tipo (el texto con lo de marcado: HTML y SVG se ven como código), en este orden
KINDS = ("markdown", "text", "image", "pdf", "video", "audio")
KIND_LABELS = {"markdown": _l("Markdown"), "text": _l("Text and code"), "image": _l("Images"), "pdf": "PDF",
               "video": _l("Video"), "audio": _l("Audio")}
KIND_SERIES = {"markdown": "series-1", "text": "series-2", "image": "series-3", "pdf": "series-4", "video": "series-5", "audio": "series-6"}
# Los cuatro tipos de medios de la pestaña Visor, en este orden, con su icono (_icons.html) y cuántas extensiones de
# ejemplo se enseñan en su tarjeta
MEDIA_ICONS = {"image": "image", "pdf": "file", "video": "video", "audio": "music"}
MEDIA_EXAMPLES = 4
# Lo que no tiene sentido abrir como texto aunque se añada a la lista (documentos de oficina, comprimidos, programas):
# de esas no se ofrece «Añadir»
BINARY = frozenset({"doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp", "rtf", "pages", "numbers",
                    "key", "zip", "rar", "7z", "gz", "tgz", "bz2", "xz", "tar", "iso", "dmg", "img", "exe", "msi",
                    "dll", "so", "bin", "apk", "jar", "class", "psd", "ai", "indd", "sketch", "fig", "heic", "tif",
                    "tiff", "raw", "cr2", "nef", "mkv", "avi", "wmv", "flv", "mov", "m4a", "wma", "db", "sqlite",
                    "mdb", "accdb", "pst", "ost", "eml", "msg", "vsix", "deb", "rpm", "pkg", "cab"})


def _name(target: str | None) -> str:
    return split_target(target)[1].rpartition("/")[2]


def kind_shown(name: str, options: dict) -> str:
    """Con qué tipo se abre (o se abrió) un archivo en el visor, aunque hoy no se abriera (:data:`KINDS`)."""
    kind = kind_of(name, {**options, "enabled": True, "blocked_extensions": ()}) or media_kind(extension(name))
    return "text" if kind in (None, "", "markup") else kind


def is_web_download(row) -> bool:
    """Si un ``download`` es una descarga desde la web (sin detalle: ni el visor, ni WebDAV, ni la papelera…)."""
    return not (row["detail"] or "")


def overview(conn: Connection, cfg: dict, period: str) -> dict:
    """*Ahora*: el periodo (columnas de lo abierto por :data:`KINDS`), lo abierto (``opened``, ``people``, ``files``,
    ``by_kind``), lo descargado desde la web (``downloaded``, ``viewable`` de eso que se podría haber visto), lo que no
    se puede ver (``unviewable``: extensión, descargas, ``state`` ``offer``/``blocked``/``binary``; ``unviewable_count``,
    ``unviewable_exts``), lo más abierto (``top``), quién usa más el visor (``users``) y la cronología (``story``)."""
    options = cfg["preview"]
    zone = zone_of(cfg)
    frame = periods.frame(period, zone)
    rows = audit.recent(conn, limit=STORY_SCAN, actions=("download", "settings_updated"), since=frame.since)
    if frame.period == "all" and rows:
        frame = periods.frame(period, zone, oldest=rows[-1]["at"])
    counts = [dict.fromkeys(KINDS, 0) for _s in frame.starts]
    by_kind = dict.fromkeys(KINDS, 0)
    files: dict[str, int] = {}
    users: dict[str, dict] = {}
    exts: dict[str, int] = {}
    blocked = set(options.get("blocked_extensions") or ())
    opened = downloaded = viewable = 0
    for row in rows:
        if row["action"] != "download":
            continue
        name = _name(row["target"])
        if value_of(row["detail"], "mode") == "view":
            kind = kind_shown(name, options)
            opened += 1
            by_kind[kind] += 1
            files[row["target"]] = files.get(row["target"], 0) + 1
            who = row["username"] or ""
            if who:
                u = users.setdefault(who, {"username": who, "user_uid": row["user_uid"], "count": 0})
                u["count"] += 1
            at = frame.place(row["at"])
            if at is not None:
                counts[at][kind] += 1
        elif is_web_download(row):
            downloaded += 1
            if kind_of(name, options):
                viewable += 1
            else:
                ext = extension(name) or (name.lower()[1:] if name.startswith(".") else "")
                if ext:
                    exts[ext] = exts.get(ext, 0) + 1
    unviewable = []
    for ext, n in sorted(exts.items(), key=lambda kv: kv[1], reverse=True)[:UNVIEWABLE_SHOWN]:
        state = "blocked" if ext in blocked else ("binary" if ext in BINARY or media_kind(ext) else "offer")
        unviewable.append({"ext": ext, "count": n, "state": state})
    top_files = [{"target": t, "name": _name(t), "where": split_target(parent_target(t))[1] or split_target(t)[0],
                  "count": n} for t, n in sorted(files.items(), key=lambda kv: kv[1], reverse=True)[:TOP_SHOWN]]
    top_users = sorted(users.values(), key=lambda u: u["count"], reverse=True)[:TOP_SHOWN]
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), "opened_count": opened,
            "user_count": len(users), "file_count": len(files), "by_kind": by_kind, "downloaded": downloaded,
            "viewable_count": viewable, "viewable_percent": round(viewable * 100 / downloaded) if downloaded else None,
            "unviewable": unviewable, "unviewable_count": sum(exts.values()), "unviewable_exts": len(exts),
            "most_unviewable": (unviewable[0]["count"] if unviewable else 0) or 1,
            "top": top_files, "users": top_users, "most_users": (top_users[0]["count"] if top_users else 0) or 1,
            "story": periods.by_day(story(conn, rows, options, frame.since), zone)}


def story(conn: Connection, rows, options: dict, since: str | None) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_SHOWN`): lo abierto en el visor por una
    persona en una carpeta, seguido (a menos de :data:`RUN_GAP_MINUTES`), en una línea (``opened``: ``count`` y
    ``kinds``); las descargas seguidas de lo que no se puede ver (``unviewable``: ``exts``); los cambios de estos
    ajustes (``settings``) y lo que borró la limpieza de miniaturas (``cleanup``: ``count``)."""
    items: list[dict] = []
    for row in rows:                                     # lo más reciente primero
        if row["action"] == "settings_updated":
            if "preview" in value_of(row["detail"], "section").split(","):
                if len(items) >= STORY_SHOWN:
                    break
                items.append({"kind": "settings", "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                              "user_uid": row["user_uid"]})
            continue
        name = _name(row["target"])
        if value_of(row["detail"], "mode") == "view":
            kind, extra = "opened", kind_shown(name, options)
        elif is_web_download(row) and not kind_of(name, options):
            kind, extra = "unviewable", extension(name) or name
        else:
            continue
        where = parent_target(row["target"])
        last = items[-1] if items else None
        if (last and last["kind"] == kind and last["username"] == (row["username"] or "") and last["parent_target"] == where
                and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
            last["first_at"] = row["at"]
            last["count"] += 1
            last["parts"][extra] = last["parts"].get(extra, 0) + 1
            continue
        if len(items) >= STORY_SHOWN:
            break
        items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                      "user_uid": row["user_uid"], "parent_target": where, "parent_rel": split_target(where)[1], "name": name, "count": 1,
                      "parts": {extra: 1}})
    for run in maintenance.history(conn, THUMB_TASK, STORY_SHOWN):
        removed = sum(f["value"] for f in (run["result"] or {}).get("figures", []) if f["value"])
        when = run["finished_at"] or run["started_at"]
        if removed and when and (not since or when >= since):
            items.append({"kind": "cleanup", "first_at": when, "last_at": when, "count": removed})
    return sorted(items, key=lambda it: it["last_at"], reverse=True)[:STORY_SHOWN]


def media(options: dict, counts: dict) -> list[dict]:
    """Las tarjetas de *Visor*, una por tipo de medio: su ajuste (``field``: ``preview.images``…; ``name``: el del formulario),
    si está encendido, su nombre, su icono, unas extensiones de ejemplo (``exts``: como mucho :data:`MEDIA_EXAMPLES`,
    ``has_more`` si hay más) y cuántos se abrieron en el periodo de *Ahora* (``opened``)."""
    out = []
    for kind, setting in MEDIA_SETTINGS.items():
        exts = [ext for ext, k in _MEDIA_KIND.items() if k == kind]
        out.append({"kind": kind, "field": f"preview.{setting}", "name": f"preview_{setting}",
                    "on": bool(options.get(setting, True)), "label": KIND_LABELS[kind], "icon": MEDIA_ICONS[kind],
                    "exts": exts[:MEDIA_EXAMPLES], "has_more": len(exts) > MEDIA_EXAMPLES, "opened_count": counts.get(kind, 0)})
    return out


def probe_examples(options: dict, unviewable: list[dict]) -> list[str]:
    """Con qué nombres empieza *¿Se abre este archivo?* (como si ya se hubieran probado): uno de la extensión más
    descargada que no se puede ver (si no hay, ``.conf``), uno que se abre por su nombre, una imagen y uno de la primera
    bloqueada."""
    offer = next((u["ext"] for u in unviewable if u["state"] == "offer"), "conf")
    names = [f"{_('report')}.{offer}", "README", f"{_('plan')}.png"]
    blocked = sorted(options.get("blocked_extensions") or ())
    if blocked:
        names.append(f"{_('production')}.{'env' if 'env' in blocked else blocked[0]}")
    return names


def test_names(options: dict, names) -> list[dict]:
    """*¿Se abre este archivo?*: con ``options`` (los ajustes escritos, aunque no estén guardados), qué pasa con cada
    nombre: ``state`` ``open`` (``kind``), ``download`` (``reason``: ``off`` —el visor apagado—, ``media_off`` —su tipo
    apagado—, ``not_listed``) o ``blocked``; ``name_rule`` si se abre por su nombre (README…)."""
    out = []
    for raw in names:
        name = str(raw).strip().replace("\\", "/").rpartition("/")[2]
        if not name:
            continue
        ext = extension(name)
        dotname = name.lower()[1:] if not ext and name.startswith(".") else ""
        blocked = set(options.get("blocked_extensions") or ())
        kind = kind_of(name, options)
        row = {"name": name, "ext": ext or dotname, "kind": kind_shown(name, options) if kind else "", "state": "open",
               "reason": "", "name_rule": bool(kind and not ext and not dotname),
               "offer": bool(not kind and (ext or dotname) and (ext or dotname) not in BINARY and not media_kind(ext))}
        if ext in blocked or (dotname and dotname in blocked):
            row.update(state="blocked", offer=False)
        elif not kind:
            row["state"] = "download"
            if not options.get("enabled", True):
                row["reason"] = "off"
            elif media_kind(ext):
                row.update(reason="media_off", offer=False)
            else:
                row["reason"] = "not_listed"
        out.append(row)
    return out


def thumb_task(conn: Connection) -> dict:
    """La tarea de las miniaturas: su nombre, cada cuánto y su última vuelta (``when``, ``result``)."""
    task = maintenance.find_task(THUMB_TASK)
    last = next(iter(maintenance.history(conn, THUMB_TASK, 1)), None)
    return {"name": THUMB_TASK, "label": task.label if task else THUMB_TASK, "hint": task.hint if task else "",
            "last_at": (last["finished_at"] or last["started_at"]) if last else None, "result": last["result"] if last else None}
