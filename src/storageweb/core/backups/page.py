"""Lo que enseña *Sistema → Copias de seguridad* además de sus campos, solo datos: *Ahora* (las copias hechas en el
periodo por quién las hizo, las fallidas, lo enviado fuera, las restauraciones, lo que ocupa cada copia, lo que lleva
y la cronología), cada copia de la lista con su origen, su versión y si también está fuera (*Copias*), las últimas
vueltas de la tarea (*Automáticas*), los últimos envíos (*Fuera del servidor*) y las restauraciones (*Restaurar*).
Sale de la auditoría (``backup_*``), del manifiesto de cada copia (leído una vez por fichero: :func:`peek`) y del
historial de la tarea; nunca conecta con la ubicación externa (eso solo al pedir «Ver las copias de allí»)."""
from __future__ import annotations

import shutil
from pathlib import Path
from sqlite3 import Connection

from ...clock import parse_iso, zone_of
from ...i18n import _, _l
from .. import audit, maintenance, periods
from ..audit.details import detail_pairs, number_of, value_of
from . import archive

TASK = "backup"
STORY_SCAN = 20000            # lo que se lee de la auditoría como mucho para un periodo
STORY_SHOWN = 12
RUN_GAP_MINUTES = 15          # los borrados seguidos de una persona, en una línea
RUNS = 5                      # *Automáticas*: las últimas vueltas de la tarea
SENDS = 10                    # *Fuera del servidor*: los últimos envíos
RESTORATIONS = 5
SIZES_SHOWN = 12                    # *Ahora*: lo que ocupa cada copia, las últimas
STRIP_SHOWN = 24              # *Ahora*: la tira de «Se pueden restaurar», si no hay más copias
SLOTS = 14                    # *Automáticas*: una casilla por copia de la rotación, si se guardan como mucho tantas
ACTIONS = ("backup_created", "backup_failed", "backup_downloaded", "backup_deleted", "backup_uploaded",
           "backup_restored", "backup_sent_offsite", "backup_offsite_failed", "backup_fetched")
# Las copias hechas, por quién las hizo (el gráfico), en este orden y con el color de su serie
ORIGINS = ("auto", "web", "cli", "failed")
ORIGIN_LABELS = {"auto": _l("Automatic copy"), "web": _l("From the web"), "cli": _l("Command line copy"),
                 "failed": _l("Failed")}
ORIGIN_SERIES = {"auto": "series-1", "web": "series-2", "cli": "series-3", "failed": "failed"}
# De dónde salió cada copia de la lista (también las que no se hacen: subidas, traídas, las de antes de restaurar)
KIND_LABELS = {**{k: ORIGIN_LABELS[k] for k in ("auto", "web", "cli")}, "upload": _l("Uploaded copy"),
               "fetched": _l("Brought back"), "pre": _l("Before restoring")}
# El icono de cada origen (_icons.html): el círculo de cada copia en la lista de *Restaurar* y en su ficha
KIND_ICONS = {"auto": "clock", "web": "globe", "cli": "code", "upload": "upload", "fetched": "download", "pre": "restore",
              "": "file"}
# Si cada copia se puede restaurar aquí (:func:`archive.compatibility`, o ``damaged``: no se lee), en este orden. Aparte,
# ``missing``: ya no está su fichero (:func:`archive.list_missing`)
COMPATIBILITIES = ("ok", "older", "newer", "damaged")
REMOVABLE = ("older", "damaged")      # no servirán nunca aquí; las de una versión más nueva, sí, al actualizar
HISTORY_ACTIONS = ("backup_created", "backup_uploaded", "backup_fetched", "backup_downloaded", "backup_sent_offsite",
                   "backup_offsite_failed", "backup_restored")
# Lo que lleva cada copia (los ficheros de dentro), en este orden
CONTENTS = (("storageweb.db", _l("Database")), ("config.json", "config.json"), ("secret_key", "secret_key"),
            ("encryption.key", "encryption.key"))
# *Restaurar → Qué lleva*: qué es cada fichero, en una línea, y su icono (_icons.html)
FILE_HINTS = {"storageweb.db": (_l("Users, groups, shared folders, settings saved from the web, tokens and the audit log"),
                                "server"),
              "config.json": (_l("The configuration file of the server"), "settings"),
              "secret_key": (_l("The key that signs the sessions"), "key"),
              "encryption.key": (_l("The key of the encrypted secrets of the settings"), "lock"),
              "manifest.json": (_l("Which backup it is: StorageWeb version, schema and date"), "info")}
# Cada suceso de una copia (:func:`events`): su icono (_icons.html) y su tono, si no es el normal
EVENT_ICONS = {"created": "save", "uploaded": "upload", "fetched": "download", "downloaded": "download",
               "offsite": "cloud", "offsite_failed": "alert", "restored": "restore"}
EVENT_TONES = {"offsite_failed": "bad", "restored": "warn"}
INFO_EVENTS_SHOWN = 4               # la ventana ⓘ: los últimos sucesos (sin scroll; el resto, en la auditoría)

_PEEKED: dict[tuple, dict] = {}



def _key(path: Path) -> tuple | None:
    """Con qué se recuerda lo de una copia: ella y su fichero de al lado (``None``: ya no está)."""
    try:
        stat = path.stat()
    except OSError:
        return None
    try:
        beside = archive.info_path(path).stat().st_mtime_ns
    except OSError:
        beside = 0
    return (str(path), stat.st_mtime_ns, stat.st_size, beside)


def _info(path: Path) -> dict:
    """Lo que se sabe de una copia sin abrirla (:func:`archive.info`: su fichero de al lado), recordado mientras no
    cambie; ``{"error": …}`` si no se puede leer. De una que ya no está, lo que queda (:func:`archive.saved_info`)."""
    key = _key(path)
    if key is None:
        return archive.saved_info(path)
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


def problem_of(path: Path) -> str:
    """Por qué una copia no se puede restaurar aquí (no se lee, o esta versión no conoce su base de datos); vacío si se
    puede. Con su manifiesto: lo demás que lleva se comprueba al restaurarla (:func:`archive.check_restorable`)."""
    if _key(path) is None:
        return _("The file of this backup is missing")
    found = _info(path)
    if "error" in found:
        return found["error"]
    try:
        archive.check_version(found["manifest"])
    except archive.BackupError as exc:
        return exc.message
    return ""


def sizes(path: Path) -> dict:
    """Lo que ocupa cada fichero de una copia (:func:`_info`); ``{}`` si no se puede leer."""
    return _info(path).get("sizes") or {}


def rows(conn: Connection, items: list[dict], folder: Path) -> list[dict]:
    """*Copias*: cada copia de la lista (``items``, la más nueva primero: ``name``, ``size``, ``created``) con su origen
    (``kind``: :data:`KIND_LABELS`, y quién: ``user``/``uid``), su versión (``version``, ``schema``), si se puede
    restaurar aquí (``restorable``; si no, por qué: ``problem``, :func:`problem_of`, y ``compatibility``:
    :data:`COMPATIBILITIES`, o ``missing``, que también llega en las que ya no están: ``backups.list_missing``), si no tiene sus
    metadatos al lado (``info_missing``), si entra en la
    rotación (``rotates``) y si también está fuera del servidor (``offsite`` ``sent``/``failed``/vacío; ``offsite_at``:
    cuándo se envió; ``resent``: enviada después de un fallo). Una consulta a la auditoría para toda la lista."""
    names = [b["name"] for b in items]
    last: dict[str, dict] = {}
    for row in audit.last_on_targets(conn, names, ("backup_created", "backup_uploaded", "backup_fetched",
                                                   "backup_sent_offsite", "backup_offsite_failed")):
        last.setdefault(row["target"], {})[row["action"]] = row
    out = []
    for b in items:
        acts = last.get(b["name"], {})
        made, who = acts.get("backup_created"), None
        if archive.SAFETY_LABEL in b["name"]:
            kind = "pre"
        elif acts.get("backup_uploaded"):
            kind, who = "upload", acts["backup_uploaded"]
        elif acts.get("backup_fetched"):
            kind, who = "fetched", acts["backup_fetched"]
        elif made:
            kind = _created_via(made["detail"])
            who = made if kind == "web" else None
        else:
            kind = ""
        sent, failed = acts.get("backup_sent_offsite"), acts.get("backup_offsite_failed")
        offsite = "sent" if sent and (not failed or sent["at"] >= failed["at"]) else ("failed" if failed else "")
        info = _info(folder / b["name"])
        manifest = info.get("manifest") or {}
        problem, missing = problem_of(folder / b["name"]), b.get("missing", False)
        out.append({**b, "kind": kind, "username": (who["username"] or "") if who else "",
                    "user_uid": who["user_uid"] if who else None, "storageweb_version": manifest.get("storageweb_version") or "",
                    "schema_version": manifest.get("schema_version"), "readable": bool(manifest),
                    "restorable": not problem, "problem": problem,
                    "missing": missing, "info_missing": bool(manifest) and not missing and not info["saved"],
                    "compatibility": "missing" if missing else archive.compatibility(manifest) if manifest else "damaged",
                    "rotates": archive.in_rotation(b["name"]) and not missing, "offsite": offsite,
                    "offsite_at": sent["at"] if sent else "",
                    "resent": offsite == "sent" and failed is not None})
    return out


def listing(cfg: dict, items: list[dict], free: int | None, missing: list[dict] = ()) -> dict:
    """*Copias*: la lista por días (``groups``: :func:`periods.by_day`, cada copia con ``last`` = cuándo se hizo),
    cuántas hay de cada origen (``kinds``: ``kind``, ``label``, ``count``, ``size``; para los filtros) y lo que ocupan frente
    al disco (las de ``missing``, que ya no están, solo salen en su día) (``space``: un trozo por copia —``segments``: ``kind``, ``percent``, ``name``, ``size``—, ``size``, ``free``,
    las de la rotación frente a cuántas se guardan y cuánto ocuparían las que aún caben: ``left``, ``left_bytes``)."""
    rotating = [b for b in items if b["rotates"]]
    keep = int(cfg["maintenance"].get("backup_keep_count") or 0)
    used = sum(b["size"] for b in items)
    whole = used + (free or 0)
    kinds = []
    for kind in (*KIND_LABELS, ""):
        mine = [b for b in items if b["kind"] == kind]
        if mine:
            kinds.append({"kind": kind, "label": KIND_LABELS.get(kind, ""), "count": len(mine),
                          "size": sum(b["size"] for b in mine)})
    left = max(keep - len(rotating), 0) if keep else 0
    average = (sum(b["size"] for b in rotating) / len(rotating)) if rotating else 0
    space = {"size": used, "free": free, "count": len(items), "rotating_count": len(rotating), "keep": keep, "fit_count": left,
             "fit_size": int(left * average),
             "segments": [{"kind": b["kind"], "name": b["name"], "size": b["size"], "created_at": b["created_at"],
                           "percent": round(b["size"] * 100 / whole, 3) if whole else 0} for b in reversed(items)]}
    shown = sorted((*items, *missing), key=lambda b: b["created_at"], reverse=True)
    return {"groups": periods.by_day([{**b, "last_at": b["created_at"]} for b in shown], zone_of(cfg)), "kinds": kinds,
            "space": space}


def overview(conn: Connection, cfg: dict, period: str, items: list[dict], folder: Path) -> dict:
    """*Ahora*: el periodo (``period``, ``step``, ``columns`` por :data:`ORIGINS`), las copias hechas (``made``,
    ``total``), lo enviado fuera (``sent``, ``send_failed``), las restauraciones (``restored``, ``last_restore``),
    la más nueva (``newest``), las de la rotación frente a cuántas se guardan (``rotating``, ``keep``, ``oldest``,
    ``goes_next``: la más antigua se irá con la próxima; ``others``: las que no rotan), cuántas no se
    pueden restaurar aquí (``unusable_count``) y si no se puede ninguna (``none_usable``), lo que ocupan (``size``,
    ``sizes`` de la más antigua a la más nueva, ``free`` en el disco), si sirven (``compatibility`` por grupos y ``strip``,
    una a una: :func:`compatibility_groups`), las que se pueden eliminar porque no servirán nunca aquí (``removable``) y la
    cronología (``story``). ``items``: :func:`rows`."""
    zone = zone_of(cfg)
    frame = periods.frame(period, zone)
    found = audit.recent(conn, limit=STORY_SCAN, actions=ACTIONS, since=frame.since)
    if frame.period == "all" and found:
        frame = periods.frame(period, zone, oldest=found[-1]["at"])
    counts = [dict.fromkeys(ORIGINS, 0) for _s in frame.starts]
    made = dict.fromkeys(ORIGINS, 0)
    sent = send_failed = restored = 0
    for row in found:
        action, origin = row["action"], None
        if action == "backup_created":
            origin = _created_via(row["detail"])
        elif action == "backup_failed":
            origin = "failed"
        elif action == "backup_sent_offsite":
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
    sized = list(reversed(rotating or items))[-SIZES_SHOWN:]
    # Automáticas: una casilla por copia que se guarda (de la más antigua a la más nueva), las libres y la que se irá
    kept = list(reversed(rotating))[-keep:] if keep else []
    goes_next = bool(keep) and len(rotating) >= keep
    slots = [{"created_at": b["created_at"], "next": goes_next and i == 0} for i, b in enumerate(kept)] if keep <= SLOTS else []
    newest = items[0] if items else None
    try:
        free = shutil.disk_usage(folder).free if folder.is_dir() else None
    except OSError:
        free = None
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), "made": made,
            "total": sum(made[k] for k in ("auto", "web", "cli")), "sent_count": sent, "send_failed_count": send_failed,
            "restored_count": restored, "last_restored_at": last_restore["at"] if last_restore else None,
            "newest_backup": newest, "rotating_count": len(rotating), "keep": keep,
            "oldest_backup": rotating[-1] if rotating else None, "goes_next": goes_next, "slots": slots,
            "free_slots": max(keep - len(kept), 0) if slots or (keep and keep <= SLOTS) else 0,
            "other_count": len(items) - len(rotating),
            "unusable_count": sum(1 for b in items if not b["restorable"]),
            "none_usable": bool(items) and not any(b["restorable"] for b in items), "size": sum(b["size"] for b in items),
            "sizes": [{"created_at": b["created_at"], "size": b["size"], "compatibility": b["compatibility"]} for b in sized],
            "most_size": max((b["size"] for b in sized), default=0) or 1, "free": free,
            "usable_count": sum(1 for b in items if b["restorable"]), "compatibility": compatibility_groups(items),
            "strip": [b["compatibility"] for b in reversed(items)] if len(items) <= STRIP_SHOWN else [],
            "removable": [b["name"] for b in items if b["compatibility"] in REMOVABLE],
            "story": periods.by_day(story(found, {b["name"]: b for b in items}), zone)}


def by_compatibility(items: list[dict]) -> list[dict]:
    """*Restaurar*: las copias en grupos por si sirven aquí (``key`` y ``backups``), primero las que sí y al final las que no
    servirán nunca; un grupo sin ninguna no sale."""
    groups = [{"key": key, "backups": [b for b in items if b["compatibility"] == key]} for key in ("ok", "newer", "damaged", "older")]
    return [g for g in groups if g["backups"]]


def compatibility_groups(items: list[dict]) -> list[dict]:
    """*Ahora → Compatibilidad*: por cada :data:`COMPATIBILITIES` (y ``missing``) que haya, cuántas copias (``count``), lo que ocupan
    (``size``) y con qué versiones se hicieron (``versions``: ``storageweb_version`` y ``schema_version``)."""
    out = []
    for key in (*COMPATIBILITIES, "missing"):
        mine = [b for b in items if b["compatibility"] == key]
        if mine:
            made_with = dict.fromkeys((b["storageweb_version"], b["schema_version"]) for b in mine if b["readable"])
            out.append({"key": key, "count": len(mine), "size": sum(b["size"] for b in mine),
                        "versions": [{"storageweb_version": v, "schema_version": s} for v, s in made_with]})
    return out


def story(found, by_name: dict) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_SHOWN`): las copias hechas (``created``,
    con ``origin`` y ``size``; con su envío fuera, si fue a la vez: ``sent``, ``removed``), las fallidas
    (``failed``), los envíos fuera aparte (``offsite``) y los fallidos (``offsite_failed``), lo descargado, subido,
    traído y restaurado, y los borrados seguidos de una persona en una línea (``deleted``: ``count``)."""
    items: list[dict] = []
    kinds = {"backup_created": "created", "backup_failed": "failed", "backup_downloaded": "downloaded",
             "backup_deleted": "deleted", "backup_uploaded": "uploaded", "backup_restored": "restored",
             "backup_sent_offsite": "offsite", "backup_offsite_failed": "offsite_failed", "backup_fetched": "fetched"}
    for row in found:                                   # lo más reciente primero
        kind, name, detail = kinds[row["action"]], row["target"] or "", row["detail"] or ""
        last = items[-1] if items else None
        close = last and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60
        if kind == "created" and close and last["kind"] == "offsite" and last["name"] == name:
            # La copia y su envío fuera, a la vez (la automática, «Hacer una copia ahora»): en una línea
            last.update(kind="created", first_at=row["at"], sent_to=value_of(last["detail"], "to"),
                        removed_count=number_of(last["detail"], "removed_count"), created_via=_created_via(detail),
                        username=row["username"] or "", user_uid=row["user_uid"])
            continue
        if kind == "deleted" and close and last["kind"] == "deleted" and last["username"] == (row["username"] or ""):
            last["first_at"] = row["at"]
            last["count"] += 1
            continue
        if len(items) >= STORY_SHOWN:
            break
        told = detail_pairs(detail)
        items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                      "user_uid": row["user_uid"], "name": name, "detail": detail, "count": 1,
                      "created_via": _created_via(detail) if kind == "created" else "",
                      "size": (by_name.get(name) or {}).get("size"), "sent_to": "", "removed_count": 0,
                      "where": _where(kind, told), "error": told.get("error", ""), **_restored(detail)})
    return items


def _created_via(detail: str | None) -> str:
    """Cómo se hizo una copia (``trigger=``): sola, con la CLI o a mano (la web y la API)."""
    trigger = value_of(detail, "trigger")
    return trigger if trigger in ("auto", "cli") else "web"


def _where(kind: str, found: dict[str, str]) -> str:
    """La carpeta de fuera de un envío (``to=``) o de una copia traída (``from=``)."""
    return found.get({"offsite": "to", "fetched": "from"}.get(kind, ""), "")


def _restored(detail: str | None) -> dict:
    """Lo que dice una restauración: del esquema al que quedó, la copia previa y las sesiones cerradas."""
    found = detail_pairs(detail)
    return {"schema_from": found.get("schema_from", ""), "schema_to": found.get("schema_to", ""),
            "safety": found.get("safety", ""), "sessions": number_of(detail, "sessions_closed")}


def runs(conn: Connection) -> list[dict]:
    """*Automáticas*: las últimas vueltas de la tarea (:func:`maintenance.history`)."""
    return maintenance.history(conn, TASK, RUNS)


def sends(conn: Connection) -> list[dict]:
    """*Fuera del servidor*: los últimos envíos, del más antiguo al más nuevo (``ok``, ``at``, ``name``)."""
    found = audit.recent(conn, limit=SENDS, actions=("backup_sent_offsite", "backup_offsite_failed"))
    return [{"ok": r["action"] == "backup_sent_offsite", "at": r["at"], "name": r["target"] or ""} for r in reversed(found)]


def contents(path: Path) -> dict:
    """*Restaurar → Qué lleva*: los ficheros de una copia (``files``, :data:`CONTENTS` primero) con qué es cada uno
    (``hint``, ``icon``: :data:`FILE_HINTS`), lo que ocupa y su parte del total (``percent``), el total sin comprimir
    (``total``) y lo que ocupa la copia (``packed``). De una copia que no dice lo que ocupa cada uno, solo cuáles son
    (los de su manifiesto), con ``total`` 0."""
    listed = (peek(path).get("manifest") or {}).get("files")
    found = sizes(path) or {n: 0 for n in (listed if isinstance(listed, list) else ()) if isinstance(n, str)}
    known = [n for n, _label in CONTENTS]
    labels = dict(CONTENTS)
    total = sum(found.values())
    files = []
    for n in [*[k for k in known if k in found], *sorted(k for k in found if k not in known)]:
        hint, icon = FILE_HINTS.get(n, ("", "file"))
        files.append({"name": n, "label": labels.get(n, n), "size": found[n], "hint": hint, "icon": icon,
                      "percent": round(found[n] * 100 / total, 1) if total else 0})
    return {"files": files, "total": total, "packed": _info(path).get("size") or 0}


def events(conn: Connection, name: str, limit: int = 30) -> list[dict]:
    """Lo que se ha hecho con una copia (hecha, subida, traída, descargada, enviada fuera o no, restaurada), lo más
    reciente primero, cada suceso con su icono (``icon``, :data:`EVENT_ICONS`) y su tono (``tone``)."""
    kinds = {"backup_created": "created", "backup_uploaded": "uploaded", "backup_fetched": "fetched",
             "backup_downloaded": "downloaded", "backup_sent_offsite": "offsite", "backup_offsite_failed": "offsite_failed",
             "backup_restored": "restored"}
    out = []
    for row in audit.on_targets(conn, [name], HISTORY_ACTIONS, limit=limit):
        kind, found = kinds[row["action"]], detail_pairs(row["detail"])
        out.append({"kind": kind, "at": row["at"], "first_at": row["at"], "last_at": row["at"],
                    "username": row["username"] or "", "user_uid": row["user_uid"],
                    "created_via": _created_via(row["detail"]) if kind == "created" else "",
                    "where": _where(kind, found), "error": found.get("error", "")})
    for item in out:
        item["icon"], item["tone"] = EVENT_ICONS[item["kind"]], EVENT_TONES.get(item["kind"], "")
    return out


def history(conn: Connection, cfg: dict, name: str, limit: int = 30) -> list[dict]:
    """*Restaurar → Historial*: :func:`events` por días (:func:`periods.by_day`, la cronología de *Ahora*)."""
    return periods.by_day(events(conn, name, limit), zone_of(cfg))


def latest(conn: Connection, name: str, shown: int = INFO_EVENTS_SHOWN) -> tuple[list[dict], bool]:
    """La ventana ⓘ de una copia: sus últimos sucesos (:func:`events`) y si hay más (entonces, «todo en la
    auditoría»)."""
    found = events(conn, name, shown + 1)
    return found[:shown], len(found) > shown


def restorations(conn: Connection) -> list[dict]:
    """*Restaurar*: las últimas restauraciones desde la web (quién, cuándo, de qué copia, el esquema de antes y de
    después, la copia de lo anterior y cuántas sesiones se cerraron)."""
    out = []
    for row in audit.recent(conn, limit=RESTORATIONS, actions=("backup_restored",)):

        out.append({"at": row["at"], "username": row["username"] or "", "user_uid": row["user_uid"], "name": row["target"] or "",
                    **_restored(row["detail"])})
    return out
