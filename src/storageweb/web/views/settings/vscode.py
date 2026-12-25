"""Seguridad → VS Code: lo que el servidor propone y obliga a la extensión de quien sincroniza con él, a
todo el mundo y, por encima, a algunos grupos (``vscode.proposed``, ``vscode.required``, ``vscode.groups``;
settings/vscode_client.py). Dos pestañas, a la izquierda como en las demás páginas:

- **Ajustes**: los de un perfil, elegido arriba (``?group_uid=`` un grupo de la lista; sin él, todo el mundo): la
  tabla y el ajuste elegido (``?s=``). Lo que se guarda con el formulario lo lee ``security_forms._vscode``.
- **Servidores**: si la extensión lo usa solo (``vscode.exclusive``) o solo con otros, por su identificador
  (``vscode.allowed_server_ids``).
- **Ahora** (la primera, solo datos: ``apps.vscode_overview``): los equipos y sus cifras, lo que hizo la extensión
  por día, con qué versiones y editores y los últimos equipos en usarla.
- **Conexión**: la extensión para descargar, conectar desde el navegador (``security.app_connect_enabled``), si se entra con
  la cuenta del equipo (de cada método de inicio de sesión: aquí solo se ve), los equipos conectados (Revocar su token, sin
  recargar) y las plantillas de directivas de la organización para descargar.
- **Grupos**: los que tienen ajustes propios, por prioridad (si alguien está en varios, manda el de más
  arriba que diga algo de un ajuste): añadir y quitar, sin recargar la página; el orden (se arrastra) y si cada uno
  hereda de todo el mundo, con su formulario (``security_forms._vscode``, ``vscode_part=groups``).
"""
from __future__ import annotations

import io
import zipfile

from flask import abort, flash, redirect, render_template, request, url_for
from markupsafe import Markup

from .... import vsix
from ....core import apps, people, tokens
from ....core import groups as group_core
from ....core import server_id
from ....i18n import _
from ....settings import vscode_client
from ....settings.vscode_client import FREE, INHERIT, PROPOSED, REQUIRED
from ...context import get_db, settings
from ...downloads import attachment
from ...forms import page_of, per_page, query_arg, remembered
from ....core import periods
from ....text import fold
from ..home import extension
from .... import changes
from ....core.audit.details import detail_of
from ... import live, nav
from ...guards import admin_required, audit_event, wants_json
from . import bp
from .common import action_done, save_partial

def _text(row: dict, value) -> str:
    """Un valor de un ajuste de la extensión como se enseña: Activado/Desactivado, el texto de su opción, la lista."""
    if row["type"] == "boolean":
        return _("On") if value else _("Off")
    if row["choices"]:
        return dict(row["choices"]).get(value, str(value))
    if row["type"] == "array":
        return ", ".join(value or []) or _("(none)")
    return str(value)


def chosen_group(vscode: dict) -> str:
    """El grupo del perfil elegido (``?group_uid=``, o el del formulario): uno de la lista; ``""``, todo el mundo."""
    wanted = (request.args.get("group_uid") or request.form.get("vscode_group_uid") or "").strip().lower()
    return wanted if any(g["group_uid"] == wanted for g in vscode["groups"]) else ""


def _rows(vscode: dict, group_uid: str | None) -> list[dict]:
    """Las filas de un perfil, listas para enseñar: la descripción en HTML (Markdown seguro, como la ficha ⓘ), los
    textos de sus valores en texto y cómo se enseña lo suyo, lo de serie y lo de todo el mundo."""
    from ....core.preview import markdown  # noqa: PLC0415 (solo esta página)
    rows = vscode_client.items(vscode, group_uid)
    for row in rows:
        row["description_html"] = Markup(markdown.render(row["description"]).html)
        row["choices"] = [(value, Markup(markdown.render(label).html).striptags()) for value, label in row["choices"]]
        row["value_text"] = _text(row, row["value"])
        row["default_shown"] = _text(row, row["default"])
        row["everyone_shown"] = _text(row, row["everyone_value"])
    return rows


def _profiles(vscode: dict, every_group: list) -> list[dict]:
    """Los perfiles para el selector y la tabla de grupos: cada grupo de la lista, por prioridad (con su nombre, cuántas
    personas tiene y lo que dice) y, al final, todo el mundo. ``every_group``: los grupos (``groups.list_all``, una
    vez por página)."""
    known = {g["uid"]: g for g in every_group}
    out = []
    for i, entry in enumerate(vscode["groups"]):
        row = known.get(entry["group_uid"])
        out.append({
            "uid": entry["group_uid"], "priority": i + 1,
            "label": group_core.label(row) if row else _("Deleted group (%(uid)s)", uid=entry["group_uid"][:8]),
            "member_count": row["member_count"] if row else 0, "gone": row is None, "inherit": entry.get("inherit", True),
        })
    return out


def _says_shown(vscode: dict, group_uid: str | None) -> list[dict]:
    """Lo que dice un perfil de verdad (lo que propone, obliga o, un grupo, deja a cada persona a propósito), con sus
    valores en texto (la tabla de grupos). Lo que un grupo sin herencia no dice no se repite ajuste a ajuste: la tabla
    lo dice en una sola ficha."""
    entry = vscode_client.group_entry(vscode, group_uid) if group_uid else vscode
    said = set(entry.get("proposed", {})) | set(entry.get("required", {})) | set(entry.get("free", []))
    return [{"title": r["title"], "mode": r["mode"], "value_text": r["value_text"]} for r in _rows(vscode,
                                                                                                   group_uid) if r["key"] in said]


def _devices(found: list[dict]) -> dict:
    """Pestaña Conexión: la tabla de equipos, buscada (``?devices_q=``, por equipo o persona) y por páginas (``?devices_page=``,
    ``?devices_per_page=``: el paginador común, que renueva solo la lista). Las cifras de los equipos, en *Ahora*
    (``apps.vscode_overview``). ``found``: ``apps.devices`` (una vez por página: la banda y *Ahora* también)."""
    every, online = len(found), sum(d["online"] for d in found)
    wanted = fold(query_arg("devices_q"))
    if wanted:
        found = [d for d in found if wanted in fold(" ".join(str(d.get(k) or "") for k in ("device", "username", "label", "last_ip", "editor")))]
    # Lista (lo último usado primero) o por persona (``?devices_view=people``: cada persona con sus equipos), recordada
    view = remembered("devices_view", "vscode_devices_view", DEVICE_VIEWS, DEVICE_VIEWS[0])
    if view == "people":
        found = sorted(found, key=lambda d: (fold(people.shown_name(d)), d["user_id"]))
    size, sizes = per_page("vscode_devices_per_page", arg="devices_per_page")
    page, pages = page_of(len(found), size, "devices_page")
    rows = found[(page - 1) * size:page * size]
    groups: list[dict] = []
    for d in rows if view == "people" else ():
        if not groups or groups[-1]["user_id"] != d["user_id"]:
            theirs = [x for x in found if x["user_id"] == d["user_id"]]    # todos los suyos, no solo los de esta página
            groups.append({"user_id": d["user_id"], "username": d["username"], "user_uid": d["user_uid"], "rows": [],
                           "count": len(theirs), "online": sum(x["online"] for x in theirs)})
        groups[-1]["rows"].append(d)
    return {"vscode_query": query_arg("devices_q"),
            "vscode_devices": {"rows": rows, "groups": groups, "view": view, "page": page, "pages": pages,
                               "total": len(found), "unfiltered_count": every, "size": size, "sizes": sizes,
                               "online": online}}


DEVICE_VIEWS = ("list", "people")     # Conexión → Equipos conectados: en lista o por persona


def _counts(says: list[dict]) -> dict:
    """Lo que dice un perfil, en cifras para la lista de Grupos: cuántos obliga, propone y deja a cada persona, y los
    nombres de cada cosa (el título de su ficha)."""
    out = {}
    for mode, key in ((REQUIRED, "required"), (PROPOSED, "proposed"), (FREE, "free")):
        titles = [s["title"] for s in says if s["mode"] == mode]
        out[key], out[key + "_titles"] = len(titles), ", ".join(titles)
    return out


def context(cfg: dict) -> dict:
    """Lo que enseña la página: los perfiles por prioridad; en Ajustes, el elegido, sus filas, el ajuste elegido (``?s=``)
    y las cuentas de la cabecera; en Grupos, lo que dice cada uno y los grupos que se pueden añadir."""
    vscode = cfg["vscode"]
    every_group = group_core.list_all(get_db())
    found = apps.devices(get_db(), cfg)     # una vez: la banda, Conexión y Ahora
    profiles = _profiles(vscode, every_group)
    listed = {p["uid"] for p in profiles}
    for p in profiles:
        p["counts"] = _counts(_says_shown(vscode, p["uid"]))
    group = chosen_group(vscode)
    rows = _rows(vscode, group or None)
    keys = [row["key"] for row in rows]
    wanted = request.args.get("setting", "")
    said = [row["key"] for row in rows if row["mode"] in (PROPOSED, REQUIRED)]
    return {
        # La banda dice lo guardado (tras un error, ``cfg`` es lo escrito)
        "vscode_band": band(settings(), _exclusive(settings()["vscode"]), len(found)),
        "vscode_profiles": profiles, "vscode_known": vscode_client.known(),
        "vscode_everyone_counts": _counts(_says_shown(vscode, None)),
        "vscode_addable": [(g["uid"], group_core.label(g), g["member_count"]) for g in every_group
                           if g["uid"] not in listed],
        "vscode_items": rows, "vscode_group": group,
        "vscode_group_label": next((p["label"] for p in profiles if p["uid"] == group), ""),
        "vscode_group_inherit": next((p["inherit"] for p in profiles if p["uid"] == group), True),
        "vscode_not_inheriting": [p["label"] for p in profiles if not p["inherit"]],
        "vscode_selected": wanted if wanted in keys else (said[0] if said else (keys[0] if keys else "")),
        "vscode_count": {mode: sum(1 for row in rows if row["mode"] == mode) for mode in (FREE, PROPOSED, REQUIRED, INHERIT)},
        "vscode_total": len(rows),
        "vscode_server_id": server_id.server_id(get_db(), cfg),
        "vscode_exclusive": _exclusive(vscode),
        # Conexión: la extensión, quién entra con la cuenta del equipo, los equipos conectados y las plantillas
        "vscode_ext": extension(), **_devices(found), "vscode_now": apps.vscode_overview(
            get_db(), cfg, remembered("period", "vscode_period", list(periods.PERIODS), periods.DEFAULT_PERIOD), found=found),
        "period_labels": periods.PERIOD_LABELS, "vscode_ops": apps.OP_LABELS,
        # Se pone al día sola con lo que hace la extensión y sus tokens (core/apps._live, static/js/live.js)
        "live": live.config([changes.APPS]), "online_minutes": apps.ONLINE_MINUTES, "scope_labels": tokens.SCOPE_LABELS,
        "desktop_methods": apps.desktop_methods(cfg), "desktop_capable": apps.desktop_capable(cfg),
        "vscode_policies": bool(vsix.extension_files("policies/*.admx")),
        "vscode_guides": {"people": nav.DOCS_URL + "uso/vscode/", "policies": nav.DOCS_URL + "referencia/vscode-directivas/"},
    }


def _exclusive(vscode: dict) -> str:
    """Con qué servidores deja conectar: ``any``, ``only`` (solo este) o ``list`` (este y los de la lista)."""
    if not vscode["exclusive"]:
        return "any"
    return "list" if vscode["allowed_server_ids"] else "only"


def band(cfg: dict, exclusive: str, device_count: int) -> dict:
    """La banda de arriba: naranja si la extensión no puede sincronizar (la unidad de red apagada) o esta instalación
    no la trae (no se pueden listar sus ajustes); verde si el servidor dice algo (propone, obliga, tiene grupos o
    limita con qué otros servidores se usa); gris si lo deja todo a cada persona. Y lo de ahora en una línea."""
    vscode, known, webdav = cfg["vscode"], vscode_client.known(), bool(cfg["security"]["webdav_enabled"])
    says = bool(vscode["proposed"] or vscode["required"] or vscode["groups"] or exclusive != "any")
    return {"tone": "warn" if not (known and webdav) else ("ok" if says else "off"), "says": says, "known": known,
            "webdav": webdav, "proposed_count": len(vscode["proposed"]), "required_count": len(vscode["required"]),
            "group_count": len(vscode["groups"]), "exclusive": exclusive, "allowed_count": len(vscode["allowed_server_ids"]),
            "device_count": device_count}


def _groups_changed(change) -> tuple[bool, str]:
    """Cambia la lista de grupos (``change(lista)`` → la nueva o ``None`` si no hay nada que hacer) y la guarda."""
    current = [dict(g) for g in settings()["vscode"]["groups"]]
    new = change(current)
    if new is None:
        return False, ""
    _draft, error = save_partial(lambda: {"vscode": {"groups": new}}, strict=True)
    if error:
        return False, error.message
    audit_event("settings_updated", None, detail_of(section="vscode"))
    return True, ""


def _done(message: str, ok: bool, error: str):
    """La respuesta de una acción de la pantalla Grupos: JSON para la página; sin JavaScript, el aviso y vuelta a ella."""
    text = error or (message if ok else "")
    if wants_json():
        return action_done("vscode", "", text, ok=not error)
    if text:
        flash(text, "error" if error else "ok")
    return redirect(url_for("settings.page", page_key="vscode") + "#vsc-groups")   # (el ancla abre la pestaña Grupos)


@bp.route("/vscode/groups/add", methods=["POST"])
@admin_required
def vscode_group_add():
    """Añade un grupo al final de la lista (la menor prioridad), sin ajustes propios: lo que no dice, como para todo el
    mundo; sus ajustes se ponen en la pantalla Ajustes, eligiéndolo arriba."""
    uid = request.form.get("group_uid", "").strip().lower()
    if not group_core.get_by_uid(get_db(), uid):
        abort(404)
    ok, error = _groups_changed(lambda groups: None if any(g["group_uid"] == uid for g in groups)
                                else [*groups, {"group_uid": uid, "proposed": {}, "required": {}, "free": [], "inherit": True}])
    return _done(_("Group added: choose it in Settings to give it its own settings."), ok, error)


@bp.route("/vscode/groups/remove", methods=["POST"])
@admin_required
def vscode_group_remove():
    """Quita un grupo de la lista: sus personas vuelven a tener lo de todo el mundo."""
    uid = request.form.get("group_uid", "").strip().lower()
    ok, error = _groups_changed(lambda groups: [g for g in groups if g["group_uid"] != uid]
                                if any(g["group_uid"] == uid for g in groups) else None)
    return _done(_("Group removed: its people get what everyone gets."), ok, error)


# Las plantillas de directivas: las de Windows (ADMX y un ADML por idioma) y el ejemplo del archivo de macOS y Linux,
# tal como las trae la extensión (tools/policy-templates.js las genera; aquí solo se empaquetan)
POLICY_FILES = ("policies/*.admx", "policies/*/*.adml", "policies/*.example.json")


@bp.route("/vscode/policies.zip")
@admin_required
def vscode_policies():
    """Descargar las plantillas de directivas de la extensión (un .zip con la misma estructura que piden la directiva de
    grupo e Intune: el ADMX y una carpeta por idioma con su ADML). 404 si esta instalación no trae la extensión."""
    found = [rel for pattern in POLICY_FILES for rel in vsix.extension_files(pattern)]
    if not found:
        abort(404)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in found:
            text = vsix.extension_file(rel)
            if text is not None:
                zf.writestr(rel.removeprefix("policies/"), text.encode("utf-8"))
    audit_event("vscode_policies_downloaded", None, detail_of(count=len(found)))
    return attachment(buffer.getvalue(), "application/zip", "storageweb-vscode-policies.zip")


@bp.get("/vscode/devices/<int:token_id>")
@admin_required
def vscode_device(token_id: int):
    """La ficha de un equipo (al abrir su fila en Conexión: admin/vscode.js la pide y la pone debajo):
    direcciones, lo que hizo, carpetas, historia del token y últimos archivos (``apps.device_detail``)."""
    found = next((d for d in apps.devices(get_db(), settings()) if d["id"] == token_id), None)
    if found is None:
        abort(404)
    return render_template("admin/settings/vscode/_device.html", device=found, info=apps.device_detail(get_db(), found),
                           op_labels=apps.OP_LABELS, scope_labels=tokens.SCOPE_LABELS)


@bp.route("/vscode/devices/<int:token_id>/revoke", methods=["POST"])
@admin_required
def vscode_device_revoke(token_id: int):
    """Revocar el token de un equipo con VS Code: se borra y deja de valer para siempre (la extensión de ese equipo
    pide entrar otra vez; uno hecho a mano hay que crearlo de nuevo). Lo que hizo con él sigue en la auditoría y en
    *Ahora* (su marca, ``via=vscode``). Sin recargar."""
    token = tokens.get_by_id(get_db(), token_id)
    if token is None or not apps.is_vscode_token(token):
        abort(404)
    owner = people.get_by_id(get_db(), token["user_id"])
    tokens.delete(get_db(), token_id)
    audit_event("api_token_revoked", owner["username"] if owner else None, detail_of(label=token["label"]))
    return action_done("vscode", "vsc-devices", _("Token «%(name)s» revoked: the extension of that computer asks to sign in again.", name=token["label"]))
