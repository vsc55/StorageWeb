"""Lo que enseña *Seguridad → Credenciales*: cada credencial con sus usos y si entra en ellos (de la última prueba de
cada ubicación, sin conectar), los números de *Ahora*, la banda y «Lo que ha pasado» (de la auditoría)."""
from __future__ import annotations

from ...db.types import Connection
from ...clock import local_today, zone_of
from ...i18n import _, _l, format_date, ngettext
from ...settings import credentials as kinds
from .. import alerts, audit, periods
from ..audit.details import detail_pairs
from ..locations import last_tests
from .due import days_left, state_of_due
from .testing import last_tests as credential_tests
from .manage import origin_of
from .uses import hand_written, repeated, uses

ACTIONS = ("credential_created", "credential_updated", "credential_deleted", "credential_linked",
           "credential_tested")
STORY_SHOWN = 30
# La cronología común (admin/settings/_timeline.html): el icono de cada suceso y el color de algunos
ICONS = {"credential_created": "plus", "credential_updated": "key", "credential_deleted": "delete",
         "credential_linked": "link", "credential_tested": "check-circle", "tested_bad": "alert"}
TONES = {"tested_bad": "bad", "credential_created": "info", "credential_updated": "info",
         "credential_deleted": "info", "credential_linked": "info"}
# Cómo está cada una (su punto en la lista y su texto para los lectores de pantalla)
STATE_LABELS = {"ok": _l("Gets in everywhere"), "bad": _l("Does not get in somewhere"), "warn": _l("To change soon"),
                "off": _l("Nobody uses it")}
# Cada clase de sitio que usa una: su nombre (con el tipo, el de su esquema en una ubicación) y su icono
PLACES = {"location": (_l("Storage location %(type)s"), "nas"), "ldap": (_l("LDAP directory · service account"), "users"),
          "smtp": (_l("Email of the notifications (SMTP)"), "mail"), "oidc": (_l("Sign-in with %(type)s"), "login"),
          "m365": (_l("Email by Microsoft 365 · application"), "mail")}
# Dónde vive cada una (la pastilla de su ficha y «Dónde viven»)
ORIGIN_LABELS = {"web": _l("Saved on the web, encrypted"), "file": _l("Written in config.json"),
                 "env": _l("From the environment")}
ORIGIN_ICONS = {"web": "shield", "file": "doc", "env": "server"}


def rows(cfg: dict, maint_state: dict, locks: dict[str, str]) -> list[dict]:
    """Una por credencial: ``{credential, kind, uses, tests: {ok, bad, none}, tone, days_left, due_state, definition}``. ``tone``:
    ``bad`` (no entra en alguno), ``warn`` (toca cambiarla), ``ok`` (entra en todos), ``off`` (nadie la usa)."""
    tests = last_tests(maint_state)
    others = credential_tests(maint_state)
    today = local_today(cfg)
    out = []
    for cred in cfg["security"].get("credentials") or []:
        used = uses(cfg, cred["uid"])
        found = {"ok": 0, "bad": 0, "none": 0}
        for use in used:
            text, icon = PLACES[use["kind"]]
            use.update(kind_text=str(text) % {"type": use["type"]}, icon=icon)
            test = tests.get(use["uid"]) if use["kind"] == "location" else others.get(use["key"])
            use["test"] = test
            found["none" if not test or test.get("ok") is None else "ok" if test.get("ok") else "bad"] += 1
        due = state_of_due(cred, today)
        tone = "bad" if found["bad"] else "warn" if due in ("late", "soon") else "ok" if used else "off"
        out.append({"credential": cred, "kind": kinds.kind(cred["kind"]), "uses": used, "tests": found,
                    "tone": tone, "state_label": STATE_LABELS[tone],
                    "days_left": days_left(cred, today), "due_state": due,
                    "definition": origin_of(locks, cred["uid"])})
    return out


def counts(cfg: dict, items: list[dict]) -> dict:
    """Los números de *Ahora* y de la banda."""
    used = [r for r in items if r["uses"]]
    return {"total": len(items), "used": len(used), "use_count": sum(len(r["uses"]) for r in items),
            "working": sum(1 for r in used if not r["tests"]["bad"]), "failing": [r for r in items if r["tests"]["bad"]],
            "due": [r for r in items if r["due_state"] in ("late", "soon")], "unused": [r for r in items if not r["uses"]],
            "linkable": hand_written(cfg), "repeated": repeated(cfg),
            "by_origin": {key: sum(1 for r in items if r["definition"]["origin"] == key) for key in ORIGIN_LABELS}}


def band(c: dict) -> dict:
    """La banda de la página: ``{tone, title, text}``."""
    if not c["total"]:
        return {"tone": "off", "title": _("No credentials yet"),
                "text": _("Save a user and its password once and choose it in every storage location that uses it.")}
    title = ngettext("%(num)s credential", "%(num)s credentials", c["total"])
    if c["failing"]:
        first = c["failing"][0]["credential"]["label"]
        return {"tone": "bad", "title": title + " · " + ngettext("%(num)s does not get in", "%(num)s do not get in",
                                                                  len(c["failing"])),
                "text": _("«%(name)s» fails where it is used", name=first)}
    if c["due"]:
        first = c["due"][0]
        return {"tone": "warn", "title": title + " · " + ngettext("%(num)s to change soon", "%(num)s to change soon",
                                                                   len(c["due"])),
                "text": _("«%(name)s» before %(date)s", name=first["credential"]["label"],
                          date=format_date(first["credential"]["rotate_by"]))}
    text = ngettext("used in %(num)s place", "used in %(num)s places", c["use_count"])
    return {"tone": "ok", "title": title, "text": text}


def story(conn: Connection, cfg: dict, label: str | None = None, limit: int = STORY_SHOWN) -> list[dict]:
    """«Lo que ha pasado», por días (de una, por su nombre en la auditoría; sin ``label``, de todas)."""
    found = (audit.on_targets(conn, [label], ACTIONS, limit=limit) if label
             else audit.recent(conn, limit=limit, actions=ACTIONS))
    items = []
    for row in found:
        kind, detail = row["action"], detail_pairs(row["detail"])
        if kind == "credential_tested" and detail.get("result") == "failed":
            kind = "tested_bad"
        items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "username": row["username"],
                      "user_uid": row["user_uid"], "label": row["target"] or "", "detail": detail})
    return periods.by_day(items[:limit], zone_of(cfg))


@alerts.source("credential_tests", order=46)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Una credencial que no entra en algún sitio que la usa (su última prueba, sin conectar): lo que pone en rojo la
    banda de *Seguridad → Credenciales* y su ficha. Las que toca cambiar tienen el suyo (``due``)."""
    if not (ctx.cfg.get("security") or {}).get("credentials"):
        return []
    tests, others = last_tests(ctx.maint_state or {}), credential_tests(ctx.maint_state or {})
    out = []
    for cred in ctx.cfg["security"]["credentials"]:
        bad = []
        for use in uses(ctx.cfg, cred["uid"]):
            test = tests.get(use["uid"]) if use["kind"] == "location" else others.get(use["key"])
            if test and test.get("ok") is False:
                bad.append(str(use.get("label") or use["uid"]))
        if bad:
            out.append(alerts.alert("warn", f"credential_failing:{cred['uid']}",
                                    _("The credential «%(name)s» does not get in", name=cred["label"]),
                                    _("Where it fails: %(places)s.", places=", ".join(bad)), "credentials",
                                    _("See it"), f"cred-{cred['uid']}"))
    return out
