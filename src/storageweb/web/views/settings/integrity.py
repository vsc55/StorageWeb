"""Seguridad → Integridad (diseños I1 + I4 + Ahora + I5): lo que la página enseña además de sus campos —las cifras,
la tarea, lo que hay que revisar, el aviso de cambio masivo y la evolución— y sus acciones: «Es correcto» (uno, o
todos los de una carpeta), poner una carpeta en cuarentena y poner en solo lectura la de un cambio masivo. Los campos los lee
``security_forms._integrity``. Las acciones responden sin recargar (``action_done``)."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date, timedelta

from flask import g, request, url_for

from .... import changes
from ....clock import iso_ago, utcnow
from ....core import audit, backends, integrity, maintenance, named, people, periods, storage, vias
from ....core.audit.details import detail_of, split_target, value_of
from ....core.finder import index as finder_index
from ....core.finder import integrity as finder_integrity
from ....core.locations import modes as location_modes
from ....core.safe_paths import PathError
from ....i18n import _, duration_since, format_date, format_number, format_size, ngettext
from ....text import natural_key
from ...context import get_db, settings
from ... import live
from ...guards import admin_required, audit_event, client_ip
from . import bp
from .common import action_done, save_partial

STATES = ("open", "closed", "")
PERIODS = ("7d", "30d", "all")            # día a día: sin 24 horas; todo = lo que se guarda (integrity.activity_keep_days)
# La lista (con la columna Gravedad), agrupada por tipo (de lo más grave a lo menos) o por carpetas (diseño C2: el árbol
# de las que tienen algo y los archivos de la elegida, como el explorador)
VIEWS = ("list", "groups", "folders")
# Cada tipo, su icono (y su color, por la clase is-<tipo> de la ficha: css/admin/10-settings-finder.css)
KIND_ICONS = {"mass": "alert", "mismatch": "file-broken", "modified": "rename", "created": "plus", "review": "eye",
              "removed": "delete"}


def _tone_labels() -> dict[str, str]:
    return {"bad": _("Serious"), "warn": _("Review"), "info": _("Info")}


def _size(value) -> str:
    return format_size(int(value)) if value not in (None, "") else "—"


def _when(iso: str | None) -> str:
    from ....i18n import format_datetime  # noqa: PLC0415
    return format_datetime(iso) if iso else ""


def _lower_first(text) -> str:
    """«Cada día» dentro de una frase: «se ejecuta cada día»."""
    text = str(text)
    return text[:1].lower() + text[1:]


def _rows(state: str, kind: str, root_key: str, limit: int, offset: int) -> list[dict]:
    return [_row(item) for item in integrity.page(get_db(), state=state, kind=kind, root_key=root_key, limit=limit, offset=offset)]


def _row(item: dict) -> dict:
    """Un caso listo para la plantilla: su tipo (nombre, icono, gravedad), dónde está, qué cambió y cuándo."""
    folder = item["rel"].rsplit("/", 1)[0] if "/" in item["rel"] else ""
    what = ""
    if item["kind"] == "modified":
        what = _("%(before)s → %(after)s · outside StorageWeb", before=_size(item["before_size"]),
                 after=_size(item["after_size"]))
    elif item["kind"] == "created":
        what = _("New · %(size)s · outside StorageWeb", size=_size(item["after_size"]))
    elif item["kind"] == "removed":
        what = _("Gone · it had %(size)s · outside StorageWeb", size=_size(item["before_size"]))
    elif item["kind"] == "mismatch":
        what = _("Same size and date, different content")
    elif item["kind"] == "review":
        what = _("Put in quarantine by %(name)s · %(size)s", name=item["detail"] or "?", size=_size(item["before_size"]))
    tone = integrity.KIND_TONES.get(item["kind"], "info")
    size = item["after_size"] if item["after_size"] is not None else item["before_size"]
    return {**item, "kind_label": str(integrity.KIND_SHORT_LABELS.get(item["kind"], item["kind"])),
            "size_text": _size(size) if size is not None else "",
            "icon": KIND_ICONS.get(item["kind"], "alert"), "tone": tone,
            "tone_label": _tone_labels()[tone],
            "name": item["rel"].rsplit("/", 1)[-1] if item["rel"] else item["root_label"],
            "where": "" if item["kind"] == "mass" else item["root_label"] + (f" / {folder.replace('/', ' / ')}" if folder else ""),
            "seen_text": _when(item["seen_at"]), "what": what,
            "before": _("Checked fine on %(when)s", when=_when(item["before_verified_at"])) if item["before_verified_at"] else "",
            "count_text": format_number(item["count"]) if item["count"] else ""}


def _linker(state: str, kind: str, root_key: str, view: str):
    """La dirección de esta pestaña cambiando solo lo que se pide (``state``, ``kind``, ``root_key``, ``view``)."""
    from flask import url_for  # noqa: PLC0415

    def link(**over) -> str:
        args = {"state": state or "all", "kind": kind or None, "root_key": root_key or None, "view": view}
        args.update(over)
        return url_for("settings.page", page_key="integrity", **args)
    return link


def _legend(conn, state: str, kind: str, root_key: str, open_counts: dict[str, int]) -> list[dict]:
    """La fila de fichas de arriba (diseño T1): cada tipo con su color y cuántos hay (de la carpeta del filtro);
    es la leyenda y a la vez el filtro por tipo (la elegida, otra vez = todos)."""
    if state == "open" and not root_key:
        counts = open_counts                                 # (los que ya se contaron)
    elif state:
        counts = integrity.counts_by_kind(conn, state, root_key)
    else:
        counts = {}
        for each in ("open", "closed"):
            for key, n in integrity.counts_by_kind(conn, each, root_key).items():
                counts[key] = counts.get(key, 0) + n
    return [{"kind": key, "label": str(integrity.KIND_SHORT_LABELS[key]), "icon": KIND_ICONS[key], "count": counts.get(key, 0),
             "active": key == kind, "next": "" if key == kind else key}
            for key in integrity.KIND_LABELS if counts.get(key) or key == kind]


def _groups(rows: list[dict]) -> list[dict]:
    """La vista «Por tipo» (diseño T3): un grupo por tipo, de lo más grave a lo menos, con lo que significa."""
    out = []
    for key in integrity.KIND_LABELS:
        mine = [r for r in rows if r["kind"] == key]
        if mine:
            out.append({"kind": key, "label": str(integrity.KIND_SHORT_LABELS[key]), "icon": KIND_ICONS[key], "rows": mine,
                        "meaning": str(integrity.KIND_HINTS[key]), "open": sum(1 for r in mine if r["state"] == "open")})
    return out


def _place_label(root_key: str, label: str) -> str:
    """Cómo se llama una carpeta de StorageWeb en la página (las personales, todas «home», por su dueño)."""
    return _("Personal folder of %(name)s", name=label) if root_key == storage.HOME else label


def _folders(conn, state: str, kind: str, root_key: str, link) -> dict:
    """La vista *Carpetas* (diseño C2, como el explorador): a la izquierda el árbol de las carpetas que tienen algo (cada
    una con lo de dentro, sumando sus subcarpetas; abierto el camino hasta la elegida), a la derecha los archivos de la
    elegida, con «Aceptar esta carpeta» y la de arriba. Se elige con ``place`` (el sitio, por una huella corta: la ruta del
    servidor no va en la dirección) y ``path`` (la carpeta); si ya no tiene nada (se aceptó), la de arriba que tenga."""
    places: dict[str, dict] = {}
    for case in integrity.case_paths(conn, state, kind, root_key):
        place = places.get(case["place"])
        if place is None:
            place = places[case["place"]] = {"place": case["place"], "nodes": {},
                                             "key": hashlib.sha256(case["place"].encode()).hexdigest()[:12],
                                             "label": _place_label(case["root_key"], case["root_label"])}
        nodes = place["nodes"]
        folder = backends.parent_rel(case["rel"])
        nodes.setdefault(folder, {"total": 0, "direct": 0, "children": set()})["direct"] += 1
        path = folder
        while True:
            nodes.setdefault(path, {"total": 0, "direct": 0, "children": set()})["total"] += 1
            if not path:
                break
            parent = backends.parent_rel(path)
            nodes.setdefault(parent, {"total": 0, "direct": 0, "children": set()})["children"].add(path)
            path = parent
    if not places:
        return {}
    ordered = sorted(places.values(), key=lambda p: natural_key(p["label"]))     # «arch14» antes que «arch136»
    current = next((p for p in ordered if p["key"] == request.args.get("place", "")), ordered[0])
    chosen = request.args.get("path", "")
    while chosen and chosen not in current["nodes"]:
        chosen = backends.parent_rel(chosen)

    def url(place: dict, rel: str) -> str:
        return link(view="folders", place=place["key"], path=rel or None)

    def tree(place: dict, rel: str, name: str) -> dict:
        node = place["nodes"][rel]
        kids = sorted(node["children"], key=lambda r: natural_key(r.rsplit("/", 1)[-1]))
        on_path = place is current and (not rel or chosen == rel or chosen.startswith(rel + "/"))
        return {"name": name, "url": url(place, rel), "total": format_number(node["total"]),
                "selected": place is current and rel == chosen, "has_children": bool(kids), "open": on_path and bool(kids),
                "children": [tree(place, kid, kid.rsplit("/", 1)[-1]) for kid in kids] if on_path else []}

    nodes = current["nodes"]
    node = nodes[chosen]
    crumbs, walked = [{"name": current["label"], "url": url(current, "")}], ""
    for part in [x for x in chosen.split("/") if x]:
        walked = f"{walked}/{part}" if walked else part
        crumbs.append({"name": part, "url": url(current, walked)})
    parent = None
    if chosen:
        up = backends.parent_rel(chosen)
        parent = {"path": up, "name": up.rsplit("/", 1)[-1] if up else current["label"],
                  "total_text": format_number(nodes[up]["total"])}
    return {"tree": [tree(place, "", place["label"]) for place in ordered], "crumbs": crumbs,
            "place": current["place"], "path": chosen, "total_text": format_number(node["total"]),
            "inside": node["total"] - node["direct"], "inside_text": format_number(node["total"] - node["direct"]),
            "parent": parent,
            "files": sorted((_row(item) for item in integrity.in_folder(conn, current["place"], chosen, state, kind, root_key)),
                            key=lambda e: natural_key(e["name"]))}


# «Lo último» (diseño V6): las acciones de Integridad que se cuentan, su icono y su tono
LATEST_TONES = {"integrity_mass_changed": ("alert", "bad"), "integrity_blocked": ("lock", "bad"),
                "integrity_mismatch": ("file-broken", "bad"), "integrity_accepted": ("check", "ok"),
                "integrity_restored": ("check", "ok"), "integrity_gone": ("delete", "info"),
                "integrity_quarantined": ("eye", "info"),
                "integrity_refused": ("ban", "warn"), "integrity_set_read_only": ("lock", "warn"),
                "integrity_downloaded": ("download", "warn")}
LATEST_SHOWN = 8
RUN_GAP_MINUTES = 15        # los mismos (acción y persona) seguidos en este rato, en una línea: «jpastor aceptó 520 casos»


def _via(detail: str) -> str:
    """Por dónde fue un intento denegado (``via=`` en el detalle de ``integrity_refused``; sin ella, un trabajo)."""
    via = vias.in_detail(detail)
    return str(vias.VIA_LABELS[via]) if via in vias.VIA_LABELS else _("tasks")


def _latest_text(action: str, n: int, row, labels: dict[str, str]) -> str:
    """Lo que pasó, en una frase (``count``: cuántos iguales seguidos; ``labels``: el nombre visible de cada carpeta)."""
    address, rel = split_target(row["target"] or "")
    label = labels.get(address, address)
    name = rel.rsplit("/", 1)[-1] or label
    who = row["username"] if row["username"] not in (None, "", "system") else _("someone")
    if action == "integrity_mass_changed":
        files = value_of(row["detail"], "count")
        return _("Possible mass change in «%(name)s»: %(num)s files", name=label, num=files)
    if action == "integrity_blocked":
        return (_("%(file)s went into quarantine", file=name) if n == 1 else
                ngettext("%(num)s file went into quarantine", "%(num)s files went into quarantine", n))
    if action == "integrity_mismatch":
        return (_("%(file)s no longer matches its fingerprint", file=name) if n == 1 else
                ngettext("%(num)s file no longer matches its fingerprint", "%(num)s files no longer match their fingerprint", n))
    if action == "integrity_accepted":
        return (_("%(name)s accepted %(file)s", name=who, file=name) if n == 1 else
                ngettext("%(name)s accepted %(num)s case", "%(name)s accepted %(num)s cases", n, name=who))
    if action == "integrity_restored":
        return (_("%(file)s went back to how it was: released by itself", file=name) if n == 1 else
                ngettext("%(num)s file went back to how it was: released by itself",
                         "%(num)s files went back to how they were: released by themselves", n))
    if action == "integrity_gone":
        return (_("%(file)s is no longer there: its case was closed", file=name) if n == 1 else
                ngettext("%(num)s file is no longer there: its case was closed",
                         "%(num)s files are no longer there: their cases were closed", n))
    if action == "integrity_quarantined":
        files = value_of(row["detail"], "count")
        return _("%(name)s put %(folder)s in quarantine (%(num)s files)", name=who, folder=rel or label, num=files)
    if action == "integrity_refused":
        return (_("%(name)s tried to use %(file)s in quarantine (%(via)s)", name=who, file=name, via=_via(row["detail"]))
                if n == 1 else ngettext("%(num)s attempt to use files in quarantine (%(name)s)",
                                        "%(num)s attempts to use files in quarantine (%(name)s)", n, name=who))
    if action == "integrity_set_read_only":
        return _("%(name)s set «%(folder)s» to read only", name=who, folder=label)
    return _("%(name)s downloaded %(file)s to analyze it", name=who, file=name)


def _latest(conn, labels: dict[str, str]) -> list[dict]:
    """Lo último que ha pasado en Integridad (diseño V6), de la auditoría: una línea por suceso, juntando los iguales
    seguidos (la misma acción y persona en :data:`RUN_GAP_MINUTES`)."""
    from datetime import datetime  # noqa: PLC0415
    groups: list[dict] = []
    for row in audit.recent_of(conn, LATEST_TONES, 400):
        last = groups[-1] if groups else None
        if (last is not None and last["action"] == row["action"] and last["username"] == row["username"]
                and (datetime.fromisoformat(last["at"]) - datetime.fromisoformat(row["at"])).total_seconds()
                <= RUN_GAP_MINUTES * 60 and row["action"] not in ("integrity_mass_changed", "integrity_quarantined")):
            last["count"] += 1
            continue
        if len(groups) == LATEST_SHOWN:
            break
        groups.append({"action": row["action"], "username": row["username"], "at": row["at"], "row": row, "count": 1})
    out = []
    for g in groups:
        icon, tone = LATEST_TONES.get(g["action"], ("info", "info"))
        out.append({"icon": icon, "tone": tone, "at_text": _when(g["at"]),
                    "text": _latest_text(g["action"], g["count"], g["row"], labels)})
    return out


def _watch(conn, cfg: dict, stats: dict, counts: dict, open_total: int, cycle_days: int) -> dict:
    """Las cifras de la pestaña Ahora (diseño V1): ahora (cuarentena, por revisar y su antigüedad, intentos
    bloqueados por vía, no coinciden), cobertura (vigilados, con huella, comprobado y lo más antiguo, fuera de
    StorageWeb) y la línea de lo hecho (liberados, avisos masivos)."""
    week, month = iso_ago(days=7), iso_ago(days=30)
    got = integrity.watch_figures(conn, week, month)
    by_via: dict[str, int] = {}
    for detail, n in audit.count_by_detail_since(conn, "integrity_refused", week):
        by_via[_via(detail)] = by_via.get(_via(detail), 0) + n
    refused = sum(by_via.values())
    hashed = int(stats["total"] * 100 / stats["files"]) if stats.get("files") else 0
    return {
        "blocked": format_number(got["blocked_count"]),
        "pending": format_number(open_total),
        "oldest": _("the oldest, %(time)s ago",
                    time=duration_since(got["oldest_at"])) if got["oldest_at"] else _("nothing pending"),
        "refused": format_number(refused),
        "refused_vias": " · ".join(f"{via} {format_number(n)}" for via, n in sorted(by_via.items(), key=lambda v: -v[1])),
        "mismatch": format_number(counts.get("mismatch", 0)),
        "hashed": hashed, "hashed_text": _("%(num)s of %(total)s: they can be verified", num=format_number(stats["total"]),
                                           total=format_number(stats["files"])),
        "checked_text": (_("full round every %(num)s days · the oldest, %(when)s", num=cycle_days,
                           when=format_date(stats["oldest_at"], "short")) if stats.get("oldest_at")
                         else _("full round every %(num)s days", num=cycle_days)),
        "released": format_number(got["released_by_hand"] + got["released_alone"]),
        "released_by_hand": format_number(got["released_by_hand"]), "released_alone": format_number(got["released_alone"]),
        "masses": format_number(got["masses"]),
        "last_mass": (_("the last one, %(time)s ago in «%(name)s»", time=duration_since(got["last_mass"]),
                        name=got["last_mass_label"]) if got["last_mass"] else ""),
        # El nombre visible de cada carpeta compartida (en la auditoría va su nombre interno)
        "latest": _latest(conn, {s["address"]: s.get("label") or s["address"] for s in cfg["storage"].get("shares") or []}),
    }


def _evolution(period: str, roots: dict[str, dict]) -> dict:
    """Lo contado por día (cambiado fuera: modificado, creado, borrado; comprobado y lo que no coincidía) y por
    carpeta, para la pestaña Ahora: las barras salen en un SVG (sin estilos en línea: la CSP). ``empty``: nada que
    dibujar (ni cambios ni huellas que no coincidan), aunque se haya comprobado (``verified_count``)."""
    today = utcnow().date()
    days = periods.PERIOD_DAYS.get(period)
    rows = integrity.activity(get_db(), days)
    if days is None:                       # todo: desde el primer día con algo (al menos 30)
        first = min((r["bucket"][:10] for r in rows), default="")
        days = max((today - date.fromisoformat(first)).days + 1 if first else 0, 30)
    day_keys = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    per_day = {d: defaultdict(int) for d in day_keys}
    per_place: dict[str, defaultdict] = defaultdict(lambda: defaultdict(int))
    for row in rows:
        day = row["bucket"][:10]
        if day in per_day:
            per_day[day][row["kind"]] += row["count"]
        per_place[row["place"]][row["kind"]] += row["count"]
    peak = max([sum(per_day[d][w] for w in integrity.OUTSIDE_KINDS) for d in day_keys] + [1])
    width, height, gap = 720, 140, 2
    bar = max(2, (width - gap * len(day_keys)) // len(day_keys))
    bars = []
    for i, day in enumerate(day_keys):
        x, y = i * (bar + gap), height
        stack = []
        for kind in integrity.OUTSIDE_KINDS:
            n = per_day[day][kind]
            if not n:
                continue
            h = max(1, round(n * (height - 10) / peak))
            y -= h
            stack.append({"kind": kind, "y": y, "h": h, "count": n})
        bars.append({"x": x, "w": bar, "date_text": format_date(day), "stack": stack,
                     "total": sum(per_day[day][w] for w in integrity.OUTSIDE_KINDS),
                     "verified": per_day[day]["verified"], "mismatch": per_day[day]["mismatch"]})
    places = []
    for place, counts in per_place.items():
        root = roots.get(place)
        places.append({"label": (root.get("label") or root["address"]) if root else place.split("|", 1)[-1],
                       **{w: counts.get(w, 0) for w in (*integrity.OUTSIDE_KINDS, "verified", "mismatch")}})
    places.sort(key=lambda p: -(p["modified"] + p["created"] + p["removed"]))
    totals = {w: sum(per_day[d][w] for d in day_keys) for w in (*integrity.OUTSIDE_KINDS, "verified", "mismatch")}
    return {"bars": bars, "width": len(day_keys) * (bar + gap), "height": height, "places": places,
            "totals": {k: format_number(v) for k, v in totals.items()}, "peak": format_number(peak),
            "empty": not any(v for k, v in totals.items() if k != "verified"), "verified_count": totals["verified"],
            "first": format_date(day_keys[0]), "last": format_date(day_keys[-1])}


def context(cfg: dict) -> dict:
    """Lo que enseña *Seguridad → Integridad*: las cifras, la tarea, los casos (con ``state``, ``kind``, ``root_key``
    y su página) y su evolución."""
    conn = get_db()
    st = integrity.settings_of(cfg)
    active = integrity.active(cfg)
    roots = finder_index.index_roots(conn, cfg) if active else {}     # (una vez: las cifras y la evolución)
    stats = finder_integrity.stats(conn, cfg, roots) if active else {"files": 0, "total": 0, "done": 0, "percent": 0,
                                                                     "folders": 0}
    state = request.args.get("state", "open")
    state = "" if state == "all" else (state if state in STATES else "open")
    kind = request.args.get("kind", "")
    kind = kind if kind in integrity.KIND_LABELS else ""
    root_key = request.args.get("root_key", "")
    from ...forms import remembered  # noqa: PLC0415
    view = remembered("view", "integrity_view", VIEWS, "list")
    period = remembered("period", "integrity_period", PERIODS, "30d")
    task = maintenance.find_task("integrity_check")
    last = maintenance.history(conn, "integrity_check", 1) if task else []
    from .maintenance import how_often, next_text  # noqa: PLC0415
    counts = integrity.counts_by_kind(conn)                  # los abiertos de cada tipo: de aquí salen los totales
    open_total = sum(counts.values())
    shown = open_total if not (kind or root_key) else integrity.count(conn, state="open", kind=kind, root_key=root_key)
    # Por páginas (Lista y Por tipo), con el paginador común: «Por página» recordado como en las demás listas
    from ...forms import page_of, per_page  # noqa: PLC0415
    size, sizes = per_page("integrity_per_page")
    total = (open_total if state == "open" and not (kind or root_key)
             else integrity.count(conn, state=state, kind=kind, root_key=root_key))
    page, pages = page_of(total, size)
    rows = _rows(state, kind, root_key, size, (page - 1) * size)
    link = _linker(state, kind, root_key, view)
    mass = integrity.page(conn, state="open", kind="mass", limit=3)
    for m in mass:
        info = m.get("info") or {}
        share = named.find(cfg["storage"].get("shares") or [], m["root_key"], "uid")
        m["can_lock"] = bool(share) and not share.get("read_only") and (
            share.get("origin") not in ("file", "env") or bool(share.get("location_uid")))
        m["exts"] = ", ".join(f"{ext} ({format_number(n)})" for ext, n in (info.get("exts") or {}).items())
        m["sample"] = info.get("sample") or []
        m["window"] = f"{(info.get('from') or '')[11:16]}–{(info.get('to') or '')[11:16]}"
        m["count_text"] = format_number(m["count"])
    return {"integrity_page": {
        "active": active, "settings": st,
        "stats": {**stats, "files_text": format_number(stats["files"]), "outside": format_number(
            integrity.outside_since(conn, 7)), "mismatch": format_number(counts.get("mismatch", 0)),
                  "pending": format_number(sum(counts.values()))},
        "task": {"off": not (task and task.hours(cfg)),
                 "often": _lower_first(how_often(task, cfg)) if task else "", "next": next_text(task, cfg, last[0]["finished_at"]
                 if last else None) if task else "",
                 "last": _when(last[0]["finished_at"]) if last else "",
                 # (ya traducidas por maintenance.history; en minúscula, dentro de la frase)
                 "figures": [{"text": f["text"], "label": _lower_first(f["label"])}
                             for f in (last[0]["result"] or {}).get("figures", []) if f["value"]] if last else []},
        "filters": {"state": state, "kind": kind, "root_key": root_key},
        "counts": {"open": format_number(open_total),
                   "shown_text": format_number(shown), "shown_count": shown,
                   "closed": format_number(integrity.count(conn, state="closed"))},
        "rows": rows, "groups": _groups(rows), "view": view,
        "pager": {"page": page, "pages": pages, "total": total, "size": size, "sizes": sizes,
                  "keep": {"state": state or "all", "kind": kind, "root_key": root_key,  "view": view}}, "legend": _legend(conn, state, kind, root_key, counts),
        "link": link, "folders": _folders(conn, state, kind, root_key, link) if view == "folders" else {},
        "roots": [dict(r) for r in integrity.open_roots(conn)],
        "kinds": [(k, str(v)) for k, v in integrity.KIND_LABELS.items()],
        "mass": mass, "evolution": _evolution(period, roots), "period": period, "period_labels": periods.labels(PERIODS), "places": _places(roots),
        "watch": _watch(conn, cfg, stats, counts, open_total, int(st.get("cycle_days") or 30)) if active else {},
    }, "live": live.config([changes.INTEGRITY])}      # se pone al día sola al cambiar un caso (static/js/live.js)


def _places(roots: dict[str, dict]) -> list[dict]:
    """Las carpetas que se pueden poner en cuarentena (las del índice), para el formulario: su sitio (las personales
    se llaman todas ``home``), su nombre y dónde busca *Examinar* (la carpeta de esa persona, o las del administrador)."""
    out = []
    # Los dueños de las personales, de una vez (las cuentas activas: las que index_roots recorre)
    owners = ({u["username"]: u for u in people.list_all(get_db(), enabled=True)}
              if any(r["key"] == storage.HOME for r in roots.values()) else {})
    for place, root in roots.items():
        owner = owners.get(root["label"]) if root["key"] == storage.HOME else None
        label = _("Personal folder of %(name)s", name=root["label"]) if owner is not None else (
            root.get("label") or root["address"])
        out.append({"place": place, "root_key": root["key"], "label": label,        # su clave (el filtro)
                    "browse": url_for("admin.browse", where="root", user_uid=(owner or g.user)["uid"])})
    return sorted(out, key=lambda p: (p["root_key"] == storage.HOME, p["label"].casefold()))


def _done(message: str, ok: bool = True):
    return action_done("integrity", "", message, ok=ok)


@bp.route("/integrity/accept", methods=["POST"])
@admin_required
def integrity_accept():
    """«Es correcto»: un caso (``event_id``), los elegidos (``event_ids``, varios) o, con ``all``, todos los abiertos (de la
    carpeta ``root_key`` y del tipo ``kind`` si se filtran): se cierran y su archivo deja de estar bloqueado; de uno que no
    coincidía, su huella de ahora pasa a ser la buena."""
    conn = get_db()
    if request.form.get("all"):
        ids = integrity.open_ids(conn, root_key=request.form.get("root_key", ""), kind=request.form.get("kind", ""))
    else:
        ids = [int(raw) for raw in (request.form.getlist("event_ids") or [request.form.get("event_id", "")]) if raw.isdigit()]
    return _accept(ids)


def _accept(ids: list[int]):
    """«Es correcto» de esos casos (cada uno con su auditoría); de uno que no coincidía, su huella de ahora pasa a ser
    la buena."""
    conn = get_db()
    closed = integrity.accept(conn, settings(), ids, g.user, ip=client_ip())
    for row in closed:
        if row["kind"] == "mismatch":
            finder_integrity.take_new_hash(conn, row["place"], row["rel"], row["after_hash"])
    conn.commit()
    if not closed:
        return _done(_("There was nothing to accept."), ok=False)
    return _done(ngettext("%(num)d case accepted: released.", "%(num)d cases accepted: released.", len(closed)))


def _folder():
    """El sitio y la carpeta de los formularios «Poner en cuarentena» y «Liberar» (``place``, ``path``): ``(sitio, carpeta
    de StorageWeb, ruta)``, o la respuesta de error."""
    from ...context import settings  # noqa: PLC0415
    cfg, conn = settings(), get_db()
    roots = finder_index.index_roots(conn, cfg) if integrity.active(cfg) else {}
    place = request.form.get("place", "")
    root = roots.get(place)
    if root is None:
        return None, None, None, _done(_("Choose one of the folders of the list."), ok=False)
    try:
        rel = backends.clean_rel(request.form.get("path", "") or "")
    except PathError:
        return None, None, None, _done(_("That path is not valid."), ok=False)
    return place, root, rel, None


@bp.route("/integrity/release", methods=["POST"])
@admin_required
def integrity_release():
    """«Liberar una carpeta»: «Es correcto» de todos los casos abiertos de ``path`` y de lo que tiene dentro (a cualquier
    profundidad) en el sitio ``place``."""
    place, _root, rel, error = _folder()
    if error is not None:
        return error
    return _accept(integrity.open_ids_under(get_db(), place, rel))


@bp.route("/integrity/review", methods=["POST"])
@admin_required
def integrity_review():
    """«Poner una carpeta en cuarentena»: todo lo de ``path`` en el sitio ``place`` (lo que el índice tiene) queda en
    revisión, bloqueado hasta que se acepte."""
    from ...context import settings  # noqa: PLC0415
    place, root, rel, error = _folder()
    if error is not None:
        return error
    added = finder_integrity.review_folder(get_db(), settings(), place, root, rel, g.user, ip=client_ip())
    if not added:
        return _done(_("Nothing to put in quarantine there: it is empty, excluded, already in quarantine or not "
                       "in the index yet (Check now lists it)."), ok=False)
    return _done(ngettext("%(num)d file put in quarantine: blocked until you accept it.",
                          "%(num)d files put in quarantine: blocked until you accept them.", added))


@bp.route("/integrity/read-only", methods=["POST"])
@admin_required
def integrity_read_only():
    """Frenar un cambio masivo: la carpeta compartida afectada, en solo lectura (o, si está en una ubicación fijada
    en config.json, su ubicación). Se deshace en su ficha."""
    from ....settings.layers import CONFIG_ORIGINS  # noqa: PLC0415
    from ...context import settings  # noqa: PLC0415
    from ....core import shares as share_core  # noqa: PLC0415
    cfg = settings()
    event = integrity.get(get_db(), request.form.get("event_id", type=int) or 0)
    if event is None:
        return _done(_("That alert no longer exists."), ok=False)
    share = named.find(cfg["storage"].get("shares") or [], event["root_key"], "uid")
    if share is None:
        return _done(_("Only a shared folder can be set to read only from here."), ok=False)
    if share.get("origin") in CONFIG_ORIGINS:
        if not share.get("location_uid"):
            return _done(_("That folder is set in config.json: change it there."), ok=False)
        location_modes.set_mode(get_db(), cfg, share["location_uid"], location_modes.READ_ONLY,
                                _("Mass change of files (Integrity)"), by=g.user["username"], by_id=g.user["id"])
    else:
        base = {k: v for k, v in share.items() if k != "origin"}
        base["read_only"] = True
        new_list = share_core.put(cfg["storage"]["shares"], share["uid"], base)
        _draft, error = save_partial(lambda: {"storage": {"shares": new_list}}, strict=True)
        if error is not None:
            return _done(error.message, ok=False)
    audit_event("integrity_set_read_only", storage.target_of(settings(), event["root_key"], ""), detail_of(event_id=event["id"]))
    return _done(_("«%(name)s» is now read only: nobody can change anything in it until you undo it.",
                   name=event["root_label"]))
