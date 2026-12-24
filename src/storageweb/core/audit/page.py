"""*Seguridad → Auditoría*: lo que la página necesita además de las filas. Los temas del filtro «Qué» (cada uno, las
acciones que reúne), los periodos, el *Resumen* (cifras, entradas por tramo y nivel, lo importante, lo más
frecuente) y lo de la retención (cuántas hay, desde cuándo y cuántas borraría un valor antes de guardarlo).

Solo lee: la auditoría la escribe ``core/audit.log``."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from ...clock import iso, iso_ago, utcnow, zone_of
from ...i18n import _l
from .. import audit, blocking, maintenance, people
from .details import split_target

# Los temas del filtro «Qué»: un nombre y las acciones que reúne (``x_*`` = las que empiezan así). Una acción que no
# está en ninguno sale igual sin filtro (y con «Buscar en todo»)
TOPICS = {
    "login": (_l("Sign-in"), ("login", "logout", "login_*", "mfa_*", "passkey_*", "password_changed",
                               "password_change_failed", "password_reset_by_admin", "session_closed", "sessions_closed",
                               "profile_updated", "preference_changed", "telegram_*")),
    "files": (_l("Files"), ("upload", "upload_*", "download", "download_cut", "delete", "mkdir", "rename", "move",
                            "copy", "edit", "restore", "trash_*", "favorite_*", "favorites_*", "recent_*", "search",
                            "folder_listed", "duplicates_*", "quota_exceeded", "browse_layout_*")),
    "sharing": (_l("Sharing"), ("link_*", "links_purged", "share_*")),
    "security": (_l("Security"), ("ip_*", "integrity_*", "csrf_rejected", "access_denied", "api_token_*",
                                  "app_authorized", "webdav_checked", "quarantine", "secrets_key_rotated",
                                  "vulnerabilities_checked")),
    "admin": (_l("Administration"), ("user_*", "group_*", "role_*", "settings_*", "backup_*", "maintenance_*",
                                     "location_*", "audit_*", "notification_test", "entraid_*", "mail_*", "branding_*",
                                     "directory_synced", "db_vacuum", "system_report", "alert_*", "password_list_*",
                                     "search_index_cleared", "backups_exported", "uploads_exported", "accounts_exported",
                                     "vscode_*")),
}
# Lo que reúne cada tema, en pocas palabras (debajo de cada casilla del desplegable «Qué»)
TOPIC_HINTS = {
    "login": _l("signing in and out, two-step verification, passwords"),
    "files": _l("uploading, downloading, moving, deleting, editing"),
    "sharing": _l("share links and shared folders"),
    "security": _l("failed sign-ins, blocks, access denied, integrity"),
    "admin": _l("people, groups, roles, settings, backups"),
}
# Los periodos del registro y del resumen: cuánto atrás (``None`` = todo)
PERIODS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30), "all": None}
# Los nombres de lo que enseña la página Auditoría (periodos, niveles, tramos), para sus plantillas: aquí, junto a sus
# claves
PERIOD_LABELS = {"24h": _l("24 hours"), "7d": _l("7 days"), "30d": _l("30 days"), "all": _l("All")}
LEVEL_LABELS = {"": _l("All"), "info": _l("Information +"), "warning": _l("Warning +"), "error": _l("Error +"),
                "critical": _l("Critical")}
SUMMARY_PERIOD_LABELS = {"24h": _l("24 hours"), "7d": _l("7 days"), "30d": _l("30 days"), "6m": _l("6 months"),
                         "1y": _l("1 year"), "all": _l("The whole history")}
STEP_LABELS = {"hour": _l("Per hour"), "day": _l("Per day"), "week": _l("Per week"), "month": _l("Per month")}
KIND_LABELS = {"info": _l("Information"), "warning": _l("Warning"), "error": _l("Error or more")}
# Los del resumen: cuántos días (``None`` = desde la entrada más antigua) y de cuánto es cada columna
SUMMARY_SPANS = {"24h": (1, "hour"), "7d": (7, "day"), "30d": (30, "day"), "6m": (182, "week"), "1y": (365, "month"),
                 "all": (None, "month")}
SUMMARY_PERIODS = tuple(SUMMARY_SPANS)
IMPORTANT_ROWS = 6                   # «Lo importante»: los últimos de aviso o más
TOP_ROWS = 5                         # lo más frecuente


def topic_actions(keys) -> tuple[str, ...]:
    """Las acciones de los temas ``keys`` (los que no existen, fuera), para ``audit.recent(actions=…)``."""
    return tuple(a for key in keys if key in TOPICS for a in TOPICS[key][1])


def since_of(period: str) -> str | None:
    """Desde cuándo cuenta ``period`` (una de :data:`PERIODS`), en ISO; ``None`` = todo."""
    span = PERIODS.get(period)
    return iso(utcnow() - span) if span else None


def summary(conn: Connection, cfg: dict, period: str) -> dict:
    """El *Resumen* de ``period`` (una de :data:`SUMMARY_PERIODS`): las cifras, las columnas del gráfico (por hora en
    24 h, por día si no) con lo de cada nivel, lo importante (aviso o más, en frases) y lo más frecuente."""
    days, step = SUMMARY_SPANS.get(period, SUMMARY_SPANS["24h"])
    zone = zone_of(cfg)
    now = utcnow().astimezone(zone)
    if days is None:                                     # todo: desde el día de la entrada más antigua
        first = audit.oldest(conn)
        start_day = (datetime.fromisoformat(first).astimezone(zone).date() if first else now.date())
        days = (now.date() - start_day).days + 1
    since = iso(utcnow() - timedelta(days=days)) if step != "hour" else iso(utcnow() - timedelta(hours=24))
    # Cada columna, un tramo desde su principio (en la zona horaria de StorageWeb: horas, o días, lunes o día 1 a las
    # 00:00) hasta el de la siguiente; la última, hasta ahora. La primera no empieza antes del periodo
    if step == "hour":
        starts = [(now - timedelta(hours=n)).replace(minute=0, second=0, microsecond=0) for n in range(23, -1, -1)]
        labels = [s.strftime("%Y-%m-%dT%H") for s in starts]
        first_edge = starts[0]
    else:
        first_day = now.date() - timedelta(days=days - 1)
        if step == "day":
            key_of = lambda d: d                         # noqa: E731
        elif step == "week":
            key_of = lambda d: d - timedelta(days=d.weekday())   # noqa: E731
        else:
            key_of = lambda d: d.replace(day=1)          # noqa: E731
        days_of = list(dict.fromkeys(key_of(first_day + timedelta(days=n)) for n in range(days)))
        labels = [d.isoformat() for d in days_of]
        starts = [datetime.combine(d, datetime.min.time(), zone) for d in days_of]
        first_edge = max(starts[0], datetime.combine(first_day, datetime.min.time(), zone))
    # En UTC, como se guardan (se comparan como texto)
    edges = [iso(e.astimezone(timezone.utc)) for e in (first_edge, *starts[1:], utcnow() + timedelta(seconds=1))]
    per = {}
    for label, counted in zip(labels, audit.levels_between(conn, edges)):
        per[label] = {"info": sum(n for lv, n in counted.items() if lv not in ("warning", "error", "critical")),
                      "warning": counted.get("warning", 0),
                      "error": counted.get("error", 0) + counted.get("critical", 0)}
    top = max((sum(v.values()) for v in per.values()), default=0) or 1
    columns = [{"bucket": b, "parts": per[b], "total": sum(per[b].values()),
                "percent": round(sum(per[b].values()) * 100 / top), "start": s}
               for b, s in zip(labels, starts)]
    totals = {k: sum(c["parts"][k] for c in columns) for k in ("info", "warning", "error")}
    rows = audit.recent(conn, IMPORTANT_ROWS, min_level="warning", since=since)
    found = people.of_rows(conn, rows, uid_column="user_uid")
    important = [{**sentence(r, found.get(r["username"], uid=r["user_uid"])), "ip": r["ip"] or "",
                  "at_text": _short_text(r["at"], zone, now)} for r in rows]
    # Quién hace más, con el nombre con el que se enseña cada cuenta (las que ya no existen, con el guardado)
    tops = audit.top_of(conn, "username", since, TOP_ROWS)
    found_people = people.by_usernames(conn, [r["value"] for r in tops])
    people_top = [{"value": r["value"], "count": r["count"],
                   "label": (people.shown_name(found_people[r["value"]]) if r["value"] in found_people
                             else ("StorageWeb" if r["value"] == "system" else r["value"]))}
                  for r in tops]
    return {"period": period, "step": step, "columns": columns, "totals": totals, "total": sum(totals.values()),
            "user_count": audit.distinct_since(conn, "username", since), "ip_count": audit.distinct_since(conn, "ip", since),
            "banned_count": len(blocking.list_rules(conn, "ban")), "important": important,
            "top_actions": audit.top_of(conn, "action", since, TOP_ROWS), "top_people": people_top,
            "top_ips": audit.top_of(conn, "ip", since, TOP_ROWS)}


def _short_text(at: str, zone, now) -> str:
    """Cuándo, corto: la hora si es de hoy («22:39»), si no el día («6 dic»)."""
    from ...i18n import format_date, format_time  # noqa: PLC0415
    when = datetime.fromisoformat(at).astimezone(zone)
    return format_time(when) if when.date() == now.date() else format_date(when.date(), "d MMM")


def retention(conn: Connection, cfg: dict, total: int | None = None) -> dict:
    """Lo de la retención: cuántas entradas hay (``total``, si quien llama ya las contó), la más antigua, los días que
    se guardan (0 = siempre) y cuántas borraría la próxima limpieza con ese valor."""
    days = cfg["maintenance"]["audit_keep_days"]
    return {"total": audit.count(conn) if total is None else total, "oldest": audit.oldest(conn), "days": days,
            "to_remove": would_remove(conn, days)}


def would_remove(conn: Connection, days: int) -> int:
    """Cuántas entradas borraría una retención de ``days`` días (0 = ninguna: se guarda todo)."""
    return audit.count_before(conn, iso_ago(days=days)) if days else 0


# --------------------------------------------------------------------------- lo último, en frases

SENTENCES = {
    "login": _l("signed in"),
    "logout": _l("signed out"),
    "upload": _l("uploaded %(target)s"),
    "download": _l("downloaded %(target)s"),
    "delete": _l("deleted %(target)s"),
    "rename": _l("renamed %(target)s"),
    "move": _l("moved %(target)s"),
    "copy": _l("copied into %(target)s"),
    "mkdir": _l("created the folder %(target)s"),
    "edit": _l("edited %(target)s"),
    "link_created": _l("shared %(target)s with a link"),
    "link_revoked": _l("revoked the link to %(target)s"),
    "login_failed": _l("failed sign-in as %(target)s"),
    "entraid_tested": _l("tested the connection with Entra ID"),
    "login_blocked": _l("sign-in blocked for %(target)s"),
    "login_wait": _l("sign-in slowed down for %(target)s"),
    "integrity_changed": _l("%(target)s changed outside StorageWeb"),
    "integrity_blocked": _l("%(target)s was put in quarantine"),
    "integrity_mismatch": _l("%(target)s no longer matches its fingerprint"),
    "integrity_mass_change": _l("possible mass change in %(target)s"),
    "integrity_refused": _l("an attempt on %(target)s was refused (in quarantine)"),
    "ip_banned": _l("blocked the IP %(target)s"),
    "ip_ban_reviewed": _l("reviewed the block of %(target)s (it stays blocked)"),
    "ip_unbanned": _l("unblocked the IP %(target)s"),
    "ip_ban_changed": _l("changed how long %(target)s is blocked"),
    "ip_allowed": _l("added %(target)s to the allow list"),
    "ip_allow_removed": _l("removed %(target)s from the allow list"),
    "account_blocked": _l("blocked the account %(target)s"),
    "account_unblocked": _l("unblocked the account %(target)s"),
    "service_closed": _l("closed %(target)s for everyone"),
    "service_opened": _l("opened %(target)s again"),
    "login_throttle_removed": _l("removed the slowdown of %(target)s"),
    "backup_created": _l("made a backup"),
    "backup_restored": _l("restored a backup"),
    "user_created": _l("created the user %(target)s"),
    "user_updated": _l("changed the user %(target)s"),
    "user_deleted": _l("deleted the user %(target)s"),
    "user_disabled": _l("disabled the user %(target)s"),
    "group_member_added": _l("added someone to the group %(target)s"),
    "group_access_updated": _l("changed which groups enter shared folders"),
    "share_created": _l("created the shared folder %(target)s"),
    "share_updated": _l("changed the shared folder %(target)s"),
    "share_deleted": _l("removed the shared folder %(target)s"),
    "settings_updated": _l("changed the settings"),
    "api_token_created": _l("created an API token"),
    "api_token_revoked": _l("revoked the API token of %(target)s"),
    "maintenance_run": _l("ran the maintenance task %(target)s"),
    "maintenance_scheduled": _l("scheduled task %(target)s done"),
    "vulnerabilities_checked": _l("checked the installed libraries for vulnerabilities"),
    "maintenance_failed": _l("the maintenance task %(target)s failed"),
    "trash_emptied": _l("emptied the trash"),
    "password_list_updated": _l("updated the list of common passwords"),
    "password_list_reset": _l("went back to the default list of common passwords"),
}


def _target_text(target: str | None) -> str:
    """``home:/Proyectos/a.pdf`` → ``Proyectos/a.pdf``; ``contabilidad:/2027`` → ``contabilidad/2027``."""
    if not target:
        return ""
    address, rel = split_target(target)
    if not address:
        return target
    return rel if address == "home" else f"{address}/{rel}".rstrip("/")


# Lo que se guarda con el nombre que se probó al entrar (no con quien lo hizo): ese nombre es su objeto
WITH_TRIED_NAME = ("login_failed", "login_blocked")


def sentence(row, who=None) -> dict:
    """Un suceso de la auditoría para el Resumen: quién (``who``: su ``people.Person``, con su nombre de ahora; si no
    se da, el nombre guardado), qué (en una frase si la acción es de las conocidas; si no, su nombre) y lo grave que
    es."""
    template = SENTENCES.get(row["action"])
    target = _target_text(row["target"])
    detail = row["detail"] or ""
    if not target and detail.startswith("task="):        # las tareas de mantenimiento: su nombre va en el detalle
        name = detail.split()[0][len("task="):]
        found = maintenance.find_task(name)
        target = f"«{found.label}»" if found is not None and found.label else name
    if not target and row["action"] in WITH_TRIED_NAME and row["username"]:
        # El nombre que se probó no es de nadie que lo hiciera: va en la frase, sin quién
        target, who = row["username"], None
    elif row["username"] in (None, "system"):              # lo del propio servicio: sin quién
        who = None
    elif who is None:
        who = row["username"]
    text = str(template) % {"target": target} if template else ""
    if text and not who:
        text = text[:1].upper() + text[1:]
    return {"who": who, "text": text, "action": row["action"], "target": target, "at": row["at"],
            "level": row["level"] or "info"}
