"""*Personas → Sesiones y tokens*: lo que enseña la página. De cada sesión abierta, su estado, cuándo terminará y cómo entró
esa persona (de la auditoría); las cifras de las sesiones y, en *Ahora*, quién está conectado, las sesiones iniciadas y los
tokens creados en el periodo, con qué navegador y la última actividad. Lo de los tokens sale de :mod:`core.apps`
(``token_rows``, ``token_figures``, ``token_detail``), que es también lo que enseñan *API y WebDAV* y *VS Code*.

Solo lee: cerrar una sesión es de ``core/sessions``; revocar un token, de ``core/tokens``."""
from __future__ import annotations

from datetime import timedelta

from ...db.types import Connection
from .. import audit, people, periods
from ..accounts.page import method_of, passkey_only, two_step_of
from ..audit.details import value_of
from ..audit.sentences import sentence
from ...clock import iso, iso_ago, now_iso, parse_iso, zone_of
from ...text import ua_summary
from . import count_people_since, list_all

# «Conectada ahora»: pidió algo hace menos de esto (``web/guards`` apunta la última vez como mucho una vez por minuto; lo
# que una página abierta pregunta sola no cuenta)
ONLINE_MINUTES = 5
IDLE_CHOICES = (1, 4, 8, 24, 24 * 7, 24 * 30)     # «Sin actividad desde hace más de…», en horas
TIMELINE = 10                                    # *Ahora*: los últimos sucesos
BROWSERS_SHOWN = 6                               # … y los navegadores más usados
LOGIN_WITHIN = timedelta(seconds=10)             # la entrada de la auditoría de una sesión: la de su persona, a la vez
SERIES = ("sessions", "tokens")                  # el gráfico: sesiones iniciadas y tokens creados
SERIES_ACTIONS = {"login": "sessions", "api_token_created": "tokens"}
# Lo que sale en *Última actividad*: la acción de la auditoría → el tipo de línea (su icono y su tono)
EVENTS = {"login": "login", "session_closed": "closed", "sessions_closed": "closed", "api_token_created": "created",
          "api_token_rotated": "rotated", "api_token_revoked": "revoked", "api_token_expired": "expired",
          "api_token_expiry_changed": "expiry", "api_token_disabled": "disabled", "api_token_enabled": "enabled",
          "api_token_offered": "offered", "api_token_offer_withdrawn": "withdrawn"}


def rows(conn: Connection, cfg: dict) -> list[dict]:
    """Las sesiones abiertas (la usada hace menos, primero), con lo que enseña la página: ``state`` (``online``, ``recent`` o
    ``expired``: ya no vale y la quitará la tarea de mantenimiento), ``browser`` («Edge · Windows»), ``ends_at`` (cuándo
    terminará si nadie la usa) y ``ends_by`` (por qué: ``idle``, sin actividad, o ``max``, por lo más que dura una sesión; lo
    que llegue antes), ``method`` (el método con el que entró; ``""`` si la auditoría ya no lo dice) y ``mfa`` (``accounts.page.two_step_of``, o ``passkey``)."""
    idle, longest = timedelta(hours=cfg["session"]["idle_hours"]), cfg["session"].get("max_hours") or 0
    now, online_since = now_iso(), iso_ago(minutes=ONLINE_MINUTES)
    found = [dict(row) for row in list_all(conn)]
    entries = _entries(conn, found)
    for s in found:
        ends, s["ends_by"] = parse_iso(s["last_seen_at"]) + idle, "idle"
        if longest:
            ends, s["ends_by"] = min((ends, "idle"), (parse_iso(s["created_at"]) + timedelta(hours=longest), "max"))
        s["ends_at"] = iso(ends)
        s["state"] = "expired" if s["ends_at"] <= now else "online" if s["last_seen_at"] >= online_since else "recent"
        s["browser"] = ua_summary(s["user_agent"])
        entry = _entry_of(entries.get(s["user_uid"], ()), s["created_at"])
        detail = entry["detail"] if entry else None
        s["method"] = method_of(detail) if entry else ""
        s["mfa"] = ("passkey" if passkey_only(detail) else two_step_of(detail)) if entry else None
    return found


def online_people(conn: Connection) -> int:
    """Cuántas personas están conectadas ahora: las que han usado alguna de sus sesiones en los últimos
    :data:`ONLINE_MINUTES` minutos (el Resumen; aquí se cuentan sesiones)."""
    return count_people_since(conn, iso_ago(minutes=ONLINE_MINUTES))


def _entries(conn: Connection, found: list[dict]) -> dict[str, list]:
    """Los inicios de sesión de la auditoría desde la sesión abierta más antigua, por persona."""
    out: dict[str, list] = {}
    if found:
        since = iso(parse_iso(min(s["created_at"] for s in found)) - LOGIN_WITHIN)
        for row in audit.of_actions_since(conn, ("login",), since):
            out.setdefault(row["user_uid"], []).append(row)
    return out


def _entry_of(entries, created_at: str):
    """La entrada de una sesión: la de su persona más cercana al momento en que se abrió (:data:`LOGIN_WITHIN`)."""
    opened = parse_iso(created_at)
    near = [(abs(parse_iso(e["at"]) - opened), i) for i, e in enumerate(entries)]
    best = min(near, default=None)
    return entries[best[1]] if best and best[0] <= LOGIN_WITHIN else None


def figures(found: list[dict], cfg: dict, current_id: str | None) -> dict:
    """Las cifras de las sesiones (``found``: :func:`rows`): cuántas y de cuántas personas, las conectadas ahora, las de
    administradores, las que llevan más de una hora sin usarse y lo que cerraría cada opción de «Sin actividad desde hace más
    de» (nunca la de quien mira, ``current_id``)."""
    by_person: dict[int, list] = {}
    for s in found:
        by_person.setdefault(s["user_id"], []).append(s)
    most = max(by_person.values(), key=len, default=[])
    admins = {s["user_id"]: people.shown_name(s) for s in found if s["role"] == "admin"}
    idle = [s for s in found if s["last_seen_at"] < iso_ago(hours=1)]
    others = [s for s in found if s["id"] != current_id]
    return {"total": len(found), "other_count": len(others), "user_count": len(by_person),
            "by_person": {user_id: len(theirs) for user_id, theirs in by_person.items()},
            "most": {"label": people.shown_name(most[0]), "count": len(most)} if len(most) > 1 else None,
            "online_count": sum(s["state"] == "online" for s in found),
            "admin_count": sum(s["role"] == "admin" for s in found), "admin_user_count": len(admins),
            "admin_labels": list(admins.values()),
            "idle_count": len(idle), "idle_oldest_at": min((s["last_seen_at"] for s in idle), default=None),
            "idle_choices": [{"hours": hours, "count": sum(s["last_seen_at"] < iso_ago(hours=hours) for s in others)}
                             for hours in IDLE_CHOICES if hours < cfg["session"]["idle_hours"] or hours == IDLE_CHOICES[0]]}


def overview(conn: Connection, cfg: dict, period: str, found: list[dict]) -> dict:
    """La pestaña *Ahora*, del periodo elegido (:mod:`periods`): las sesiones iniciadas y los tokens creados (en columnas por
    hora, día o semana), con qué navegador están las sesiones abiertas (``found``: :func:`rows`) y la última actividad:
    quién entró, qué sesiones cerró alguien y los tokens creados, renovados, revocados y caducados."""
    zone = zone_of(cfg)
    frame = periods.frame(period, zone)
    entries = audit.of_actions_since(conn, tuple(SERIES_ACTIONS), frame.since or "", limit=None)
    if frame.period == "all" and entries:
        frame = periods.frame(period, zone, oldest=min(row["at"] for row in entries))
    counts = [{key: 0 for key in SERIES} for _ in frame.starts]
    for row in entries:
        at = frame.place(row["at"])
        if at is not None:
            counts[at][SERIES_ACTIONS[row["action"]]] += 1
    columns = frame.columns(counts)
    totals = {key: sum(c["parts"][key] for c in columns) for key in SERIES}
    browsers: dict[str, int] = {}
    for s in found:
        browsers[s["browser"]] = browsers.get(s["browser"], 0) + 1
    most = max(browsers.values(), default=0) or 1
    return {"period": frame.period, "step": frame.step, "columns": columns, "totals": totals, "total": sum(totals.values()),
            "browsers": [{"label": label, "count": count, "percent": round(count * 100 / most)}
                         for label, count in sorted(browsers.items(), key=lambda item: (-item[1], item[0]))[:BROWSERS_SHOWN]],
            "timeline": periods.by_day(_timeline(conn, frame.since, found), zone)}


def _timeline(conn: Connection, since: str | None, found: list[dict]) -> list[dict]:
    """Los últimos sucesos (:data:`EVENTS`), lo más reciente primero: ``kind``, la frase de la auditoría (``said``:
    ``audit.sentences.sentence``) y, de lo que no dice la frase, el ``token`` (su nombre), la ``note`` con la que se revocó, la ``ip`` de la sesión que se
    cerró y, de un inicio de sesión, el ``method``, ``mfa`` y el ``browser`` (si esa sesión sigue abierta)."""
    latest = [row for row in audit.recent_of(conn, EVENTS, TIMELINE) if since is None or row["at"] >= since]
    known = people.of_rows(conn, latest, uid_column="user_uid")
    open_ones: dict[str, list] = {}
    for s in found:
        open_ones.setdefault(s["user_uid"], []).append(s)
    items = []
    for row in latest:
        kind, detail = EVENTS[row["action"]], row["detail"]
        item = {"kind": kind, "first_at": row["at"], "last_at": row["at"], "row": row,
                "said": sentence(row, known.get(row["username"], uid=row["user_uid"])),
                "token": "", "note": value_of(detail, "note"), "ip": value_of(detail, "session_ip"), "method": "", "mfa": None, "browser": ""}
        if kind in ("created", "revoked", "expired", "expiry", "disabled", "enabled", "offered", "withdrawn"):              # el de uno renovado ya va en su frase
            item["token"] = row["target"] if kind == "created" else value_of(detail, "label")
        if kind == "login":
            opened = next((s for s in open_ones.get(row["user_uid"], ())
                           if abs(parse_iso(s["created_at"]) - parse_iso(row["at"])) <= LOGIN_WITHIN), None)
            item.update(method=method_of(detail), browser=opened["browser"] if opened else "",
                        mfa="passkey" if passkey_only(detail) else two_step_of(detail))
        items.append(item)
    return items
