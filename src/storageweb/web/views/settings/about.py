"""*Sistema → Información*: versión, proceso, máquina, base de datos, carpetas y componentes (``core/diagnostics``), y
el mismo contenido como informe para adjuntar a una incidencia (texto o JSON)."""
from __future__ import annotations

import json
from pathlib import Path

from flask import current_app, request
from ...downloads import attachment

from ....core import diagnostics, server_id
from ....i18n import _, format_duration, ngettext
from ....settings import fields
from ...context import boot_config, get_db, network_diagnosis, settings
from ...guards import admin_required, audit_event
from . import bp
from ....clock import file_stamp, now_iso
from ....core.audit.details import detail_of

FORMATS = {"txt": ("text/plain; charset=utf-8", "txt"), "json": ("application/json", "json")}


def collect() -> dict:
    """Todo lo de la página, de una vez (la página y el informe son lo mismo)."""
    boot, cfg = boot_config(), settings()
    net = network_diagnosis(cfg)
    return {
        "generated": now_iso(),
        "system": {**diagnostics.system(debug=current_app.debug, threads=boot["server"]["threads"]),
                   # El identificador de este servidor (core/server_id.py) y de dónde sale
                   "server_id": current_app.config.get("SW_SERVER_ID", ""), "server_id_origin": server_id.origin(boot)},
        "database": diagnostics.database(get_db(), boot["database"]),
        "folders": diagnostics.data_folders(boot, cfg),
        "components": diagnostics.components(),
        # Las bibliotecas de JavaScript copiadas (Mermaid, highlight.js), con el nombre del ajuste que las usa
        "javascript": [{**lib, "feature": str(fields.label(lib["field"])) if lib["field"] else ""}
                       for lib in diagnostics.vendored(Path(current_app.static_folder) / "vendor")],
        "network": {"scheme": net["seen"]["scheme"], "host": net["seen"]["host"], "client_ip": net["seen"]["client_ip"],
                    "public_url": cfg["network"].get("public_url", ""),
                    "behind_proxy": boot["server"]["behind_proxy"],
                    "problems": [text for tone, text in net["notices"] if tone in ("warn", "bad")]},
    }


def folder_state(row: dict) -> str:
    """``ok`` (existe y se puede escribir), ``later`` (se crea al hacer falta) o ``bad`` (falta o es de solo lectura)."""
    if row["exists"]:
        return "ok" if row["writable"] else "bad"
    return "later" if row["on_demand"] else "bad"


def tab_states(diag: dict, origin_rows: list[dict]) -> dict:
    """Cada pestaña de la página con su estado (``ok``, ``warn``, ``bad`` o ``info``: lo pinta el punto de la pestaña)
    y un resumen de una línea, para ver qué mirar sin abrirlas."""
    sy, db, comp, net = diag["system"], diag["database"], diag["components"], diag["network"]
    folders = [folder_state(f) for f in diag["folders"]]
    bad_folders = folders.count("bad")
    js_bad = sum(1 for lib in diag["javascript"] if lib["state"] != "ok")
    optional_missing = sum(1 for r in comp["optional"] if not r["installed"])
    problems = len(net["problems"])
    by_origin = {key: sum(1 for r in origin_rows if r["origin"] == key) for key in ("web", "file", "env")}
    if comp["missing"] or js_bad:
        components = ("bad", ngettext("%(num)s missing", "%(num)s missing", comp["missing"] + js_bad))
    elif comp["stale"]:
        components = ("warn", _("Install it again"))
    elif optional_missing:
        components = ("ok", ngettext("%(num)s optional not installed", "%(num)s optional not installed", optional_missing))
    else:
        components = ("ok", _("All installed"))
    if db["schema_version"] != db["latest_migration"]:
        database = ("bad", _("Schema %(have)s, expects %(want)s", have=db["schema_version"],
                             want=db["latest_migration"]))
    elif db["network_disk"]:
        database = ("bad", _("On a network disk"))
    else:
        database = ("ok", _("Schema up to date"))
    return {
        "install": ("ok", _("%(version)s · %(time)s running", version=sy["version"],
                            time=format_duration(sy["uptime_seconds"]))),
        "server": ("ok", " · ".join(x for x in (sy["os"], ngettext("%(num)s processor", "%(num)s processors", sy["cpus"])
                                                if sy["cpus"] else "") if x)),
        "database": database,
        "folders": (("bad", ngettext("%(num)s with problems", "%(num)s with problems", bad_folders)) if bad_folders
                    else ("ok", _("%(ok)s of %(total)s fine", ok=len(folders), total=len(folders)))),
        "network": (("warn", ngettext("%(num)s problem", "%(num)s problems", problems)) if problems
                    else ("ok", _("No problems"))),
        "components": components,
        "startup": ("info", Path(boot_config()["_config_path"]).name if boot_config().get("_config_path") else _("No config.json")),
        "origin": ("info", ngettext("%(num)s value changed", "%(num)s values changed", len(origin_rows))
                   if origin_rows else _("Everything at its default value")),
        "_counts": {"folders": {k: folders.count(k) for k in ("ok", "later", "bad")}, "origins": by_origin,
                    "optional_missing": optional_missing},
    }


def context(origin_rows: list[dict]) -> dict:
    diag = collect()
    tabs = tab_states(diag, origin_rows)
    return {"diag": diag, "counts": tabs.pop("_counts"), "tabs": tabs}


@bp.route("/about/export")
@admin_required
def system_report():
    """El informe para adjuntar a una incidencia: lo mismo que enseña la página, en texto o JSON. Sin secretos."""
    fmt = request.args.get("format", "txt")
    mimetype, ext = FORMATS.get(fmt, FORMATS["txt"])
    data = collect()
    body = json.dumps(data, indent=2, ensure_ascii=False) if ext == "json" else diagnostics.as_text(data)
    audit_event("system_report_downloaded", None, detail_of(format=ext))
    stamp = file_stamp()
    return attachment(body, mimetype, f"storageweb-informe-{stamp}.{ext}")
