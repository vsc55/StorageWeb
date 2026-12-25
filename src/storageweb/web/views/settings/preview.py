"""Sistema → Vista previa (la sección ``preview``): *Ahora* (solo datos: ``core/preview/page``), los ajustes de *Visor*,
*Qué archivos*, *Miniaturas* y *Diagramas y colores* (el formulario de ``system_forms._preview``), «¿Se abre este
archivo?» con las listas escritas (sin guardar ni recargar) y la tarea de las miniaturas con «Ejecutar ahora»."""
from __future__ import annotations

from pathlib import Path

from flask import current_app, jsonify, request

from ....core import diagnostics, periods
from ....core.preview import page as preview_page
from ....core.preview import MEDIA_SETTINGS, thumbnails
from ...context import boot_config, get_db
from ...forms import remembered, split_list
from ...guards import admin_required
from . import bp

# ¿Se abre este archivo?: cuántos nombres a la vez como mucho
MAX_TEST_NAMES = 20


def context(cfg: dict) -> dict:
    """Lo de la página: *Ahora* del periodo elegido (24 h, 7 días, 30 días o todo: core/periods, recordado), las
    miniaturas (Pillow, la caché frente a su límite, los formatos, la tarea) y la banda."""
    conn = get_db()
    period = remembered("period", "preview_period", list(periods.PERIODS), periods.DEFAULT_PERIOD)
    pv = cfg["preview"]
    usage = thumbnails.usage(boot_config()["data_dir"])
    limit = int(pv.get("thumbnail_cache_mb") or 0) * 1024 * 1024
    thumbs = {"available": thumbnails.available(), "version": thumbnails.pillow_version(), "count": usage["count"],
              "size": usage["size"], "limit": limit,
              "percent": min(100, round(usage["size"] * 100 / limit)) if limit else 0,
              "formats": sorted({fmt.lower() for fmt in thumbnails.formats()}), "task": preview_page.thumb_task(conn)}
    # Unos formatos de ejemplo, los de siempre primero (la lista entera, en ⓘ y en Sistema → Información)
    usual = [f for f in ("jpg", "png", "gif", "webp") if f in thumbs["formats"]]
    rest = [f for f in thumbs["formats"] if f not in usual and f != "jpeg"]
    thumbs["formats_short"] = ", ".join(usual or rest[:4]) + ("…" if rest else "")
    found = preview_page.overview(conn, cfg, period)
    # La banda: naranja si las miniaturas están encendidas sin Pillow (no se hace ninguna)
    band = {"tone": "warn" if pv["thumbnails"] and not thumbs["available"] else ("ok" if pv["enabled"] else "off"),
            # Los tipos de medios que abre (imágenes, PDF, vídeo, audio), cada uno con su ajuste preview.*, en minúsculas
            # dentro de la frase (menos la sigla)
            "media": [str(label) if label.isupper() else str(label).lower()
                      for label in (str(preview_page.KIND_LABELS[kind]) for kind, setting in MEDIA_SETTINGS.items()
                                    if pv.get(setting))]}
    return {"pv_now": found, "pv_thumbs": thumbs, "pv_band": band, "period_labels": periods.PERIOD_LABELS,
            "kind_labels": preview_page.KIND_LABELS, "kind_series": preview_page.KIND_SERIES,
            "kind_names": {k: str(v) for k, v in preview_page.KIND_LABELS.items()},
            "pv_media": preview_page.media(pv, found["by_kind"]),
            "pv_probe": preview_page.probe_examples(pv, found["unviewable"]),
            # Las versiones de Mermaid y highlight.js que van con StorageWeb (static/vendor/vendor.json)
            "pv_libs": diagnostics.vendored_versions(Path(current_app.static_folder) / "vendor"),
            # Lo de siempre de la página (la pestaña Miniaturas lo usaba así)
            "thumbnails_available": thumbs["available"], "pillow_version": thumbs["version"], "thumbnail_usage": usage}


@bp.route("/preview/check", methods=["POST"])
@admin_required
def preview_check():
    """*¿Se abre este archivo?*: con lo escrito en la página (``preview_enabled``, ``preview_extensions``, ``preview_blocked_extensions`` y los
    tipos de medios, aunque no estén guardados), qué pasa con cada nombre (``name``). JSON ``{results}``."""
    form = request.form
    options = {"enabled": form.get("preview_enabled") == "1",
               "extensions": [x.lstrip(".").lower() for x in split_list(form.get("preview_extensions", ""))],
               "blocked_extensions": [x.lstrip(".").lower() for x in split_list(form.get("preview_blocked_extensions", ""))],
               **{key: form.get(f"preview_{key}") == "1" for key in ("images", "pdf", "video", "audio")}}
    names = [n[:300] for n in form.getlist("name")][:MAX_TEST_NAMES]
    return jsonify(results=preview_page.test_names(options, names))
