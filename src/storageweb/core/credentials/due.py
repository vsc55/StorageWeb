"""Cuándo toca cambiar cada credencial (``rotate_by``, con su aviso ``warn_days`` antes) y su aviso del Resumen."""
from __future__ import annotations

import datetime

from ...clock import local_today
from ...i18n import _, format_date, ngettext
from .. import alerts


def days_left(cred: dict, today: datetime.date) -> int | None:
    """Días hasta ``rotate_by`` (negativo: pasada); ``None`` sin fecha."""
    if not cred.get("rotate_by"):
        return None
    try:
        return (datetime.date.fromisoformat(cred["rotate_by"]) - today).days
    except ValueError:
        return None


def state_of_due(cred: dict, today: datetime.date) -> str:
    """``late`` (pasada), ``soon`` (dentro de su aviso), ``ok`` (con fecha, lejos) o ``""`` (sin fecha)."""
    left = days_left(cred, today)
    if left is None:
        return ""
    if left < 0:
        return "late"
    return "soon" if left <= int(cred.get("warn_days") or 0) else "ok"


def due_list(cfg: dict, today: datetime.date | None = None) -> list[dict]:
    """Las que tienen fecha, de la que antes toca a la que más tarde: ``{credential, days_left, due_state}``."""
    today = today or local_today(cfg)
    out = [{"credential": c, "days_left": days_left(c, today), "due_state": state_of_due(c, today)}
           for c in (cfg.get("security") or {}).get("credentials") or [] if c.get("rotate_by")]
    return sorted(out, key=lambda d: d["days_left"])


@alerts.source("credentials", order=45)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Un aviso por credencial que hay que cambiar ya (pasada: peligro) o pronto (dentro de sus días de aviso)."""
    out = []
    for row in due_list(ctx.cfg):
        cred, left = row["credential"], row["days_left"]
        when = format_date(cred["rotate_by"])
        if row["due_state"] == "late":
            out.append(alerts.alert("bad", f"credential_late:{cred['uid']}",
                                    _("The credential «%(name)s» should have been changed", name=cred["label"]),
                                    _("It was due on %(date)s.", date=when), "credentials", _("Change it"),
                                    f"cred-{cred['uid']}"))
        elif row["due_state"] == "soon":
            out.append(alerts.alert("warn", f"credential_due:{cred['uid']}",
                                    _("Change the credential «%(name)s» soon", name=cred["label"]),
                                    ngettext("Before %(date)s: in %(num)s day.", "Before %(date)s: in %(num)s days.",
                                             left, date=when) if left else
                                    _("Before %(date)s: today.", date=when), "credentials", _("Change it"),
                                    f"cred-{cred['uid']}"))
    return out
