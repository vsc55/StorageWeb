"""Proxies inversos simulados delante (``/_dev/proxy``, :class:`_ProxySim`): cada petición del propio equipo llega
como si pasara por ellos, para probar *Red y HTTPS → Ahora*, la IP real y los bloqueos sin montar un nginx.
"""
from __future__ import annotations

import ipaddress

from flask import current_app, jsonify, request

from .common import _lock, bp


_PROXY_DEFAULT = {"on": False, "client": "203.0.113.50", "proxies": [{"name": "nginx", "ip": "127.0.0.1"}],
                  "spoof": "", "https": False, "behind": True}


_proxy_sim = dict(_PROXY_DEFAULT)


class _ProxySim:
    """WSGI, el primero de todos (solo ``serve --dev``): con la simulación activa, cada petición del propio equipo llega
    como si pasara por los proxies de ``_proxy_sim`` (de fuera hacia dentro): quien conecta es el último, en
    ``X-Forwarded-For`` van el usuario y los proxies de antes (con una dirección falsa delante si ``spoof``: lo que
    mandaría un navegador tramposo) y ``X-Forwarded-Proto``/``Host`` llevan un valor por proxy (el esquema de verdad,
    o ``https``, y el host de verdad, para que los enlaces sigan funcionando). Las del panel (``/_dev/``) y los
    ficheros, tal cual. Si se arrancó sin ``server.behind_proxy``, con ``behind`` pasa por un filtro de cabeceras
    propio (:func:`_proxy_behind`): como si estuviera activado, solo en este proceso."""

    def __init__(self, app, real_behind: bool):
        self.inner = app
        self.real_behind = real_behind
        self.fix = None

    def __call__(self, environ, start_response):
        state = _proxy_sim
        if (not state["on"] or not state["proxies"] or environ.get("PATH_INFO", "").startswith(("/_dev/", "/static/"))
                or environ.get("REMOTE_ADDR") not in ("127.0.0.1", "::1")):
            return self.inner(environ, start_response)
        environ.update(_proxy_headers(state, environ.get("wsgi.url_scheme", "http"), environ.get("HTTP_HOST", "")))
        fix = self.fix
        return (fix if fix is not None else self.inner)(environ, start_response)


def _proxy_headers(state: dict, scheme: str, host: str) -> dict:
    """Lo que cambia en cada petición simulada (``environ``): quien conecta y las cabeceras ``X-Forwarded-*``."""
    proxies = state["proxies"]
    hops = len(proxies)
    forwarded = ([state["spoof"]] if state["spoof"] else []) + [state["client"]] + [p["ip"] for p in proxies[:-1]]
    return {"REMOTE_ADDR": proxies[-1]["ip"], "HTTP_X_FORWARDED_FOR": ", ".join(forwarded),
            "HTTP_X_FORWARDED_PROTO": ", ".join(["https" if state["https"] else scheme] * hops),
            "HTTP_X_FORWARDED_HOST": ", ".join([host] * hops)}


def _proxy_behind(enabled: bool) -> None:
    """Como si ``server.behind_proxy`` estuviera activado (o no), solo en este proceso, cuando se arrancó sin él: un
    filtro de cabeceras propio (lo reconfigura ``apply_process_settings`` como el de verdad) y la configuración de
    arranque en memoria, para que *Red y HTTPS* lo vea. Con ``behind_proxy`` de verdad, nada que hacer."""
    sim = current_app.extensions.get("storageweb.dev_proxy")
    if sim is None or sim.real_behind:
        return
    from ..context import boot_config, settings  # noqa: PLC0415
    if enabled and sim.fix is None:
        from ..proxy import TrustedProxyFix  # noqa: PLC0415
        net = settings()["network"]
        sim.fix = TrustedProxyFix(sim.inner, net["proxy_hops"], net["trusted_proxies"])
        current_app.extensions["storageweb.proxy_fix"] = sim.fix
    elif not enabled and sim.fix is not None:
        if current_app.extensions.get("storageweb.proxy_fix") is sim.fix:
            current_app.extensions.pop("storageweb.proxy_fix")
        sim.fix = None
    boot_config()["server"]["behind_proxy"] = bool(enabled)


def _proxy_status() -> dict:
    from ..context import settings  # noqa: PLC0415
    sim = current_app.extensions.get("storageweb.dev_proxy")
    net = settings()["network"]
    return {**_proxy_sim, "real_behind": bool(sim and sim.real_behind),
            "behind_now": bool(current_app.config["SW"]["server"]["behind_proxy"]),
            "hops": net["proxy_hops"], "trusted": net["trusted_proxies"],
            "preview": _proxy_headers(_proxy_sim, request.scheme, request.host) if _proxy_sim["proxies"] else {}}


@bp.route("/_dev/proxy", methods=["GET", "POST"])
def proxy_sim():
    """Los proxies simulados (:class:`_ProxySim`): ``on``, ``client`` (la IP del usuario), ``proxies`` ``[{name, ip}]``
    de fuera hacia dentro (como mucho 6), ``spoof`` (una dirección falsa que «manda el navegador»), ``https`` y
    ``behind`` (como si ``server.behind_proxy`` estuviera activado). Un error, 200 con ``error``."""
    if request.method == "POST":
        body = {**_proxy_sim, **(request.get_json(silent=True) or {})}    # lo que no venga, como está
        try:
            proxies = [{"name": str(p.get("name") or "proxy").strip()[:40] or "proxy", "ip": _an_ip(p.get("ip"))}
                       for p in (body.get("proxies") or [])[:6]]
            client = _an_ip(body.get("client"))
            spoof = _an_ip(body["spoof"]) if body.get("spoof") else ""
        except ValueError as exc:
            return jsonify(error=str(exc), **_proxy_status())
        with _lock:
            _proxy_sim.update(on=bool(body.get("on")) and bool(proxies), client=client, proxies=proxies, spoof=spoof,
                              https=bool(body.get("https")), behind=bool(body.get("behind")))
        _proxy_behind(_proxy_sim["on"] and _proxy_sim["behind"])
    return jsonify(_proxy_status())


def _an_ip(value) -> str:
    text = str(value or "").strip()
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        raise ValueError(f"«{text}» no es una dirección IP") from None
