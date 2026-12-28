"""La vista *Funciones* del Resumen: lo que se enciende y se apaga entero (``core.features``) y los métodos de inicio de
sesión, con su interruptor.

    POST /admin/features   ``feature`` (el ajuste, o ``auth:<clave>`` de un método) y ``state`` (on | off)

Cada una se guarda al momento, igual que desde su página de ajustes: con la misma validación y las mismas consecuencias.
"""
from __future__ import annotations

from flask import abort, flash, g, jsonify, redirect, request, url_for

from .... import providers
from ....core import homes, people
from ....core.audit.details import detail_of
from ....core.features import BY_PATH, FEATURES, Feature
from ....i18n import _, _l, ngettext
from ....settings.layers import set_path
from ... import nav
from ...context import get_db, request_memo, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from . import bp

AUTH = "auth:"                    # la clave de un método de inicio de sesión: auth:<su clave>
OWN_METHOD = _l("On. Your account signs in with this method: to turn it off, use an account of another one.")


def view_data(conn, cfg: dict) -> dict:
    """Las funciones por zona, en el orden del menú: ``{"groups": [{"key", "label", "rows"}], "on_count", "total"}``."""
    rows = {zone.key: [] for zone in nav.ZONES}
    for method in providers.methods():
        rows["people"].append(_method_row(method, cfg))
    for feature in FEATURES:
        rows[feature.zone].append(_feature_row(feature, conn, cfg))
    found = [row for group in rows.values() for row in group]
    return {"groups": [{"key": zone.key, "label": zone.label, "rows": rows[zone.key]} for zone in nav.ZONES],
            "on_count": sum(row["on"] for row in found), "total": len(found)}


def _feature_row(feature: Feature, conn, cfg: dict) -> dict:
    """Una función: su estado, por qué no se puede cambiar (``blocked``: fijada fuera de la web, o le falta otra) y lo que
    se pregunta al apagarla."""
    on, needed = feature.is_on(cfg), BY_PATH.get(feature.needs)
    blocked = runtime().lock_message(feature.path) if runtime().lock_of(feature.path) else ""
    waiting = needed is not None and not needed.is_on(cfg)
    if waiting and not blocked and not on:
        blocked = _("Needs «%(name)s».", name=needed.label)
    return {"key": feature.path, "label": feature.label, "icon": feature.icon, "hint": feature.hint, "on": on,
            "waiting": _("Needs «%(name)s».", name=needed.label) if waiting else "", "blocked": blocked,
            "off_text": _off_text(feature, conn, cfg) if on else "",
            "url": url_for("settings.page", page_key=nav.page_for_path(feature.path)) + "#f-" + feature.path.replace(".", "-")}


def _off_text(feature: Feature, conn, cfg: dict) -> str:
    """Lo que se pregunta al apagarla. Con las carpetas personales, también cuántas personas se quedan sin ninguna."""
    if feature.path != "storage.home_enabled":
        return str(feature.off_text)
    alone = homes.without_shares(people.active(conn, request_memo()), cfg)
    note = ngettext("%(num)s person does not enter any shared folder: without the personal ones, they have no folder "
                    "at all.", "%(num)s people do not enter any shared folder: without the personal ones, they have no "
                    "folder at all.", alone) if alone else ""
    return f"{feature.off_text} {note}".strip()


def _method_path(method) -> str:
    """El ajuste que enciende un método: el suyo o, en una familia (LDAP, OpenID Connect…), el de su elemento."""
    if method.family:
        return f"auth.{method.family}.providers.{method.uid()}.enabled"
    return f"auth.{method.key}.enabled"


def _method_row(method, cfg: dict) -> dict:
    on, path = method.enabled(cfg), _method_path(method)
    blocked = runtime().lock_message(path) if runtime().lock_of(path) else ""
    if not blocked and on and g.user["source"] == method.key:
        blocked = str(OWN_METHOD)
    if not blocked and not on:
        blocked = method.unavailable() or ""
    return {"key": AUTH + method.key, "label": _("Sign-in: %(name)s", name=method.label), "icon": method.icon,
            "hint": method.description, "on": on, "waiting": "", "blocked": blocked,
            "off_text": _("Whoever signs in with this method can no longer get in. Their accounts and files are kept."),
            "url": url_for("settings.page", page_key="auth") + f"#p-{method.key}"}


def _change(key: str, on: bool, cfg: dict) -> dict:
    """Lo que hay que guardar para dejar ``key`` encendida o apagada, como lo mandaría su página."""
    if not key.startswith(AUTH):
        out: dict = {}
        set_path(out, key, BY_PATH[key].values[on])
        return out
    method = providers.get(key[len(AUTH):])
    if not method.family:
        return {"auth": {method.key: {"enabled": on}}}
    items = [{**item, "enabled": on} if item["uid"] == method.uid() else dict(item)
             for item in cfg["auth"][method.family]["providers"]]
    return {"auth": {method.family: {"providers": items}}}


@bp.route("/features", methods=["POST"])
@admin_required
def feature_switch():
    """Enciende o apaga una función. Lo que no se puede (fijado fuera de la web, sin configurar…) contesta por qué."""
    from ..settings.common import save_partial  # noqa: PLC0415 (views/settings importa este paquete)
    key, state, cfg = request.form.get("feature", ""), request.form.get("state", ""), settings()
    row = next((r for group in view_data(get_db(), cfg)["groups"] for r in group["rows"] if r["key"] == key), None)
    if row is None:
        abort(404)
    if state not in ("on", "off"):
        abort(400)
    on = state == "on"
    if row["on"] == on:                       # otra pestaña u otra persona se adelantó
        return _done("")
    if row["blocked"]:
        return _done(row["blocked"], ok=False)
    _draft, error = save_partial(lambda: _change(key, on, cfg), strict=True)
    if error is not None:
        return _done(error.message, ok=False)
    path = _method_path(providers.get(key[len(AUTH):])) if key.startswith(AUTH) else key
    audit_event("settings_updated", None, detail_of(section=nav.page_for_path(path), fields=path, enabled=on))
    return _done(_("«%(name)s» is on.", name=row["label"]) if on else _("«%(name)s» is off.", name=row["label"]))


def _done(message: str, ok: bool = True):
    """Con JavaScript, el aviso y se renuevan sus partes (``data-quiet``); sin él, vuelta a *Funciones*."""
    if wants_json():
        return jsonify(ok=ok, message=message)
    if message:
        flash(message, "ok" if ok else "error")
    return redirect(url_for("admin.index", view="features"))
