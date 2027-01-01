"""Sistema → Almacenamiento (solo rol admin): ubicaciones S3, SMB… (un tipo por backend).

Una banda arriba y dos pestañas: *Ahora* (``/``: las cifras, el espacio y la última prueba de cada una y lo que ha
pasado; core/locations/page) y *Ubicaciones* (``/<uid>``: lista y ficha, con sus pestañas Resumen, Espacio, Estado,
Explorar —``/<uid>/explore``, la misma ficha con el explorador: solo conecta al abrirla—, Búsqueda y Conexión).

Edita ``storage.locations`` como el resto de ajustes (se guarda la diferencia con los valores
predeterminados; bloqueado si viene de config.json o del entorno). Los secretos no se muestran:
dejarlos vacíos conserva los guardados.
"""
from __future__ import annotations


from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from ...clock import iso_from_ts
from ...core import backends, locations as core, periods, server_folders, slots
from ...core.audit.details import detail_of
from ...core.locations import explorer, modes as location_modes, page as location_page, space as location_space
from ...core.safe_paths import PathError
from ...i18n import _, _l, duration_since, format_duration, format_size, ngettext
from ..context import get_db, maintenance_state, request_memo, runtime, settings
from ..forms import remembered, split_lines
from ..guards import admin_required, audit_event, wants_json
from ...text import sha256_hex
from .. import search
from .access import entity_lock, lock_context, refuse_if_locked
from .settings.common import save_partial

bp = Blueprint("locations", __name__, url_prefix="/admin/locations")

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


def _tested(error: str | None, draft: bool = False) -> str:
    """El detalle de ``location_tested``: ``result=`` ok|failed, el ``error=`` y ``draft=yes`` si se probó lo escrito."""
    return detail_of(result="failed" if error else "ok", error=error, draft=draft or None)


def _status(loc: dict) -> dict:
    """Lo que se sabe de una ubicación sin conectarse: su última prueba (con cuánto hace, ``ago``) y su espacio
    (core/locations/space.view), de state:maintenance."""
    state = maintenance_state()
    test = core.last_tests(state).get(loc["uid"])
    if test:
        test = {"cut": False, **test, "ago": duration_since(test.get("at")) or format_duration(0)}
    gate = backends.gates().get(loc["uid"])
    return {"test": test, "in_use": {"used": gate.running, "limit": gate.at_once} if gate else None,
            "space": location_space.view(loc, location_space.last(state).get(loc["uid"])),
            "mode": location_modes.views(settings()).get(loc["uid"])}


def _disk(allowed: list[str] | None = None) -> tuple[dict, dict]:
    """El disco del servidor (core/server_folders): lo que hay en uso y dónde (``view``) y su resumen (``disk``).
    ``allowed``: la lista que se enseña (tras un error, la escrita)."""
    view = server_folders.overview_once(request_memo(), get_db(), settings(), allowed)
    return view, server_folders.disk(view)


def _shell() -> dict:
    """Lo de toda la página (la banda, el menú, la lista de la izquierda): el disco del servidor, cada ubicación con
    lo que se sabe de ella sin conectarse, las cifras y el tono de la banda."""
    cfg = settings()
    rows = [{"location": loc, "where": core.describe(loc), "uses": core.uses(cfg, loc["uid"]), **_status(loc)}
            for loc in _locations()]
    counts = location_page.counts(rows, cfg, maintenance_state())
    _view, disk = _disk()
    return {"rows": rows, "counts": counts, "band": location_page.band(counts), "schemas": core.schemas(),
            "disk": disk}


TABS = ("summary", "space", "state", "explore", "search", "connection")     # las pestañas de la ficha (?tab=)


def _credential_context(cfg: dict, loc: dict, schema) -> dict:
    """Las credenciales guardadas que puede elegir (core/credentials.offered: las de los tipos que acepta, sin
    secretos), la elegida y las opciones que pondría una (core/locations.credential_options)."""
    from ...core import credentials as saved_credentials  # noqa: PLC0415
    offered = saved_credentials.offered(cfg, schema.credential_kinds)
    chosen = next((c for c in offered if c["uid"] == loc.get("credential")), None)
    return {"saved_credentials": offered, "chosen_credential": chosen,
            "credential_options": core.credential_options(loc["type"])}


def _render(loc: dict, original_uid: str | None, status: int = 200, error: str | None = None, explore_rel: str | None = None):
    """La ficha (lista y ficha: la pestaña Ubicaciones). Con ``explore_rel`` (o ``?tab=explore``), con el explorador
    ya dentro: es lo que se conecta a la ubicación; si no, su pestaña lo pide al abrirla."""
    title = (loc["label"] or loc["uid"]) if original_uid else _("New storage location")
    stored = core.find(_locations(), original_uid) if original_uid else None
    schema = core.schema(loc["type"])
    has_secret = {name: bool(stored and stored.get(name)) for name in schema.secrets}
    cfg = settings()
    uses = core.uses(cfg, original_uid) if original_uid else []
    cost = None
    ctx = {}
    if original_uid:
        from ...core.finder import duplicates, index as finder_index  # noqa: PLC0415
        from ...core import integrity  # noqa: PLC0415
        cost = duplicates.location_cost(get_db(), cfg, original_uid)
        status_now = _status(stored)
        space = status_now["space"]
        indexed = finder_index.location_overview(get_db(), cfg, original_uid)
        if indexed:
            indexed.update(listed_ago=duration_since(indexed["listed_at"]) if indexed["listed_at"] else "",
                           open_cases=integrity.open_in_places(get_db(), indexed["places"]))
        user = next(((str(o.label), stored.get(o.name)) for o in schema.options
                     if o.section == "credentials" and not o.secret and stored.get(o.name)), None)
        ctx.update(status_now, chart=location_page.space_chart(maintenance_state(), original_uid, space),
                   state_history=location_page.state_history(get_db(), cfg, _shown(stored)), indexed=indexed,
                   story_icons=location_page.ICONS, story_tones=location_page.TONES,
                   uses_text=location_page.uses_text(uses), credential=user,
                   search_text=location_page.SEARCH_MODES.get(stored.get("search_mode") or "names"))
        if explore_rel is None and request.args.get("tab") == "explore":
            explore_rel = _explore_rel(request.args.get("path", ""))
        if explore_rel is not None:
            ctx.update(explore=_explore(stored, explore_rel))
    else:
        ctx.update(space=location_space.view(loc, None))
    ctx.update(_credential_context(cfg, loc, schema))
    return render_template("admin/locations/edit.html", location=loc, schema=schema, original_uid=original_uid, title=title,
                           stamps=runtime().entity_stamps(get_db(), "locations", original_uid) if original_uid else None,
                           error=error, used_by=[u["label"] for u in uses], uses=uses,
                           search_cost={**cost, "size_text": format_size(cost["size"])} if cost else None,
                           where=core.describe(loc) if original_uid else "", finder_engine=cfg["finder"].get("engine"),
                           has_secret=has_secret, diagram=location_page.diagram_parts(schema),
                           general_limits=_general_limits(cfg),
                           **ctx, **_shell(), **_lock_context(stored)), status


def _general_limits(cfg: dict) -> dict:
    """Lo general, para decirlo en la ficha: cuántas a la vez, con el número que sale."""
    general = backends.general_limits(cfg)
    return {**general, "at_once": general["at_once"] or slots.SLOW.limit}


DISK_TABS = ("summary", "allowed", "used", "explore")   # las pestañas del disco del servidor (?tab=)


# Las dos maneras de ver las permitidas (admin/allowed-folders.js las pinta y recuerda la elegida en el navegador)
ALLOWED_VIEWS = (("table", "list", _l("Table")), ("tree", "branch", _l("Tree")))


@bp.route("/server", methods=["GET", "POST"])
@admin_required
def disk():
    """El disco del servidor, como una ubicación más (fija: no se crea ni se quita): Resumen (su espacio, sin conectar a
    nada, y quién lo usa), Permitidas (``storage.allowed_folders``: en qué carpetas del disco puede haber carpetas
    compartidas y personales, y las únicas que Examinar enseña en él) y En uso (cada carpeta de StorageWeb en el disco,
    agrupada por la permitida que la contiene) y Explorar (solo lectura, dentro de las permitidas: ``?path=``). Guardar las
    permitidas es un ajuste más (``settings-form``: borradores, Descartar, bloqueos de config.json)."""
    error = error_field = None
    status, allowed = 200, None
    if request.method == "POST":
        allowed = split_lines("storage_allowed_folders")
        draft, failure = save_partial(lambda: {"storage": {"allowed_folders": allowed}})
        if failure is None:
            audit_event("settings_updated", None, detail_of(fields="storage.allowed_folders"))
            flash(_("Allowed server folders saved."), "ok")
            return redirect(url_for("locations.disk", tab="allowed"))
        status, error, error_field = 400, failure, getattr(failure, "field", None) or "storage.allowed_folders"
    view, summary = _disk(allowed if allowed is not None else settings()["storage"]["allowed_folders"])
    info = {
        # Lo que se sabe de cada permitida guardada (por la ruta tal como está en el ajuste)
        "allowed": {g["path"]: {"real_path": g["real_path"], "exists": g["exists"], "network": g["network"],
                                "free": format_size(g["free"]) if g["total"] else ""}
                    for g in view["groups"] if g["path"]},
        # Las carpetas de StorageWeb en el disco: con ellas cada vista dice qué queda dentro y qué fuera
        "used": [{"path": r["real_path"] or r["path"], "label": r["label"], "kind": r["kind"]} for r in view["rows"]],
        "suggested": view["suggested"],
        "disks": [{"name": d["name"], "free": format_size(d["free"]) if d["total"] else ""} for d in view["disks"]],
    }
    wanted = request.args.get("path", "") if request.method == "GET" else ""
    explored = server_folders.explore(view, wanted)
    if wanted and not explored["error"]:
        audit_event("disk_browsed", explored["path"])
    return render_template("admin/locations/disk.html", explored=explored, folders=view, folder_tabs=server_folders.tabs(view),
                           allowed_info=info, allowed_views=ALLOWED_VIEWS, allowed_text="\n".join(allowed if allowed is not None else
                                                                      settings()["storage"]["allowed_folders"]),
                           allowed_lock=runtime().lock_of("storage.allowed_folders"),
                           is_locked=lambda field: bool(runtime().lock_of(field)),
                           error=error, error_field=error_field, original_uid=None, **_shell(),
                           **_lock_context()), status


@bp.route("/")
@admin_required
def index():
    """*Ahora*: las cifras, el espacio de cada ubicación, sus pruebas de cada día y lo que ha pasado, en el periodo
    elegido (24 horas, 7 o 30 días; ``?period=``, se recuerda)."""
    shell = _shell()
    period = remembered("period", "locations_period", location_page.PERIODS, periods.DEFAULT_PERIOD)
    grid = location_page.test_grid(get_db(), settings(), shell["rows"], period) if shell["rows"] else None
    story = location_page.story(get_db(), settings(), shell["rows"], period) if shell["rows"] else []
    return render_template("admin/locations/index.html", period=period, period_labels=periods.labels(location_page.PERIODS), grid=grid,
                           story=story, story_icons=location_page.ICONS, story_tones=location_page.TONES, **shell, **_lock_context())


def _store(original_uid: str | None):
    """Guarda una ubicación (``original_uid`` ``None``: nueva). Con un error, la ficha otra vez con lo escrito. Con
    ``test_after_save`` se prueba después: una que no contesta se guarda igual."""
    stored = core.find(_locations(), original_uid) if original_uid else None
    refused = _refuse_if_locked(stored)
    if refused:
        return refused
    try:
        loc = core.from_form(request.form, stored)
    except core.LocationError as exc:
        if getattr(exc, "location", None) is None:
            abort(400)
        return _render(exc.location, original_uid, 400, exc)      # el aviso, con lo escrito
    try:
        new_list = core.put(_locations(), original_uid, loc)
    except core.LocationError as exc:
        return _render(loc, original_uid, 400, exc)
    _draft, error = save_partial(lambda: {"storage": {"locations": new_list}}, strict=True)
    if error:
        return _render(loc, original_uid, 400, error)
    audit_event("location_created" if original_uid is None else "location_updated", _shown(loc), detail_of(where=core.describe(loc)))
    flash(_("Storage location «%(label)s» saved.", label=loc["label"] or loc["uid"]), "ok")
    if request.form.get("test_after_save") == "1":
        return _test(loc["uid"])
    return redirect(url_for("locations.edit", uid=loc["uid"]))


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    if request.method == "POST":
        return _store(None)
    copied = core.find(_locations(), request.args.get("copy", "")) if request.args.get("copy") else None
    if copied is not None:                  # Clonar: como esa, con la etiqueta de copia y sin sus secretos
        return _render(core.clone(_locations(), copied), None)
    if not request.args.get("type"):        # primero, de qué tipo (una tarjeta por tipo con lo que da cada uno)
        refused = _refuse_if_locked(None)
        if refused:
            return refused
        return render_template("admin/locations/types.html", cards=core.type_cards(), original_uid=None,
                               schema=None, chosen="smb", **_shell(), **_lock_context())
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
    de vuelta a la ficha."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    found = core.test_many(settings(), [loc])     # y su espacio: la lista y la ficha lo tienen al día sin esperar a la tarea
    core.note_probes(get_db(), settings(), found)
    error = found[uid][0]["error"]
    audit_event("location_tested", _shown(loc), _tested(error))
    if error:
        message = _("The connection to «%(label)s» failed: %(error)s", label=loc["label"], error=error)
    else:
        message = _("The connection to «%(label)s» works.", label=loc["label"])     # la dirección ya está al lado
    if wants_json():
        return jsonify(ok=not error, message=message)
    flash(message, "error" if error else "ok")
    return redirect(url_for("locations.edit", uid=uid))


@bp.route("/<uid>/mode", methods=["POST"])
@admin_required
def mode(uid: str):
    """Activa, solo lectura o en mantenimiento, con su mensaje y la hora de vuelta. No es configuración: también en
    las ubicaciones de config.json o del entorno. Sin recargar (``data-quiet``): un aviso y se renuevan la tarjeta y
    el resumen; sin JavaScript, el aviso y de vuelta a la ficha."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    cfg = settings()
    label = loc.get("label") or uid
    wanted = request.form.get("mode", "")
    try:
        until = (location_modes.parse_until(request.form.get("until", ""), cfg)
                 if wanted != location_modes.ACTIVE else None)
        entry = location_modes.set_mode(get_db(), cfg, uid, wanted, request.form.get("note", ""), until,
                                        g.user["username"], g.user["id"])
    except location_modes.ModeError as exc:
        ok, message = False, exc.message
    else:
        ok = True
        if entry is None:
            audit_event("location_enabled", label)
            message = _("«%(label)s» is active again.", label=label)
        else:
            audit_event("location_paused" if entry["mode"] == location_modes.MAINTENANCE else "location_set_read_only",
                        label, detail_of(note=entry["note"], until=entry["until"]))
            message = location_modes.text(entry, label)
    if wants_json():
        return jsonify(ok=ok, message=message)
    flash(message, "ok" if ok else "error")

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
    found = core.test_many(cfg, locs) if locs else {}
    core.note_probes(get_db(), cfg, found)
    for uid, (result, _space) in found.items():
        audit_event("location_tested", _shown(core.find(locs, uid)), _tested(result["error"]))
    failing = [_shown(core.find(locs, uid)) for uid, (result, _s) in found.items() if not result["ok"]]
    message = ngettext("%(num)s location tested", "%(num)s locations tested", len(found))
    message += ": " + (_("all of them connect.") if not failing else
                       _("%(names)s failed.", names=", ".join(failing)))
    if paused:
        message += " " + ngettext("%(num)s under maintenance was not tested.",
                                  "%(num)s under maintenance were not tested.", len(paused))
    if wants_json():
        return jsonify(ok=not failing, message=message)
    flash(message, "error" if failing else "ok")
    return redirect(url_for("locations.index"))


@bp.route("/<uid>/test", methods=["POST"])
@admin_required
def test(uid: str):
    return _test(uid)


@bp.route("/address", methods=["POST"])
@admin_required
def address_draft():
    """La dirección como queda con lo escrito (la pestaña Conexión la pide mientras se escribe, admin/locations.js):
    sin secretos y sin conectarse. JSON ``{address}``."""
    return jsonify(address=core.address_of_form(request.form))


@bp.route("/test-draft", methods=["POST"])
@admin_required
def test_draft():
    """«Probar» del formulario: prueba lo escrito sin guardar nada (los secretos vacíos, los guardados). No se apunta
    como «última prueba» (no es la ubicación guardada); se audita como ``location_tested`` con ``draft``. JSON para
    static/js/admin/location-form.js, que solo activa «Guardar» cuando esto pasa con lo que hay escrito."""
    original_uid = request.form.get("original_uid") or None
    stored = core.find(_locations(), original_uid) if original_uid else None
    if original_uid and stored is None:
        abort(404)
    if entity_lock("locations", stored):
        loc = stored                    # fijada en config.json o el entorno: no se cambia desde aquí, se prueba esa
    else:
        try:
            loc = core.from_form(request.form, stored)
        except core.LocationError as exc:
            return jsonify(ok=False, message=exc.message)
    result = core.test(settings(), loc, draft=loc is not stored)
    audit_event("location_tested", loc.get("label") or None, _tested(result["error"], draft=True))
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
        flash(_("The changes were not saved: %(error)s", error=error.message), "error")
        return redirect(url_for("locations.edit", uid=uid))
    audit_event("location_deleted", _shown(loc), detail_of(where=core.describe(loc)))
    flash(_("Storage location «%(label)s» deleted. Its files are still there.", label=loc["label"]), "ok")
    return redirect(url_for("locations.index"))


# --------------------------------------------------------------------------- explorar (core/locations/explorer)

def _explore_rel(raw: str) -> str:
    try:
        return backends.clean_rel(raw or "")
    except PathError:
        abort(404)


def row_id(rel: str) -> str:
    """El id de una fila del explorador (lo renuevan «Medir» y «Medir todo» sin recargar)."""
    return "ex-" + sha256_hex(rel)[:12]


def _crumbs(loc: dict, rel: str) -> list[tuple[str, str]]:
    parts = rel.split("/") if rel else []
    return [(loc.get("label") or loc["uid"], "")] + [(part, "/".join(parts[:i + 1])) for i, part in enumerate(parts)]


def _explore(loc: dict, rel: str) -> dict:
    """Lo que hay en la ubicación: en la raíz, agrupado por para qué es (compartidas, personales, copias, sin usar);
    dentro de una carpeta, una tabla. Solo para ver; las personales, solo nombre y tamaño; borrar, solo lo que no usa
    nadie (``POST /jobs`` orphan_delete). Se conecta (es lo que se pide) y lo audita. En la raíz, sus cifras: lo de
    StorageWeb, las copias y lo que no usa nadie; cada carpeta medida, con su barra (``bar``: de la más grande)."""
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
        row["modified_at"] = iso_from_ts(row["mtime"]) if row["mtime"] else None
    if data:
        audit_event("location_browsed", _shown(loc), detail_of(path=rel or "/"))
    folders = [r for r in rows if r["is_dir"]]
    orphans = [r for r in folders if r["purpose"]["deletable"]]
    figures = explorer.figures(rows, homes, data["map"].people) if data and not rel else None
    largest = max((r["size"]["used"] for r in rows + homes if r["size"] and r["is_dir"]), default=0)
    for row in rows + homes:
        row["bar"] = round(row["size"]["used"] * 100 / largest) if largest and row["size"] and row["is_dir"] else None
    return {"rel": rel, "rows": rows, "error": error, "figures": figures, "orphans": len(orphans),
            "groups": explorer.grouped(rows, homes) if not rel else None,
            "home_base": data["map"].home_base if data else None, "crumbs": _crumbs(loc, rel),
            "where": core.describe(loc, rel), "unmeasured": [r["rel"] for r in folders + homes if r["size"] is None]}


@bp.route("/<uid>/explore")
@admin_required
def explore(uid: str):
    """La ficha con su pestaña Explorar abierta y el explorador dentro (``?path=``: una carpeta). La pestaña lo pide al
    abrirla (``data-tab-load``); se conecta solo entonces."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    return _render(loc, uid, explore_rel=_explore_rel(request.args.get("path", "")))


@bp.route("/<uid>/explore/measure", methods=["POST"])
@admin_required
def explore_measure(uid: str):
    """«Medir» una carpeta (``path``) o las de la carpeta abierta que aún no tienen tamaño (``paths``; acotado: lo que no
    dé tiempo, en otra vuelta). Sin recargar: un aviso y se renueva el explorador."""
    loc = core.find(_locations(), uid)
    if loc is None:
        abort(404)
    # Una (``path``) o varias: las de la carpeta abierta sin medir (``paths``, una por línea: «Medir todo»)
    asked = [*request.form.getlist("path"), *request.form.get("paths", "").splitlines()]
    rels = [_explore_rel(r) for r in asked if r.strip()]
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
    flash(message, "ok" if ok else "error")
    return redirect(url_for("locations.explore", uid=uid, path=request.form.get("path", ""), _anchor="loc-explore"))


@bp.route("/<uid>/explore/delete", methods=["POST"])
@admin_required
def explore_delete(uid: str):
    """Sin JavaScript: borrar una carpeta que no usa nadie (con JavaScript va por ``POST /jobs``, con su barra)."""
    from .jobs import start_orphan_delete  # noqa: PLC0415
    from ...core import jobs  # noqa: PLC0415
    rel = request.form.get("path", "")
    try:
        start_orphan_delete(uid, rel, request.form.get("confirm", ""))
        flash(_("Deleting «%(name)s» in the background.", name=rel.rsplit("/", 1)[-1]), "info")
    except jobs.JobError as exc:
        flash(exc.message, "error")
    return redirect(url_for("locations.explore", uid=uid, path=request.form.get("parent_path", ""), _anchor="loc-explore"))


@search.provider("location", _l("Storage locations"), order=40)
def _search_locations(terms, conn, cfg):
    return [search.item("location", loc["label"], core.describe(loc), url_for("locations.edit", uid=loc["uid"]),
                        icon="folder")
            for loc in cfg["storage"]["locations"]
            if search.matches(terms, loc["label"], loc.get("description", ""), loc["type"], core.describe(loc))]


# --------------------------------------------------------------------------- ⓘ de cada campo del formulario

def _common_labels() -> dict:
    return {"label": _("Label"), "description": _("Description"), "quota_exempt": _("Does not count for the quota"),
            "search_mode": _("What the search looks at"),
            "windows_server": _("The server is Windows"), "low_space_percent": _("Warn when the free space is below")}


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

    kind, field, uid = request.args.get("type", ""), request.args.get("field", ""), request.args.get("uid", "")
    schema = schema_of(kind)
    if schema is None:
        abort(404)
    common = _common_labels()
    opt = next((o for o in schema.options if o.name == field), None)
    if opt is None and field not in common:
        abort(404)
    loc = (core.find(_locations(), uid) if uid else None) or core.blank(kind)
    blank = core.blank(kind)
    secret = bool(opt and opt.secret)
    if opt is not None:
        label, doc, help_ = str(opt.label), opt.doc, str(opt.help or "")
    else:
        info = fields.field(f"storage.locations[].{field}")
        label, doc, help_ = str(common[field]), (info.doc if info else ""), ""
    value, default = loc.get(field), blank.get(field)
    # La ubicación entera, como iría en config.json: lo que tiene valor (los secretos, cifrados; los vacíos, fuera)
    keep = ["uid", "label", "description", "type", *(o.name for o in schema.options), "quota_exempt",
            "search_mode", "low_space_percent"]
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
        "admin/settings/_field_info.html", field=f"storage.locations[].{field}", label=label,
        doc=Markup(markdown.render(doc + (f"\n\n{help_}" if help_ and help_ not in doc else "")).html) if doc else "",
        tip=_("A location is set whole in config.json or the environment (all its options together, in "
              "storage.locations), not option by option; this one, with the values it has now."),
        now=(_("saved") if value else _("empty")) if secret else fields.display(field, value),
        default=fields.display(field, default) if default not in (None, "") or isinstance(default, bool) else "",
        default_form="" if secret or default is None else str(default),
        shape=None, origin=origin, env_var=env_name("storage.locations") if origin == "env" else "",
        config_file=str(runtime().config_path), kind=kind_text,
        where=f"{zone.label} → {page.label}" if page and zone else "", tabs=tabs, secret=secret,
        aliases=[], long_name=env_name("storage.locations"), reference=REFERENCE)
