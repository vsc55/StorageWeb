"""Lo que enseña *Sistema → Copias de seguridad* además de sus campos, solo datos: *Ahora* (las copias hechas en el
periodo por quién las hizo, las fallidas, lo enviado fuera, las restauraciones, lo que ocupa cada copia, lo que lleva
y la cronología), cada copia de la lista con su origen, su versión y si también está fuera (*Copias*), las últimas
vueltas de la tarea (*Automáticas*), los últimos envíos (*Fuera del servidor*) y las restauraciones (*Restaurar*).
Sale de la auditoría (``backup_*``), del manifiesto de cada copia (leído una vez por fichero: :func:`peek`) y del
historial de la tarea; nunca conecta con la ubicación externa (eso solo al pedir «Ver las copias de allí»)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from sqlite3 import Connection

from ...clock import parse_iso, zone_of
from ...i18n import _l
from .. import audit, maintenance, periods
from . import archive

TASK = "backup"
ROWS = 20000                  # lo que se lee de la auditoría como mucho para un periodo
STORY_ITEMS = 12
RUN_GAP_MINUTES = 15          # los borrados seguidos de una persona, en una línea
RUNS = 5                      # *Automáticas*: las últimas vueltas de la tarea
SENDS = 10                    # *Fuera del servidor*: los últimos envíos
RESTORATIONS = 5
SIZES = 12                    # *Ahora*: lo que ocupa cada copia, las últimas
SLOTS = 14                    # *Automáticas*: una casilla por copia de la rotación, si se guardan como mucho tantas
ACTIONS = ("backup_created", "backup_failed", "backup_downloaded", "backup_deleted", "backup_uploaded",
           "backup_restored", "backup_offsite", "backup_offsite_failed", "backup_fetched")
# Las copias hechas, por quién las hizo (el gráfico), en este orden y con el color de su serie
ORIGINS = ("auto", "web", "cli", "failed")
ORIGIN_LABELS = {"auto": _l("Automatic copy"), "web": _l("From the web"), "cli": _l("Command line copy"),
                 "failed": _l("Failed")}
ORIGIN_SERIES = {"auto": "m1", "web": "m2", "cli": "m3", "failed": "failed"}
# De dónde salió cada copia de la lista (también las que no se hacen: subidas, traídas, las de antes de restaurar)
KINDS = {**{k: ORIGIN_LABELS[k] for k in ("auto", "web", "cli")}, "upload": _l("Uploaded copy"),
         "fetched": _l("Brought back"), "pre": _l("Before restoring")}
# El icono de cada origen (_icons.html): el círculo de cada copia en la lista de *Restaurar* y en su ficha
KIND_ICONS = {"auto": "clock", "web": "globe", "cli": "code", "upload": "upload", "fetched": "download", "pre": "restore",
              "": "file"}
HISTORY = ("backup_created", "backup_uploaded", "backup_fetched", "backup_downloaded", "backup_offsite",
           "backup_offsite_failed", "backup_restored")
# Lo que lleva cada copia (los ficheros de dentro), en este orden
CONTENTS = (("storageweb.db", _l("Database")), ("config.json", "config.json"), ("secret_key", "secret_key"),
            ("secrets.key", "secrets.key"))
# *Restaurar → Qué lleva*: qué es cada fichero, en una línea, y su icono (_icons.html)
FILE_HINTS = {"storageweb.db": (_l("Users, groups, shared folders, settings saved from the web, tokens and the audit log"),
                                "server"),
              "config.json": (_l("The configuration file of the server"), "settings"),
              "secret_key": (_l("The key that signs the sessions"), "key"),
              "secrets.key": (_l("The key of the encrypted secrets of the settings"), "lock"),
              "manifest.json": (_l("Which backup it is: StorageWeb version, schema and date"), "info")}
PRE_LABEL = "antes-de-restaurar"
# Cada suceso de una copia (:func:`events`): su icono (_icons.html) y su tono, si no es el normal
EVENT_ICONS = {"created": "save", "uploaded": "upload", "fetched": "download", "downloaded": "download",
               "offsite": "cloud", "offsite_failed": "alert", "restored": "restore"}
EVENT_TONES = {"offsite_failed": "bad", "restored": "warn"}
INFO_EVENTS = 4               # la ventana ⓘ: los últimos sucesos (sin scroll; el resto, en la auditoría)

_PEEKED: dict[tuple, dict] = {}
_REMOVED = re.compile(r"\(-(\d+)\)")
_RESTORED = re.compile(r"schema (\S+)->(\S+); safety (\S+); sessions (\d+)")


def _key(path: Path) -> tuple | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (str(path), stat.st_mtime_ns, stat.st_size)


def _info(path: Path) -> dict:
    """Lo que se sabe de una copia sin abrirla (:func:`archive.info`: su fichero de al lado), recordado mientras no
    cambie; ``{"error": …}`` si no se puede leer."""
    key = _key(path)
    if key is None:
        return {"error": "missing"}
    if key not in _PEEKED:
        try:
            _PEEKED[key] = archive.info(path)
        except (archive.BackupError, OSError) as exc:
            _PEEKED[key] = {"error": str(exc)}
        if len(_PEEKED) > 200:
            _PEEKED.pop(next(iter(_PEEKED)))
    return _PEEKED[key]


def peek(path: Path) -> dict:
    """El manifiesto de una copia (``manifest``) o ``{"error": …}`` si no se puede leer (:func:`_info`)."""
    found = _info(path)
    return {"error": found["error"]} if "error" in found else {"manifest": found["manifest"]}


def sizes(path: Path) -> dict:
    """Lo que ocupa cada fichero de una copia (:func:`_info`); ``{}`` si no se puede leer."""
    return _info(path).get("sizes") or {}


def rows(conn: Connection, items: list[dict], folder: Path) -> list[dict]:
    """*Copias*: cada copia de la lista (``items``, la más nueva primero: ``name``, ``size``, ``created``) con su origen
    (``kind``: :data:`KINDS`, y quién: ``user``/``uid``), su versión (``version``, ``schema``), si entra en la
    rotación (``rotates``) y si también está fuera del servidor (``offsite`` ``sent``/``failed``/vacío; ``resent``:
    enviada después de un fallo). Una consulta a la auditoría para toda la lista."""
    names = [b["name"] for b in items]
    last: dict[str, dict] = {}
    for row in audit.last_on_targets(conn, names, ("backup_created", "backup_uploaded", "backup_fetched",
                                                   "backup_offsite", "backup_offsite_failed")):
        last.setdefault(row["target"], {})[row["action"]] = row
    out = []
    for b in items:
        acts = last.get(b["name"], {})
        made, who = acts.get("backup_created"), None
        if PRE_LABEL in b["name"]:
            kind = "pre"
        elif acts.get("backup_uploaded"):
            kind, who = "upload", acts["backup_uploaded"]
        elif acts.get("backup_fetched"):
            kind, who = "fetched", acts["backup_fetched"]
        elif made:
            kind = made["detail"] if made["detail"] in ("auto", "web", "cli") else "web"
            who = made if kind == "web" else None
        else:
            kind = ""
        sent, failed = acts.get("backup_offsite"), acts.get("backup_offsite_failed")
        offsite = "sent" if sent and (not failed or sent["at"] >= failed["at"]) else ("failed" if failed else "")
        manifest = peek(folder / b["name"]).get("manifest") or {}
        out.append({**b, "kind": kind, "username": (who["username"] or "") if who else "",
                    "user_uid": who["user_uid"] if who else None, "version": manifest.get("storageweb_version") or "",
                    "schema": manifest.get("schema_version"), "readable": bool(manifest),
                    "rotates": archive.in_rotation(b["name"]), "offsite": offsite,
                    "resent": offsite == "sent" and failed is not None})
    return out


def listing(cfg: dict, items: list[dict], free: int | None) -> dict:
    """*Copias*: la lista por días (``groups``: :func:`periods.by_day`, cada copia con ``last`` = cuándo se hizo),
    cuántas hay de cada origen (``kinds``: ``kind``, ``label``, ``count``, ``size``; para los filtros) y lo que ocupan frente
    al disco (``space``: un trozo por copia —``segments``: ``kind``, ``percent``, ``name``, ``size``—, ``size``, ``free``,
    las de la rotación frente a cuántas se guardan y cuánto ocuparían las que aún caben: ``left``, ``left_bytes``)."""
    rotating = [b for b in items if b["rotates"]]
    keep = int(cfg["maintenance"].get("backup_keep_count") or 0)
    used = sum(b["size"] for b in items)
    whole = used + (free or 0)
    kinds = []
    for kind in (*KINDS, ""):
        mine = [b for b in items if b["kind"] == kind]
        if mine:
            kinds.append({"kind": kind, "label": KINDS.get(kind, ""), "count": len(mine), "size": sum(b["size"] for b in mine)})
    left = max(keep - len(rotating), 0) if keep else 0
    average = (sum(b["size"] for b in rotating) / len(rotating)) if rotating else 0
    space = {"size": used, "free": free, "count": len(items), "rotating": len(rotating), "keep": keep, "fit_count": left,
             "fit_size": int(left * average),
             "segments": [{"kind": b["kind"], "name": b["name"], "size": b["size"], "created_at": b["created_at"],
                           "percent": round(b["size"] * 100 / whole, 3) if whole else 0} for b in reversed(items)]}
    return {"groups": periods.by_day([{**b, "last_at": b["created_at"]} for b in items], zone_of(cfg)), "kinds": kinds,
            "space": space}


def overview(conn: Connection, cfg: dict, period: str, items: list[dict], folder: Path) -> dict:
    """*Ahora*: el periodo (``period``, ``step``, ``columns`` por :data:`ORIGINS`), las copias hechas (``made``,
    ``total``), lo enviado fuera (``sent``, ``send_failed``), las restauraciones (``restored``, ``last_restore``),
    la más nueva (``newest``), las de la rotación frente a cuántas se guardan (``rotating``, ``keep``, ``oldest``,
    ``goes_next``: la más antigua se irá con la próxima; ``others``: las que no rotan), lo que ocupan (``size``,
    ``sizes`` de la más antigua a la más nueva, ``free`` en el disco), lo que lleva la más nueva (``contents``) y la
    cronología (``story``). ``items``: :func:`rows`."""
    zone = zone_of(cfg)
    frame = periods.frame(period, zone)
    found = audit.recent(conn, limit=ROWS, actions=ACTIONS, since=frame.since)
    if frame.period == "all" and found:
        frame = periods.frame(period, zone, oldest=found[-1]["at"])
    counts = [dict.fromkeys(ORIGINS, 0) for _s in frame.starts]
    made = dict.fromkeys(ORIGINS, 0)
    sent = send_failed = restored = 0
    for row in found:
        action, origin = row["action"], None
        if action == "backup_created":
            origin = row["detail"] if row["detail"] in ("auto", "web", "cli") else "web"
        elif action == "backup_failed":
            origin = "failed"
        elif action == "backup_offsite":
            sent += 1
        elif action == "backup_offsite_failed":
            send_failed += 1
        elif action == "backup_restored":
            restored += 1
        if origin:
            made[origin] += 1
            at = frame.place(row["at"])
            if at is not None:
                counts[at][origin] += 1
    last_restore = next(iter(audit.recent(conn, limit=1, actions=("backup_restored",))), None)
    rotating = [b for b in items if b["rotates"]]
    keep = int(cfg["maintenance"].get("backup_keep_count") or 0)
    sized = list(reversed(rotating or items))[-SIZES:]
    # Automáticas: una casilla por copia que se guarda (de la más antigua a la más nueva), las libres y la que se irá
    kept = list(reversed(rotating))[-keep:] if keep else []
    goes_next = bool(keep) and len(rotating) >= keep
    slots = [{"created_at": b["created_at"], "next": goes_next and i == 0} for i, b in enumerate(kept)] if keep <= SLOTS else []
    newest = items[0] if items else None
    inside = sizes(folder / newest["name"]) if newest else {}
    try:
        free = shutil.disk_usage(folder).free if folder.is_dir() else None
    except OSError:
        free = None
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), "made": made,
            "total": sum(made[k] for k in ("auto", "web", "cli")), "sent": sent, "send_failed": send_failed,
            "restored": restored, "last_restore": last_restore["at"] if last_restore else None,
            "newest": newest, "rotating": len(rotating), "keep": keep,
            "oldest": rotating[-1] if rotating else None, "goes_next": goes_next, "slots": slots,
            "free_slots": max(keep - len(kept), 0) if slots or (keep and keep <= SLOTS) else 0,
            "others": len(items) - len(rotating), "size": sum(b["size"] for b in items),
            "sizes": [{"created_at": b["created_at"], "size": b["size"]} for b in sized],
            "most_size": max((b["size"] for b in sized), default=0) or 1, "free": free,
            "contents": [{"name": name, "label": label, "size": inside[name]} for name, label in CONTENTS
                         if name in inside],
            "story": periods.by_day(story(found, {b["name"]: b for b in items}), zone)}


def story(found, by_name: dict) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_ITEMS`): las copias hechas (``created``,
    con ``origin`` y ``size``; con su envío fuera, si fue a la vez: ``sent``, ``removed``), las fallidas
    (``failed``), los envíos fuera aparte (``offsite``) y los fallidos (``offsite_failed``), lo descargado, subido,
    traído y restaurado, y los borrados seguidos de una persona en una línea (``deleted``: ``count``)."""
    items: list[dict] = []
    kinds = {"backup_created": "created", "backup_failed": "failed", "backup_downloaded": "downloaded",
             "backup_deleted": "deleted", "backup_uploaded": "uploaded", "backup_restored": "restored",
             "backup_offsite": "offsite", "backup_offsite_failed": "offsite_failed", "backup_fetched": "fetched"}
    for row in found:                                   # lo más reciente primero
        kind, name, detail = kinds[row["action"]], row["target"] or "", row["detail"] or ""
        last = items[-1] if items else None
        close = last and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60
        if kind == "created" and close and last["kind"] == "offsite" and last["name"] == name:
            # La copia y su envío fuera, a la vez (la automática, «Hacer una copia ahora»): en una línea
            removed = _REMOVED.search(last["detail"])
            last.update(kind="created", first_at=row["at"], sent=_where(last["detail"]),
                        removed=int(removed.group(1)) if removed else 0, origin=_origin(detail),
                        username=row["username"] or "", user_uid=row["user_uid"])
            continue
        if kind == "deleted" and close and last["kind"] == "deleted" and last["username"] == (row["username"] or ""):
            last["first_at"] = row["at"]
            last["count"] += 1
            continue
        if len(items) >= STORY_ITEMS:
            break
        restored = _RESTORED.search(detail) if kind == "restored" else None
        items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                      "user_uid": row["user_uid"], "name": name, "detail": detail, "count": 1,
                      "origin": _origin(detail) if kind == "created" else "",
                      "size": (by_name.get(name) or {}).get("size"), "sent": "", "removed": 0,
                      "where": _where(detail) if kind in ("offsite", "fetched") else "",
                      "error": detail if kind == "failed" else (detail.split(": ", 1)[-1] if kind == "offsite_failed" else ""),
                      "schema_from": restored.group(1) if restored else "", "schema_to": restored.group(2) if restored else "",
                      "safety": restored.group(3) if restored else "", "sessions": int(restored.group(4)) if restored else 0})
    return items


def _origin(detail: str) -> str:
    return detail if detail in ("auto", "web", "cli") else "web"


def _where(detail: str) -> str:
    """La dirección de la carpeta de fuera en el detalle de un envío (sin el «(-N)» de las borradas allí)."""
    return _REMOVED.sub("", detail).strip()


def runs(conn: Connection) -> list[dict]:
    """*Automáticas*: las últimas vueltas de la tarea (:func:`maintenance.history`)."""
    return maintenance.history(conn, TASK, RUNS)


def sends(conn: Connection) -> list[dict]:
    """*Fuera del servidor*: los últimos envíos, del más antiguo al más nuevo (``ok``, ``at``, ``name``)."""
    found = audit.recent(conn, limit=SENDS, actions=("backup_offsite", "backup_offsite_failed"))
    return [{"ok": r["action"] == "backup_offsite", "at": r["at"], "name": r["target"] or ""} for r in reversed(found)]


def contents(path: Path) -> dict:
    """*Restaurar → Qué lleva*: los ficheros de una copia (``files``, :data:`CONTENTS` primero) con qué es cada uno
    (``hint``, ``icon``: :data:`FILE_HINTS`), lo que ocupa y su parte del total (``percent``), el total sin comprimir
    (``total``) y lo que ocupa la copia (``packed``)."""
    found = sizes(path)
    known = [n for n, _label in CONTENTS]
    labels = dict(CONTENTS)
    total = sum(found.values())
    files = []
    for n in [*[k for k in known if k in found], *sorted(k for k in found if k not in known)]:
        hint, icon = FILE_HINTS.get(n, ("", "file"))
        files.append({"name": n, "label": labels.get(n, n), "size": found[n], "hint": hint, "icon": icon,
                      "percent": round(found[n] * 100 / total, 1) if total else 0})
    try:
        packed = path.stat().st_size
    except OSError:
        packed = 0
    return {"files": files, "total": total, "packed": packed}


def events(conn: Connection, name: str, limit: int = 30) -> list[dict]:
    """Lo que se ha hecho con una copia (hecha, subida, traída, descargada, enviada fuera o no, restaurada), lo más
    reciente primero, cada suceso con su icono (``icon``, :data:`EVENT_ICONS`) y su tono (``tone``)."""
    kinds = {"backup_created": "created", "backup_uploaded": "uploaded", "backup_fetched": "fetched",
             "backup_downloaded": "downloaded", "backup_offsite": "offsite", "backup_offsite_failed": "offsite_failed",
             "backup_restored": "restored"}
    out = []
    for row in audit.on_targets(conn, [name], HISTORY, limit=limit):
        detail = row["detail"] or ""
        out.append({"kind": kinds[row["action"]], "at": row["at"], "first_at": row["at"], "last_at": row["at"],
                    "username": row["username"] or "", "user_uid": row["user_uid"],
                    "origin": _origin(detail) if row["action"] == "backup_created" else "",
                    "where": _where(detail) if row["action"] in ("backup_offsite", "backup_fetched") else "",
                    "error": detail.split(": ", 1)[-1] if row["action"] == "backup_offsite_failed" else ""})
    for item in out:
        item["icon"], item["tone"] = EVENT_ICONS[item["kind"]], EVENT_TONES.get(item["kind"], "")
    return out


def history(conn: Connection, cfg: dict, name: str, limit: int = 30) -> list[dict]:
    """*Restaurar → Historial*: :func:`events` por días (:func:`periods.by_day`, la cronología de *Ahora*)."""
    return periods.by_day(events(conn, name, limit), zone_of(cfg))


def latest(conn: Connection, name: str, shown: int = INFO_EVENTS) -> tuple[list[dict], bool]:
    """La ventana ⓘ de una copia: sus últimos sucesos (:func:`events`) y si hay más (entonces, «todo en la
    auditoría»)."""
    found = events(conn, name, shown + 1)
    return found[:shown], len(found) > shown


def restorations(conn: Connection) -> list[dict]:
    """*Restaurar*: las últimas restauraciones desde la web (quién, cuándo, de qué copia, el esquema de antes y de
    después, la copia de lo anterior y cuántas sesiones se cerraron)."""
    out = []
    for row in audit.recent(conn, limit=RESTORATIONS, actions=("backup_restored",)):
        found = _RESTORED.search(row["detail"] or "")
        out.append({"at": row["at"], "username": row["username"] or "", "user_uid": row["user_uid"], "name": row["target"] or "",
                    "schema_from": found.group(1) if found else "", "schema_to": found.group(2) if found else "",
                    "safety": found.group(3) if found else "", "sessions": int(found.group(4)) if found else 0})
    return out
