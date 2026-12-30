"""Lo que enseña *Sistema → Copias de seguridad* además de sus campos, solo datos: *Ahora* (hasta dónde se puede volver
y lo que viene, :func:`outlook`; las copias hechas en el periodo por quién las hizo, las fallidas, lo enviado fuera, las restauraciones, lo que ocupa cada copia, lo que lleva
y la cronología), cada copia de la lista con su origen, su versión, si también está fuera y hasta cuándo se queda
(*Copias*), las últimas vueltas de la tarea (*Automáticas*), lo que se tendrá con el tiempo (*Retención*), los últimos envíos (*Fuera del servidor*) y las restauraciones (*Restaurar*).
Sale de la auditoría (``backup_*``), del manifiesto de cada copia (leído una vez por fichero: :func:`peek`) y del
historial de la tarea; nunca conecta con la ubicación externa (eso solo al pedir «Ver las copias de allí»)."""
from __future__ import annotations

import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from ...db.types import Connection
from ...clock import parse_iso, utcnow, zone_of
from ...i18n import _, _l, format_list, ngettext
from .. import audit, backends, maintenance, periods
from ..audit.details import detail_pairs, number_of, value_of
from . import archive, retention
from .archive import DB_FILE, FINDER_FILE

TASK = "backup"
STORY_SCAN = 20000            # lo que se lee de la auditoría como mucho para un periodo
STORY_SHOWN = 12
RUN_GAP_MINUTES = 15          # lo que una persona hace seguido con varias (STORY_JOINED), en una línea
STORY_JOINED = ("deleted", "protected", "unprotected")
RUNS = 5                      # *Automáticas*: las últimas vueltas de la tarea
SENDS = 10                    # *Fuera del servidor*: los últimos envíos
RESTORATIONS = 5
SIZES_SHOWN = 12                    # *Ahora*: lo que ocupa cada copia, las últimas
STRIP_SHOWN = 24              # *Ahora*: la tira de «Se pueden restaurar», si no hay más copias
MONTHS_SHOWN = 13             # *Retención*: el calendario de lo que se tendrá con el tiempo
STEP_LABELS = {"latest": _l("The latest ones"), "daily": _l("One a day"), "weekly": _l("One a week"),
               "monthly": _l("One a month"), "yearly": _l("One a year")}
STEP_SERIES = {step: f"series-{i}" for i, step in enumerate(retention.STEPS, 1)}      # el color de cada escalón
# El de cada motivo por el que se guarda una copia; los demás (hecha o subida a mano, de antes de restaurar), en gris
FATE_TONES = {**STEP_SERIES, "protected": "ok", "last_usable": "ok", "unusable": "warn"}
# *Ahora → Hasta dónde puedes volver*: los sitios de un escalón, uno a uno; con más, una barra
PLACES_SHOWN = 31
UPCOMING_RUNS = 48            # *Ahora → Lo que viene*: las próximas automáticas que se miran, como mucho
UPCOMING_SHOWN = 3            # y las veces que se irá alguna
APART = ("protected", "manual", "uploaded")      # las que se quedan sin contar en ningún escalón (retention.Fate.reason)
ACTIONS = ("backup_created", "backup_failed", "backup_downloaded", "backup_deleted", "backup_uploaded",
           "backup_restored", "backup_sent_offsite", "backup_offsite_failed", "backup_fetched", "backup_protected",
           "backup_unprotected")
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
CONTENTS = ((DB_FILE, _l("Database")), (FINDER_FILE, _l("Search index")), ("config.json", "config.json"),
            ("secret_key", "secret_key"), ("encryption.key", "encryption.key"))
# *Restaurar → Qué lleva*: qué es cada fichero, en una línea, y su icono (_icons.html)
FILE_HINTS = {DB_FILE: (_l("Users, groups, shared folders, settings saved from the web, tokens and the audit log"),
                        "server"),
              FINDER_FILE: (_l("What Search finds, and the fingerprints that Integrity compares"), "search"),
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
            found = archive.info(path)
        except (archive.BackupError, OSError) as exc:
            found = {"error": backends.error_text(exc)}
        _PEEKED[key] = {**found, "marks": archive.marks(path)}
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
    metadatos al lado (``info_missing``), si está protegida (``protected``; ``marks``: lo apuntado de ella) y si también está fuera del servidor (``offsite`` ``sent``/``failed``/vacío; ``offsite_at``:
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
                    "marks": info.get("marks") or {}, "protected": bool((info.get("marks") or {}).get(retention.PROTECTED)),
                    "offsite": offsite,
                    "offsite_at": sent["at"] if sent else "",
                    "resent": offsite == "sent" and failed is not None})
    return out


def _copies(items: list[dict]) -> dict[str, retention.Copy]:
    """Las copias de :func:`rows` que siguen ahí, por su nombre, para la cuenta de la retención."""
    return {b["name"]: retention.copy_of(b["name"], b["size"], b["created_at"], b["compatibility"], b["marks"])
            for b in items if not b["missing"]}


def with_fates(items: list[dict], rule: retention.Policy, when: datetime, zone) -> list[dict]:
    """Cada copia de :func:`rows` con lo que será de ella al hacer la próxima automática, en ``when`` (``fate``:
    :class:`retention.Fate`; ``None`` en las que ya no están), su color (``fate_tone``: :data:`FATE_TONES`, o ``bad`` si se va) y el día en que se hizo en la zona de StorageWeb (``day``) y el lunes de su
    semana (``week``)."""
    copies = _copies(items)
    fates = retention.after_next(copies.values(), rule, when, zone)
    days = {name: c.at.astimezone(zone).date() for name, c in copies.items()}
    tones = {name: FATE_TONES.get(fate.reason, "off") if fate.keep else "bad" for name, fate in fates.items()}
    return [{**b, "fate": fates.get(b["name"]), "fate_tone": tones.get(b["name"], "off"), "day": days.get(b["name"]),
             "week": days[b["name"]] - timedelta(days=days[b["name"]].weekday()) if b["name"] in days else None} for b in items]


def steps_text(rule: retention.Policy) -> str:
    """Los escalones de una política en una frase: «las 7 últimas, una al día durante 14 días y una al mes durante 12 meses»."""
    latest, daily, weekly, monthly, yearly = rule.steps
    return format_list([text for num, text in (
        (latest, ngettext("the latest one", "the %(num)s latest", latest)),
        (daily, ngettext("one a day for %(num)s day", "one a day for %(num)s days", daily)),
        (weekly, ngettext("one a week for %(num)s week", "one a week for %(num)s weeks", weekly)),
        (monthly, ngettext("one a month for %(num)s month", "one a month for %(num)s months", monthly)),
        (yearly, ngettext("one a year for %(num)s year", "one a year for %(num)s years", yearly))) if num])


def leaving(items: list[dict]) -> dict:
    """«Ver qué copias se irían»: las que se eliminan con la próxima y las que se quedan (``items``: :func:`with_fates`)."""
    gone = [b for b in items if b["fate"] and not b["fate"].keep]
    return {"gone": gone, "kept": [b for b in items if b["fate"] and b["fate"].keep], "size": sum(b["size"] for b in gone)}


def outlook(items: list[dict], rule: retention.Policy, runs: list[datetime], zone, scheduled: bool) -> dict:
    """*Ahora → Hasta dónde puedes volver* y *Lo que viene* (``items``: :func:`with_fates`, sin las que ya no están; ``runs``:
    las próximas automáticas, o ahora si no están programadas, ``scheduled``): la más antigua que se puede restaurar aquí (``oldest_usable``) y de cuántos días seguidos,
    hasta hoy o ayer, hay alguna (``days_count``; ``only_days``: ninguna más atrás); cada escalón que cuenta (``steps``:
    ``step``, ``done_count``, ``places_count`` y ``places``, uno por copia que puede guardar: :func:`retention.coverage`;
    vacío si son más de :data:`PLACES_SHOWN`), cuántas se quedan aparte (``apart_count``), si en
    los escalones no hay ninguna más que las hechas desde la web (``by_hand_only``: nadie las hace solas, tampoco un cron), la próxima automática
    (``next``, si la hay: ``at``, ``day``, ``in_days``) y las que se irán (``leaving``: ``day`` e ``in_days``, o ``None``: con la
    próxima que se haga; ``since``: desde ese día, con la primera; ``count``, ``reason`` si es la misma en todas y no es un
    escalón, ``days``, de cuándo son, y ``other_year``, si alguna no es de este año)."""
    now, copies = utcnow(), _copies(items)
    today = now.astimezone(zone).date()
    usable = [b for b in items if b["restorable"]]
    with_copy = {b["day"] for b in usable}
    last = today if today in with_copy else today - timedelta(days=1)
    days = 0
    while last - timedelta(days=days) in with_copy:
        days += 1
    coverage = retention.coverage(copies.values(), rule, now, zone)
    counted = {c.name for places in coverage.values() for c in places if c}
    steps = [{"step": step, "done_count": sum(1 for c in places if c), "places_count": len(places),
              "places": [c.at.isoformat() if c else "" for c in places] if len(places) <= PLACES_SHOWN else []}
             for step, places in coverage.items()]
    leaving, by_name = [], {b["name"]: b for b in items}

    def when(day: date | None, since: bool = False) -> dict:
        return {"day": day, "in_days": (day - today).days if day else None, "since": since}

    for at, fates in retention.upcoming(copies.values(), rule, runs, zone, UPCOMING_SHOWN):
        leaving.append({**when(at.astimezone(zone).date() if scheduled else None), **_leaving_of([by_name[n] for n in fates], {f.reason for f in fates.values()})})
        by_name = {n: b for n, b in by_name.items() if n not in fates}
    # Las que se quedan unos días (no sirven aquí, de antes de restaurar), más allá de las automáticas que se han mirado
    until: dict[tuple[date, str], list[dict]] = {}
    for b in by_name.values():
        if b["fate"].keep and b["fate"].until and b["fate"].reason in ("unusable", "safety"):
            until.setdefault((b["fate"].until, b["fate"].reason), []).append(b)
    leaving += [{**when(day + timedelta(days=1), since=True), **_leaving_of(mine, {reason})} for (day, reason), mine in sorted(until.items())]
    coming = {"at": runs[0].isoformat(), **when(runs[0].astimezone(zone).date())} if scheduled else None
    return {"next": coming, "rotate_manual": rule.rotate_manual, "oldest_usable": usable[-1] if usable else None, "days_count": days,
            "only_days": bool(usable) and usable[-1]["day"] == last - timedelta(days=days - 1), "steps": steps,
            "by_hand_only": all(b["kind"] == "web" for b in items if b["name"] in counted),
            "apart_count": sum(1 for b in usable if b["fate"].reason in APART), "leaving": leaving[:UPCOMING_SHOWN]}


def _leaving_of(mine: list[dict], reasons: set[str]) -> dict:
    """Las que se van a la vez, para :func:`outlook`."""
    reason = next(iter(reasons)) if len(reasons) == 1 else ""
    return {"count": len(mine), "reason": reason if reason in ("unusable", "safety", "space") else "",
            "days": sorted({b["day"] for b in mine}, reverse=True), "other_year": any(b["day"].year != utcnow().year for b in mine)}


def forecast(rule: retention.Policy, every_hours: float, size: int, zone) -> dict:
    """*Retención → Lo que tendrás con el tiempo*: haciendo una automática cada ``every_hours`` horas de ``size`` bytes,
    cuántas habrá (``count``; por escalón, ``steps``), lo que ocuparán, la más antigua y el calendario de los últimos
    :data:`MONTHS_SHOWN` meses: ``months``, cada día con el escalón que guarda su copia (vacío, ninguno; ``None``, el día no
    existe o no ha llegado). ``older_count``: las que quedan más atrás de lo que se ve."""
    now = utcnow()
    today, by_day = now.astimezone(zone).date(), {}
    kept = retention.forecast(rule, every_hours, size, now, zone)
    for at, step in kept:                                   # la más nueva primero: el escalón más alto de ese día
        by_day.setdefault(at.astimezone(zone).date(), step)
    months, first = [], today.replace(day=1)
    for _n in range(MONTHS_SHOWN):
        last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        days = [first + timedelta(days=i) for i in range(last.day)]
        months.append({"month": first, "days": [{"day": d, "step": by_day.get(d, "") if d <= today else None} for d in days]
                       + [{"day": None, "step": None}] * (31 - last.day)})
        first = (first - timedelta(days=1)).replace(day=1)
    shown_from: date = months[-1]["month"]
    return {"count": len(kept), "size": len(kept) * size, "each_size": size, "every_hours": every_hours,
            "oldest_at": kept[-1][0].isoformat() if kept else None,
            "steps": {step: sum(1 for _at, s in kept if s == step) for step in retention.STEPS},
            "months": months, "older_count": sum(1 for at, _s in kept if at.astimezone(zone).date() < shown_from)}


def listing(cfg: dict, items: list[dict], free: int | None, missing: list[dict] = ()) -> dict:
    """*Copias*: la lista por días (``groups``: :func:`periods.by_day`, cada copia con ``last`` = cuándo se hizo),
    cuántas hay de cada origen (``kinds``: ``kind``, ``label``, ``count``, ``size``; para los filtros) y lo que ocupan frente
    al disco (las de ``missing``, que ya no están, solo salen en su día) (``space``: un trozo por copia —``segments``: ``kind``, ``percent``, ``name``, ``size``—, ``size``, ``free``
    y las que se irán con la próxima: ``leaving_count``, ``leaving_size``). ``items``: con su :func:`with_fates`."""
    leaving = [b for b in items if not b["fate"].keep]
    used = sum(b["size"] for b in items)
    whole = used + (free or 0)
    kinds = []
    for kind in (*KIND_LABELS, ""):
        mine = [b for b in items if b["kind"] == kind]
        if mine:
            kinds.append({"kind": kind, "label": KIND_LABELS.get(kind, ""), "count": len(mine),
                          "size": sum(b["size"] for b in mine)})
    space = {"size": used, "free": free, "count": len(items), "leaving_count": len(leaving),
             "leaving_size": sum(b["size"] for b in leaving),
             "segments": [{"kind": b["kind"], "name": b["name"], "size": b["size"], "created_at": b["created_at"],
                           "percent": round(b["size"] * 100 / whole, 3) if whole else 0} for b in reversed(items)]}
    shown = sorted((*items, *missing), key=lambda b: b["created_at"], reverse=True)
    return {"groups": periods.by_day([{**b, "last_at": b["created_at"]} for b in shown], zone_of(cfg)), "kinds": kinds,
            "space": space}


def overview(conn: Connection, cfg: dict, period: str, items: list[dict], folder: Path) -> dict:
    """*Ahora*: el periodo (``period``, ``step``, ``columns`` por :data:`ORIGINS`), las copias hechas (``made``,
    ``total``), lo enviado fuera (``sent``, ``send_failed``), las restauraciones (``restored``, ``last_restore``),
    la más nueva (``newest``), la más antigua (``oldest``) y las que se irán con la próxima (``leaving``), cuántas no se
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
    sized = list(reversed(items))[-SIZES_SHOWN:]
    newest = items[0] if items else None
    try:
        free = shutil.disk_usage(folder).free if folder.is_dir() else None
    except OSError:
        free = None
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), "made": made,
            "total": sum(made[k] for k in ("auto", "web", "cli")), "sent_count": sent, "send_failed_count": send_failed,
            "restored_count": restored, "last_restored_at": last_restore["at"] if last_restore else None,
            "newest_backup": newest, "oldest_backup": items[-1] if items else None,
            "leaving_count": sum(1 for b in items if not b["fate"].keep),
            "protected_count": sum(1 for b in items if b["protected"]),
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
    con ``origin``, ``size`` y las que se eliminaron aquí, ``deleted_count``; con su envío fuera, si fue a la vez: ``sent``, ``removed``), las fallidas
    (``failed``), los envíos fuera aparte (``offsite``) y los fallidos (``offsite_failed``), lo descargado, subido,
    traído y restaurado, y lo que una persona hace seguido con varias (:data:`STORY_JOINED`: eliminarlas, protegerlas y dejar de
    protegerlas) en una línea (``count``)."""
    items: list[dict] = []
    kinds = {"backup_created": "created", "backup_failed": "failed", "backup_downloaded": "downloaded",
             "backup_deleted": "deleted", "backup_uploaded": "uploaded", "backup_restored": "restored",
             "backup_sent_offsite": "offsite", "backup_offsite_failed": "offsite_failed", "backup_fetched": "fetched",
             "backup_protected": "protected", "backup_unprotected": "unprotected"}
    for row in found:                                   # lo más reciente primero
        kind, name, detail = kinds[row["action"]], row["target"] or "", row["detail"] or ""
        last = items[-1] if items else None
        close = last and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60
        if kind == "created" and close and last["kind"] == "offsite" and last["name"] == name:
            # La copia y su envío fuera, a la vez (la automática, «Hacer una copia ahora»): en una línea
            last.update(kind="created", first_at=row["at"], sent_to=value_of(last["detail"], "to"),
                        removed_count=number_of(last["detail"], "removed_count"), created_via=_created_via(detail),
                        deleted_count=number_of(detail, "removed_count"),
                        username=row["username"] or "", user_uid=row["user_uid"])
            continue
        if kind in STORY_JOINED and close and last["kind"] == kind and last["username"] == (row["username"] or ""):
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
                      "deleted_count": number_of(detail, "removed_count") if kind == "created" else 0,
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
