"""Piezas compartidas por las páginas de ajustes."""
from __future__ import annotations

from urllib.parse import urlsplit

from flask import flash, g, jsonify, redirect, request, url_for

from .... import providers
from ....core import mfa, network, people
from ....i18n import _, _l
from ....settings import ConfigError, merge_overrides, runtime_view
from ....settings.layers import get_path, set_path
from ....text import fold
from ...context import (boot_config, external_url, get_db, invalidate_settings, network_diagnosis, runtime, settings,
                        vscode_link)
from ...forms import (back, checked, choice, page_of, per_page, query_arg, remembered,  # noqa: F401  (las usan los módulos de ajustes)
                      split_list)
from ...guards import wants_json


# Cuánto dura un bloqueo de una dirección o de una cuenta, o el cierre de un servicio (minutos; 0 = hasta quitarlo): los
# botones «Para» de Seguridad → Bloqueos y de Sistema → Mantenimiento → Servicios
BLOCK_FOR = ((60, _l("1 hour")), (1440, _l("1 day")), (10080, _l("1 week")), (0, _l("Always")))


def form_int(name: str, field: str, label: str) -> int:
    """Número del formulario; :class:`ConfigError` (junto al campo ``field``) si no lo es."""
    if name not in request.form and runtime().lock_of(field):
        return 0  # campo bloqueado (desactivado en el formulario): no se guarda
    try:
        return int(request.form.get(name, ""))
    except ValueError as exc:
        raise ConfigError(_("%(field)s must be a number", field=label), field) from exc


def save_partial(partial_builder, strict: bool = False, by: str | None = None) -> tuple[dict | None, ConfigError | None]:
    """Combina lo del formulario con los ajustes efectivos, valida y guarda. Devuelve (vista, error).

    Los campos bloqueados (config.json o entorno) no se guardan. Con ``strict`` (cambios hechos por
    código: logo, Entra ID…) intentar cambiar uno es un error en vez de ignorarse. ``by``: quién lo guarda
    si no es el usuario de la petición (``system`` al entrar con SSO).
    """
    draft = None
    try:
        base = runtime_view(settings())  # lo que había en pantalla: solo se guarda lo que cambia sobre esto
        draft = merge_overrides(base, partial_builder())
        # Lo fijado fuera de la web no llega del formulario (su campo está desactivado): en el borrador, lo de antes
        # (si no, al volver con un error la página lo enseñaría vacío; guardarlo no se guarda nunca). Solo en los
        # formularios: con ``strict`` (la API, cambios por código) intentar cambiar uno tiene que seguir siendo un error
        for field in () if strict else runtime().locked():
            value = get_path(base, field)
            if value is not None:
                set_path(draft, field, value)
        if by is None:
            _own_second_step(base, draft)
        runtime().save(get_db(), draft, by or g.user["username"], strict=strict, base=base)
    except ConfigError as exc:
        return draft, exc
    invalidate_settings()
    return draft, None


def _own_second_step(base: dict, draft: dict) -> None:
    """Hacer obligatoria la verificación en dos pasos para quien la guarda, que no la tiene: primero la suya. Si no,
    su sesión se cerraría al momento (``guards._session_over``) y tendría que configurarla al entrar otra vez."""
    policy = (draft.get("security") or {}).get("mfa_required")
    if g.get("user") is None or policy == (base.get("security") or {}).get("mfa_required"):
        return
    if mfa.required({"security": {"mfa_required": policy}}, g.user) and not mfa.enrolled(get_db(), g.user):
        raise ConfigError(_("Set up your own two-step verification first (My profile → Security): this policy would "
                            "require it of you too."), "security.mfa_required")


def network_context(cfg: dict) -> dict:
    """*Red y HTTPS*: el diagnóstico de esta petición, el estado de cada pestaña y dónde se usa la dirección pública."""
    diagnosis = network_diagnosis(cfg)
    base = external_url("home.index").rsplit("/home", 1)[0]
    # (lo que la usa, su dirección, su icono)
    uses = [(_("Share links"), f"{base}/s/…", "link"),
            (_("Notifications (email, Teams, Telegram)"), external_url("home.index"), "bell"),
            (_("VS Code extension"), vscode_link(), "code")]
    for method in providers.methods():   # la dirección de vuelta de cada inicio de sesión por redirección
        if method.sso and method.enabled(cfg):
            uses.append((_("Return address of %(name)s", name=method.label),
                         external_url("auth.sso_callback", method=method.key), "key"))
    if cfg["metrics"].get("enabled"):
        uses.append((_("Metrics for Prometheus"), external_url("metrics.metrics_page"), "trend"))
    if cfg["security"].get("passkeys_enabled"):
        uses.append((_("Passkeys (their domain)"), urlsplit(base).hostname or "", "lock"))
    config_path = boot_config().get("_config_path") or "config.json"
    return {**diagnosis, "net_tabs": network.tabs(diagnosis, cfg), "public_uses": uses, "public_base": base,
            "saved_public_url": cfg["network"]["public_url"],
            "config_path": config_path, "net_band": network.band(diagnosis, cfg), "net_path": network.path(diagnosis),
            "net_checks": network.grouped(diagnosis["checks"]),
            # El proxy que conecta: si ya es de confianza (si no, «Añadir» en Proxy y HTTPS)
            "net_peer": {"ip": diagnosis["seen"]["peer"],
                         "trusted": network.trusted(diagnosis["seen"]["peer"], cfg["network"].get("trusted_proxies") or [])}}


def to_page(page_key: str, anchor: str = "", **args):
    """Vuelve a la página de ajustes ``page_key`` (``#anchor``: una pestaña o un apartado)."""
    return redirect(url_for("settings.page", page_key=page_key, **args) + (f"#{anchor}" if anchor else ""))


LIST_VIEWS = ("list", "people")     # una lista de sesiones, tokens o equipos: seguida o por persona


def people_list(found: list[dict], name: str, words, *, sorts: dict | None = None, sort: str = "", order: str = "desc",
                **keep) -> dict:
    """Una lista de cosas de personas (las sesiones y los tokens de *Sesiones y tokens*, los equipos de *VS Code*), lista
    para enseñar (admin/settings/_people_list.html): buscada (``?<name>_q=``; ``words(fila)``: en qué textos), seguida o por
    persona (``?<name>_view=people``: cada persona con lo suyo debajo; recordado) y por páginas (``?<name>_page=``,
    ``?<name>_per_page=``). ``sorts``: las columnas que ordena el servidor (clave → valor de la fila;
    ``?<name>_sort=&<name>_order=``; de serie ``sort`` y ``order``, y lo vacío al final), solo en la lista seguida.
    ``keep``: lo que sus enlaces y formularios conservan (la pestaña). Varias listas caben en la misma página."""
    query, rows = query_arg(f"{name}_q"), found
    if query:
        wanted = fold(query)
        rows = [row for row in rows if wanted in fold(" ".join(str(word or "") for word in words(row)))]
    view = remembered(f"{name}_view", f"{name}_view", LIST_VIEWS, LIST_VIEWS[0])
    if view == "people":
        sort, rows = "", sorted(rows, key=lambda row: (fold(people.shown_name(row)), row["user_uid"]))
    elif sorts:
        sort, order = choice(f"{name}_sort", sorts, sort), choice(f"{name}_order", ("asc", "desc"), order)
        blank = [row for row in rows if sorts[sort](row) in (None, "")]
        rows = sorted((row for row in rows if sorts[sort](row) not in (None, "")), key=sorts[sort], reverse=order == "desc") + blank
    size, sizes = per_page(f"{name}_per_page", arg=f"{name}_per_page")
    page, pages = page_of(len(rows), size, f"{name}_page")
    shown = rows[(page - 1) * size:page * size]
    groups: list[dict] = []
    for row in shown if view == "people" else ():
        if not groups or groups[-1]["user_uid"] != row["user_uid"]:       # (el uid: una cuenta eliminada ya no tiene id)
            theirs = [other for other in rows if other["user_uid"] == row["user_uid"]]     # todo lo suyo, no solo lo de esta página
            groups.append({"user_id": row["user_id"], "user_uid": row["user_uid"], "username": row["username"], "person": row,
                           "count": len(theirs), "online": sum(other["state"] == "online" for other in theirs), "rows": []})
        groups[-1]["rows"].append(row)
    if sort:
        keep = {**keep, f"{name}_sort": sort, f"{name}_order": order}
    return {"name": name, "rows": shown, "groups": groups, "view": view, "query": query, "sort": sort, "order": order,
            "page": page, "pages": pages, "total": len(rows), "unfiltered_count": len(found), "size": size, "sizes": sizes,
            "online": sum(row["state"] == "online" for row in found), "keep": keep}


def action_done(page_key: str, anchor: str = "", message: str = "", ok: bool = True, **extra):
    """La respuesta de una acción de una página de ajustes (probar, ocultar, buscar…): la página no se recarga. A
    ``admin/forms.js`` (``form[data-quiet]``), JSON: ``message`` sale como aviso y las partes de ``data-quiet-swap``
    se renuevan (``extra``: más datos, p. ej. ``checks``, el resultado de una prueba para el modal que la repite);
    sin JavaScript, el aviso y vuelta a la página."""
    if wants_json():
        return jsonify(ok=ok, message=message, **extra)
    if message:
        flash(message, "ok" if ok else "error")
    return to_page(page_key, anchor)

