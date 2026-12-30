"""La actividad de un enlace para compartir (``links.activity``, la página de «114 visitas»): cuatro cifras que dicen
algo (de cuántas personas distintas, cuánto del límite, por qué se rechazó), lo de cada uno de los últimos 30 días y lo
que ha pasado, por días y con lo repetido seguido en una línea («Abierto 79 veces entre 17:29 y 17:32»). Solo lee:
los sucesos vienen de ``core/links`` (su puerta), el gráfico y los días de ``core/periods``."""
from __future__ import annotations

from collections import Counter

from ...db.types import Connection
from ...clock import parse_iso, zone_of
from ...i18n import _, _l, ngettext
from .. import links, periods
from ..audit.details import detail_pairs, number_of, value_of
from .page import SERIES, SERIES_LABELS

RUN_GAP_MINUTES = 30        # lo mismo, desde la misma IP y el mismo navegador, con menos de esto entre medias: una línea
PROGRAM_RUN = 20            # tantas visitas seguidas en …
PROGRAM_MINUTES = 10        # … tan poco tiempo parecen un programa (un aviso en la línea)
MAX_RUNS = 400              # las líneas que se pintan como mucho (el CSV lleva cada suceso)

# Los filtros de «Lo que ha pasado» (?topic=) y los sucesos de cada uno
TOPIC_LABELS = {"all": _l("Everything"), "visits": _l("Visits"), "downloads": _l("Downloads and uploads"),
         "refused": _l("Refused")}
TOPICS = {"visits": {"opened", "unlocked"}, "downloads": {"download", "zip", "upload"},
         "refused": {"refused", "password_failed"}}
# Lo que se junta cuando se repite seguido (crear, cambiar o revocar el enlace va siempre en su línea)
JOINS = {"opened", "unlocked", "password_failed", "download", "zip", "upload", "refused"}
# El icono de cada línea (admin/settings/_timeline.html)
ICONS = {"created": "plus", "opened": "eye", "unlocked": "unlock", "password_failed": "lock", "download": "download",
         "zip": "download", "upload": "upload", "refused": "ban", "revoked": "x", "updated": "settings"}
TONES = {"password_failed": "warn", "refused": "warn", "revoked": "bad"}


def topic_of(value: str | None) -> str:
    """Un filtro válido (el pedido o «todo»)."""
    return value if value in TOPIC_LABELS else "all"


REVOKED_BY = {"owner": _l("by whoever shared it"), "admin": _l("by an administrator"),
              "deleted": _l("what it shared was deleted")}


def said(kind: str, detail: str | None) -> tuple[str, list[str]]:
    """Quién y qué, en palabras, de crear, cambiar o revocar un enlace (``detail`` como lo guardan ``links.link_detail`` y
    ``links.revoke``: «mode=download days=7 password=yes max_downloads=50 by=ana», «reason=admin by=ana») → ``(quién,
    trozos)``: «ver y descargar», «dura 7 días», «con contraseña», «hasta 50 descargas»…"""
    found = detail_pairs(detail)
    who = found.get("by", "")
    if kind == "revoked":
        return who, [str(REVOKED_BY[found["reason"]])] if found.get("reason") in REVOKED_BY else []
    parts: list[str] = []
    if found.get("mode") in links.MODE_LABELS:
        parts.append(str(links.MODE_LABELS[found["mode"]]).lower())
    if "days" in found:
        days = number_of(detail, "days")
        if not days:
            parts.append(_("never expires"))
        elif kind == "created":
            parts.append(ngettext("lasts %(num)s day", "lasts %(num)s days", days))
        else:
            parts.append(ngettext("%(num)s more day from then", "%(num)s more days from then", days))
    if found.get("password") == "yes":
        parts.append(_("with a password") if kind == "created" else _("new password"))
    elif found.get("password") == "no":
        parts.append(_("password removed"))
    if limit := number_of(detail, "max_downloads"):
        parts.append(ngettext("up to %(num)s download", "up to %(num)s downloads", limit))
    return who, parts


def _refused_why(detail: str | None) -> str:
    """Por qué se rechazó una visita, en palabras (``reason=``, :data:`links.REFUSED_LABELS`)."""
    reason = value_of(detail, "reason")
    return str(links.REFUSED_LABELS.get(reason, reason))


def joined(events, topic: str = "all") -> list[dict]:
    """Lo que ha pasado, lo más reciente primero: lo mismo seguido desde la misma IP y el mismo navegador (y, en un
    rechazo, por lo mismo; en una descarga, del mismo archivo) con menos de :data:`RUN_GAP_MINUTES` entre uno y otro es
    una línea, con ``count`` veces, de ``first`` a ``last``, lo descargado o subido (``size``) y ``program`` si son
    muchas visitas en muy poco tiempo. ``topic``: solo las de ese filtro (:data:`TOPICS`)."""
    wanted = TOPICS.get(topic)
    out: list[dict] = []
    for e in events:                                   # lo más reciente primero
        kind = e["event"]
        if wanted is not None and kind not in wanted:
            continue
        size = number_of(e["detail"], "size") if kind in ("download", "upload") else 0
        last = out[-1] if out else None
        if (last and kind in JOINS and last["kind"] == kind and last["ip"] == e["ip"] and last["ua"] == e["user_agent"]
                and (kind != "refused" or last["detail"] == e["detail"])
                and (kind not in ("download", "zip") or last["rel"] == e["rel"])
                and (parse_iso(last["first_at"]) - parse_iso(e["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
            last["first_at"] = e["at"]
            last["count"] += 1
            last["size"] += size
            if kind == "upload" and e["rel"]:
                last["names"].append(e["rel"].rpartition("/")[2])
            continue
        if len(out) >= MAX_RUNS:
            break
        out.append({"kind": kind, "first_at": e["at"], "last_at": e["at"], "count": 1, "ip": e["ip"], "ua": e["user_agent"],
                    "rel": e["rel"], "detail": e["detail"], "size": size,
                    "names": [e["rel"].rpartition("/")[2]] if kind == "upload" and e["rel"] else []})
    for item in out:
        span = (parse_iso(item["last_at"]) - parse_iso(item["first_at"])).total_seconds()
        item["program"] = item["kind"] == "opened" and item["count"] >= PROGRAM_RUN and span <= PROGRAM_MINUTES * 60
        item["why"] = _refused_why(item["detail"]) if item["kind"] == "refused" else ""
        item["who"], item["said"] = said(item["kind"], item["detail"]) if item["kind"] in ("created", "updated", "revoked") \
            else ("", [])
    return out


def page(conn: Connection, cfg: dict, link, uid: str, topic: str = "all") -> dict:
    """Lo que enseña la página: ``figures`` (las cuatro cifras), ``columns``/``totals``/``series`` (el gráfico de los
    últimos 30 días, solo las series que tienen sentido en este enlace), ``counts`` (cuántos sucesos de cada filtro),
    ``story`` (por días, :func:`periods.by_day`) y ``cut`` (si hay más de lo que se pinta)."""
    zone = zone_of(cfg)
    events = links.events(conn, uid)
    summary = links.summary(conn, [uid]).get(uid, {"visits": 0, "downloads": 0, "uploads": 0, "refused": 0, "last_at": ""})
    box = link["mode"] == "upload"
    # Las cuatro cifras: de cuántas personas distintas (IP + navegador), cuánto del límite y por qué se rechazó
    visitors = len({(e["ip"], e["user_agent"]) for e in events if e["event"] == "opened"})
    reasons = Counter(str(_("wrong password")) if e["event"] == "password_failed"
                      else _refused_why(e["detail"]) for e in events
                      if e["event"] in TOPICS["refused"])
    limit = link["max_downloads"] if not box else None
    figures = {"visits": summary["visits"], "visitors": visitors,
               "transfers": summary["uploads"] if box else summary["downloads"], "limit": limit,
               "limit_percent": min(100, round(summary["downloads"] * 100 / limit)) if limit else None,
               "refused": sum(reasons.values()), "why": reasons.most_common(1)[0][0] if reasons else "",
               "last_at": summary["last_at"]}
    # El gráfico: los últimos 30 días, por día, con las series de este enlace (un buzón no descarga; uno de descarga
    # no recibe)
    keys = [k for k in SERIES_LABELS if not (k == "upload" and not box) and not (k == "download" and box)]
    frame = periods.frame("30d", zone)
    counts = [dict.fromkeys(keys, 0) for _ in frame.starts]
    totals = dict.fromkeys(keys, 0)
    for e in events:
        series = SERIES.get(e["event"])
        if series not in totals:
            continue
        at = frame.place(e["at"])
        if at is not None:
            counts[at][series] += 1
            totals[series] += 1
    kinds = Counter(e["event"] for e in events)
    tabs = {key: (len(events) if key == "all" else sum(kinds[k] for k in TOPICS[key])) for key in TOPIC_LABELS}
    lines = joined(events, topic)
    return {"figures": figures, "columns": frame.columns(counts), "totals": totals,
            "series": {k: SERIES_LABELS[k] for k in keys}, "counts": tabs, "topic": topic,
            "story": periods.by_day(lines, zone), "cut": len(lines) >= MAX_RUNS, "events": len(events)}
