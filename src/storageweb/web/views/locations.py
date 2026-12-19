"""Sistema → Almacenamiento externo (solo rol admin): ubicaciones S3, SMB… (un tipo por backend).

Edita ``storage.locations`` como el resto de ajustes (se guarda la diferencia con los valores
predeterminados; bloqueado si viene de config.json o del entorno). Los secretos no se muestran:
dejarlos vacíos conserva los guardados.
"""
from __future__ import annotations


from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from ...clock import iso_from_ts
from ...core import backends, locations as core
from ...core.locations import explorer, modes as location_modes, space as location_space
from ...core.security import PathError
from ...i18n import _, _l, duration_since, format_duration, format_size, ngettext
from ..context import get_db, maintenance_state, runtime, settings
from ..forms import remembered
from ..guards import admin_required, audit_event, wants_json
from ...text import sha256_hex
from .. import search
from .access import entity_lock, lock_context, refuse_if_locked
from .settings.common import save_partial

bp = Blueprint("locations", __name__, url_prefix="/admin/storage")

PATH = "storage.locations"


def _locations() -> list[dict]:
    return settings()["storage"]["locations"]


def _lock_context(loc: dict | None = None) -> dict:
    return lock_context("locations", loc)


def _refuse_if_locked(loc: dict | None):
    return refuse_if_locked("locations", loc, "locations.index")


def _shown(loc: dict) -> str:
    """Cómo se nombra una ubicación para la gente (y en la auditoría): su etiqueta; el uid solo si no tiene."""
    return loc.get("label") or loc["uid"]


def _status(loc: dict) -> dict:
    """Lo que se sabe de una ubicación sin conectarse: su última prueba (con cuánto hace, ``ago``) y su espacio
    (core/locations/space.view), de maintenance_state."""
    state = maintenance_state()
    test = core.last_tests(state).get(loc["uid"])
    if test:
        test = {**test, "ago": duration_since(test.get("at")) or format_duration(0)}
    return {"test": test, "space": location_space.view(loc, location_space.last(state).get(loc["uid"])),
            "mode": location_modes.views(settings()).get(loc["uid"])}


def _render(loc: dict, original: str | None, status: int = 200, error: str | None = None):
    title = (loc["label"] or loc["uid"]) if original else _("New storage location")
    stored = core.find(_locations(), original) if original else None
    schema = core.schema(loc["type"])
    has_secret = {name: bool(stored and stored.get(name)) for name in schema.secrets}
    uses = core.uses(settings(), original) if original else []
    cost = None
    if original:
        from ...core.finder import duplicates  # noqa: PLC0415
        cost = duplicates.location_cost(get_db(), settings(), original)
    return render_template("admin/locations/edit.html", loc=loc, schema=schema, original=original, title=title,
                           stamps=runtime().entity_stamps(get_db(), "locations", original) if original else None,
                           error=error, used_by=[u["label"] for u in uses], uses=uses,
                           search_cost={**cost, "bytes_text": format_size(cost["bytes"])} if cost else None,
                           where=core.describe(loc) if original else "",
                           **(_status(stored) if stored else {"space": location_space.view(loc, None)}),
                           has_secret=has_secret, **_lock_context(stored)), status


@bp.route("/")
@admin_required
def index():
    cfg = settings()
    rows = [{"loc": loc, "where": core.describe(loc), "uses": core.uses(cfg, loc["uid"]), **_status(loc)}
            for loc in _locations()]
    counts = {"total": len(rows), "used": sum(1 for r in rows if r["uses"]),
              "failing": sum(1 for r in rows if r["test"] and not r["test"]["ok"]),
              "untested": sum(1 for r in rows if not r["test"]),
              **location_space.summary(cfg, maintenance_state()),
              "paused": sum(1 for r in rows if r["mode"])}
    view = remembered("view", "locations_view", LIST_VIEWS, "cards")
    return render_template("admin/locations/index.html", rows=rows, counts=counts, schemas=core.schemas(), view=view,
                           **_lock_context())


LIST_VIEWS = ("cards", "rows", "grid")      # cómo se ve la lista de ubicaciones (admin/locations/_views.html)


def _store(original: str | None):
    stored = core.find(_locations(), original) if original else None
    refused = _refuse_if_locked(stored)
    if refused:
        return refused
    try:
        loc = core.from_form(request.form, stored)
    except core.LocationError as exc:
        if getattr(exc, "location", None) is None:
            abort(400)
        return _render(exc.location, original, 400, exc.message)      # el aviso, con lo escrito
    try:
        new_list = core.replace(_locations(), original, loc)
    except core.LocationError as exc:
        return _render(loc, original, 400, exc.message)
    _draft, error = save_partial(lambda: {"storage": {"locations": new_list}}, strict=True)
    if error:
        return _render(loc, original, 400, str(error))
    audit_event("location_created" if original is None else "location_updated", _shown(loc), core.describe(loc))
    flash(_("Storage location «%(label)s» saved.", label=loc["label"] or loc["uid"]), "info")
    if request.form.get("then") == "test":
        return _test(loc["uid"])
    return redirect(url_for("locations.index") + f"#loc-{loc['uid']}")


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    if request.method == "POST":
        return _store(None)
    if not request.args.get("type"):        # primero, de qué tipo (una rejilla con para qué sirve cada uno)
        refused = _refuse_if_locked(None)
        if refused:
            return refused
        return render_template("admin/locations/types.html", schemas=core.schemas(), **_lock_context())
    try:
        loc = core.blank(request.args.get("type", ""))
    except core.LocationError:
        abort(404)
    return _render(loc, None)


@bp.route("/<uid>", methods=["GET", "POST"])
@admin_required
def edit(uid: str):
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    if request.method == "POST":
        return _store(uid)
    return _render(loc, uid)


def _test(uid: str):
    """Prueba la conexión y la apunta (la última prueba: la lista y la ficha la enseñan). Desde la página
    (``data-quiet``), JSON: un aviso y se renuevan la tarjeta o el resumen, sin recargar; sin JavaScript, el aviso y
    de vuelta a la lista (``back=list``) o a la ficha."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    found = core.probe(settings(), [loc])     # y su espacio: la lista y la ficha lo tienen al día sin esperar a la tarea
    core.note_probes(get_db(), settings(), found)
    error = found[uid][0]["error"]
    audit_event("location_tested", _shown(loc), error or "ok")
    if error:
        message = _("The connection to «%(label)s» failed: %(error)s", label=loc["label"], error=error)
    else:
        message = _("The connection to «%(label)s» works.", label=loc["label"])     # la dirección ya está al lado
    if wants_json():
        return jsonify(ok=not error, message=message)
    flash(message, "error" if error else "info")
    if request.form.get("back") == "list":
        return redirect(url_for("locations.index") + f"#loc-{uid}")
    return redirect(url_for("locations.edit", uid=uid))


@bp.route("/<uid>/mode", methods=["POST"])
@admin_required
def mode(uid: str):
    """Activa, solo lectura o en mantenimiento, con su mensaje y la hora de vuelta. No es configuración: también en
    las ubicaciones de config.json o del entorno. Sin recargar (``data-quiet``): un aviso y se renuevan la tarjeta y
    el resumen; sin JavaScript, el aviso y de vuelta a la lista o a la ficha."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    cfg = settings()
    label = loc.get("label") or uid
    wanted = request.form.get("mode", "")
    try:
        until = (location_modes.parse_until(request.form.get("until", ""), cfg)
                 if wanted != location_modes.ACTIVE else None)
        entry = location_modes.set_mode(get_db(), cfg, uid, wanted, request.form.get("message", ""), until,
                                        g.user["username"], g.user["id"])
    except location_modes.ModeError as exc:
        ok, message = False, exc.message
    else:
        ok = True
        if entry is None:
            audit_event("location_enabled", label)
            message = _("«%(label)s» is active again.", label=label)
        else:
            detail = " · ".join(x for x in (entry["message"], entry["until"] and f"until={entry['until']}") if x)
            audit_event("location_maintenance" if entry["mode"] == location_modes.MAINTENANCE else "location_read_only",
                        label, detail or None)
            message = location_modes.text(entry, label)
    if wants_json():
        return jsonify(ok=ok, message=message)
    flash(message, "info" if ok else "error")
    if request.form.get("back") == "list":
        return redirect(url_for("locations.index") + f"#loc-{uid}")
    return redirect(url_for("locations.edit", uid=uid))


@bp.route("/test-all", methods=["POST"])
@admin_required
def test_all():
    """«Probar todas» (la cabecera de la lista): cada ubicación, a la vez, con su espacio; las que están en
    mantenimiento no (no se conecta a ellas). Sin recargar: un aviso con el resumen y se renuevan la placa y la lista."""
    cfg = settings()
    paused = [loc for loc in _locations()
              if (location_modes.of(cfg, loc["uid"]) or {}).get("mode") == location_modes.MAINTENANCE]
    locs = [loc for loc in _locations() if loc not in paused]
    found = core.probe(cfg, locs) if locs else {}
    core.note_probes(get_db(), cfg, found)
    for uid, (result, _space) in found.items():
        audit_event("location_tested", _shown(core.find(locs, uid)), result["error"] or "ok")
    failing = [_shown(core.find(locs, uid)) for uid, (result, _s) in found.items() if not result["ok"]]
    message = ngettext("%(num)s location tested", "%(num)s locations tested", len(found))
    message += ": " + (_("all of them connect.") if not failing else
                       _("%(names)s failed.", names=", ".join(failing)))
    if paused:
        message += " " + ngettext("%(num)s under maintenance was not tested.",
                                  "%(num)s under maintenance were not tested.", len(paused))
    if wants_json():
        return jsonify(ok=not failing, message=message)
    flash(message, "error" if failing else "info")
    return redirect(url_for("locations.index"))


@bp.route("/<uid>/test", methods=["POST"])
@admin_required
def test(uid: str):
    return _test(uid)


@bp.route("/try", methods=["POST"])
@admin_required
def try_draft():
    """«Probar» del formulario: prueba lo escrito sin guardar nada (los secretos vacíos, los guardados). No se apunta
    como «última prueba» (no es la ubicación guardada); se audita como ``location_tested`` con ``draft``. JSON para
    static/js/admin/location-form.js, que solo activa «Guardar» cuando esto pasa con lo que hay escrito."""
    original = request.form.get("original") or None
    stored = core.find(_locations(), original) if original else None
    if original and stored is None:
        abort(404)
    if entity_lock("locations", stored):
        loc = stored                    # fijada en config.json o el entorno: no se cambia desde aquí, se prueba esa
    else:
        try:
            loc = core.from_form(request.form, stored)
        except core.LocationError as exc:
            return jsonify(ok=False, message=exc.message)
    result = core.check(settings(), loc, draft=loc is not stored)
    audit_event("location_tested", loc.get("label") or None, "draft: " + (result["error"] or "ok"))
    if result["error"]:
        message = _("It does not connect: %(error)s", error=result["error"])
    else:
        message = _("It connects (%(ms)s ms). You can save it now.", ms=result["ms"])
    return jsonify(ok=result["ok"], message=message)


@bp.route("/<uid>/delete", methods=["POST"])
@admin_required
def delete(uid: str):
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    refused = _refuse_if_locked(loc)
    if refused:
        return refused
    try:
        new_list = core.remove(settings(), uid)
    except core.LocationError as exc:
        flash(exc.message, "error")
        return redirect(url_for("locations.edit", uid=uid))
    _draft, error = save_partial(lambda: {"storage": {"locations": new_list}}, strict=True)
    if error:
        flash(_("The changes were not saved: %(error)s", error=error), "error")
        return redirect(url_for("locations.edit", uid=uid))
    audit_event("location_deleted", _shown(loc), core.describe(loc))
    flash(_("Storage location «%(label)s» removed. Its files are still there.", label=loc["label"]), "info")
    return redirect(url_for("locations.index"))


# --------------------------------------------------------------------------- explorar (core/locations/explorer)

def _explore_rel(raw: str) -> str:
    try:
        return backends.clean_rel(raw or "")
    except PathError:
        abort(404)


def _came_from(args) -> dict:
    """De dónde se abrió el explorador (``from=list``: la lista; si no, la ficha), para volver allí."""
    return {"from": "list"} if args.get("from") == "list" else {}


def row_id(rel: str) -> str:
    """El id de una fila del explorador (lo renuevan «Medir» y «Medir todo» sin recargar)."""
    return "ex-" + sha256_hex(rel)[:12]


def _crumbs(loc: dict, rel: str) -> list[tuple[str, str]]:
    parts = rel.split("/") if rel else []
    return [(loc.get("label") or loc["uid"], "")] + [(part, "/".join(parts[:i + 1])) for i, part in enumerate(parts)]


@bp.route("/<uid>/explore")
@admin_required
def explore(uid: str):
    """Lo que hay en la ubicación: en la raíz, agrupado por para qué es (compartidas, personales, copias, sin usar);
    dentro de una carpeta, una tabla. Solo para ver; las personales, solo nombre y tamaño; borrar, solo lo que no usa
    nadie (``POST /jobs`` orphan_delete). Se conecta al abrirla (es lo que se pide) y lo audita."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    rel = _explore_rel(request.args.get("p", ""))
    cfg, state = settings(), maintenance_state()
    data, error = None, None
    try:
        data = explorer.listing(get_db(), cfg, state, loc, rel)
    except explorer.ExplorerError as exc:
        if exc.status in (403, 404):
            abort(exc.status, description=exc.message)
        error = {"message": exc.message, "maintenance": exc.status == 503}
    rows = data["rows"] if data else []
    homes = data["homes"] if data else []
    for row in rows + homes:
        row["id"] = row_id(row["rel"])
        row["modified"] = iso_from_ts(row["mtime"]) if row["mtime"] else None
    if data:
        audit_event("location_browsed", _shown(loc), rel or "/")
    folders = [r for r in rows if r["is_dir"]]
    orphans = [r for r in folders if r["purpose"]["deletable"]]
    plate = {"folders": len(folders), "ours": sum(1 for r in folders if r["purpose"]["kind"] not in ("orphan", "home_orphan")),
             "orphans": len(orphans), "orphans_size": sum(r["size"]["used"] for r in orphans if r["size"]),
             "space": location_space.view(loc, location_space.last(state).get(uid))}
    return render_template("admin/locations/explore.html", loc=loc, rel=rel, rows=rows, error=error,
                           came_from=_came_from(request.args).get("from", ""), keep=_came_from(request.args),
                           groups=explorer.grouped(rows, homes) if not rel else None, plate=plate,
                           home_base=data["map"].home_base if data else None,
                           crumbs=_crumbs(loc, rel), where=core.describe(loc, rel),
                           unmeasured=[r["rel"] for r in folders + homes if r["size"] is None])


@bp.route("/<uid>/explore/measure", methods=["POST"])
@admin_required
def explore_measure(uid: str):
    """«Medir» una carpeta (``p``) o, con ``all``, las de la carpeta abierta que aún no tienen tamaño (acotado: lo que
    no dé tiempo, en otra vuelta). Sin recargar: un aviso y se renuevan la fila o la lista."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    rels = [_explore_rel(r) for r in request.form.getlist("p") if r]
    if not rels:
        abort(400)
    cfg = settings()
    mode = location_modes.of(cfg, uid)
    if (mode or {}).get("mode") == location_modes.MAINTENANCE:
        ok, message = False, location_modes.text(mode, loc.get("label") or uid)
    else:
        m = explorer.map_of(get_db(), cfg, loc)
        # Lo que se ve en una carpeta que se puede abrir (también una personal: su tamaño sí, su contenido no)
        rels = [r for r in rels if explorer.can_enter(m, r.rsplit("/", 1)[0] if "/" in r else "")]
        try:
            found = explorer.measure(get_db(), cfg, loc, rels,
                                     explorer.MEASURE_ALL_SECONDS if len(rels) > 1 else explorer.MEASURE_SECONDS)
        except backends.BackendError as exc:
            found, ok, message = {}, False, exc.message
        else:
            ok = True
            left = len(rels) - len(found)
            message = ngettext("%(num)s folder measured.", "%(num)s folders measured.", len(found))
            if left:
                message += " " + ngettext("%(num)s left: measure again to go on.", "%(num)s left: measure again to go on.",
                                          left)
    if wants_json():
        return jsonify(ok=ok, message=message)
    flash(message, "info" if ok else "error")
    return redirect(url_for("locations.explore", uid=uid, p=request.form.get("back", ""), **_came_from(request.form)))


@bp.route("/<uid>/explore/delete", methods=["POST"])
@admin_required
def explore_delete(uid: str):
    """Sin JavaScript: borrar una carpeta que no usa nadie (con JavaScript va por ``POST /jobs``, con su barra)."""
    from .jobs import start_orphan_delete  # noqa: PLC0415
    from ...core import jobs  # noqa: PLC0415
    rel = request.form.get("p", "")
    try:
        start_orphan_delete(uid, rel, request.form.get("confirm", ""))
        flash(_("Deleting «%(name)s» in the background.", name=rel.rsplit("/", 1)[-1]), "info")
    except jobs.JobError as exc:
        flash(exc.message, "error")
    return redirect(url_for("locations.explore", uid=uid, p=request.form.get("back", ""), **_came_from(request.form)))


@search.provider("location", _l("Storage locations"), order=40)
def _search_locations(terms, conn, cfg):
    return [search.item("location", loc["label"], core.describe(loc), url_for("locations.edit", uid=loc["uid"]),
                        icon="folder")
            for loc in cfg["storage"]["locations"]
            if search.matches(terms, loc["label"], loc.get("description", ""), loc["type"], core.describe(loc))]


# --------------------------------------------------------------------------- ⓘ de cada campo del formulario

def _common_labels() -> dict:
    return {"label": _("Label"), "description": _("Description"), "quota_exempt": _("Does not count for the quota"),
            "search": _("What the search looks at"),
            "windows_server": _("The server is Windows"), "low_space_percent": _("Warn when free space falls below")}


@bp.route("/field-info")
@admin_required
def field_info():
    """La ⓘ de un campo de una ubicación: la misma ficha que la de los ajustes (admin/settings/_field_info.html), con lo
    suyo: una ubicación se fija entera en config.json o el entorno (``storage.locations``), no opción a opción; con los
    valores de esta (``uid``, vacío si es nueva: entonces el ejemplo lleva uno nuevo) y nunca un secreto."""
    import json  # noqa: PLC0415
    import uuid  # noqa: PLC0415

    from markupsafe import Markup  # noqa: PLC0415

    from ...core.preview import markdown  # noqa: PLC0415
    from ...settings import fields, snippets  # noqa: PLC0415
    from ...settings.env import env_name  # noqa: PLC0415
    from ...settings.location_types import get as schema_of  # noqa: PLC0415
    from .. import nav  # noqa: PLC0415
    from .settings.field_info import REFERENCE  # noqa: PLC0415

    kind, option, uid = request.args.get("type", ""), request.args.get("option", ""), request.args.get("uid", "")
    schema = schema_of(kind)
    if schema is None:
        abort(404)
    common = _common_labels()
    opt = next((o for o in schema.options if o.name == option), None)
    if opt is None and option not in common:
        abort(404)
    loc = (core.find(_locations(), uid) if uid else None) or core.blank(kind)
    blank = core.blank(kind)
    secret = bool(opt and opt.secret)
    if opt is not None:
        label, doc, help_ = str(opt.label), opt.doc, str(opt.help or "")
    else:
        info = fields.field(f"storage.locations[].{option}")
        label, doc, help_ = str(common[option]), (info.doc if info else ""), ""
    value, default = loc.get(option), blank.get(option)
    # La ubicación entera, como iría en config.json: lo que tiene valor (los secretos, cifrados; los vacíos, fuera)
    keep = ["uid", "label", "description", "type", *(o.name for o in schema.options), "quota_exempt",
            "search", "low_space_percent"]
    if schema.windows_option:
        keep.append("windows_server")
    item = {}
    for key in keep:
        val = loc.get(key)
        if key in schema.secrets:
            if val:
                item[key] = "enc:v1:…"
            continue
        if key in ("uid", "label", "type") or (val not in ("", None, False, []) and val != blank.get(key)):
            item[key] = val
    # Una nueva: un uid de ejemplo, nuevo (en config.json cada ubicación lleva el suyo: un UUID), y una etiqueta
    item["uid"] = item.get("uid") or str(uuid.uuid4())
    item["label"] = item.get("label") or (schema.name_placeholder or kind)
    whole = [item]
    tabs = [("config", json.dumps({"storage": {"locations": whole}}, indent=2, ensure_ascii=False)),
            ("env", snippets.env_line("storage.locations", whole)),
            ("docker", snippets.compose("storage.locations", whole))]
    origin = loc.get("origin") if loc.get("origin") in ("file", "env") else None
    page = nav.PAGES.get("locations")
    zone = nav.ZONE_OF.get("locations")
    kind_text = (_("Secret text: it is kept encrypted and never shown again") if secret else
                 {"bool": _("On or off"), "number": _("A number"), "text": _("Text"), "list": _("A list (in the environment, as JSON)"),
                  "object": _("A set of values (in the environment, as JSON)")}[snippets.kind(default if default is not None else "")])
    return render_template(
        "admin/settings/_field_info.html", path=f"storage.locations[].{option}", label=label,
        doc=Markup(markdown.render(doc + (f"\n\n{help_}" if help_ and help_ not in doc else "")).html) if doc else "",
        tip=_("A location is set whole in config.json or the environment (all its options together, in "
              "storage.locations), not option by option; this one, with the values it has now."),
        now=(_("saved") if value else _("empty")) if secret else fields.display(option, value),
        default=fields.display(option, default) if default not in (None, "") or isinstance(default, bool) else "",
        default_form="" if secret or default is None else str(default),
        shape=None, origin=origin, env_var=env_name("storage.locations") if origin == "env" else "",
        config_file=str(runtime().cfg_path), kind=kind_text,
        where=f"{zone.label} → {page.label}" if page and zone else "", tabs=tabs, secret=secret,
        aliases=[], long_name=env_name("storage.locations"), reference=REFERENCE)
