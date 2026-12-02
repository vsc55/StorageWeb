"""Diagnóstico de red: cómo llega una petición y si cuadra con la configuración (proxy, HTTPS, FQDN).

Sin Flask: la web le pasa lo que ve de la petición (``facts``) y las cabeceras ``X-Forwarded-*``.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from .. import providers
from ..i18n import _, ngettext
from .alerts import alert, source

FORWARDED_HEADERS = ("X-Forwarded-For", "X-Forwarded-Proto", "X-Forwarded-Host", "X-Forwarded-Port",
                     "X-Forwarded-Prefix")
LOOPBACK = ("127.0.0.1", "::1", "localhost")


def trusted(address: str | None, networks) -> bool:
    """Si ``address`` está en alguna de ``networks`` (``network.trusted_proxies``: textos o ``ip_network``): el proxy
    del que se aceptan las cabeceras ``X-Forwarded-*`` (``web/proxy.TrustedProxyFix``) y los saltos de la cadena."""
    try:
        ip = ipaddress.ip_address(str(address or "").split("%")[0].strip())
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:  # «::ffff:127.0.0.1» es 127.0.0.1
        ip = ip.ipv4_mapped
    for net in networks or []:
        if not isinstance(net, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
            try:
                net = ipaddress.ip_network(str(net), strict=False)
            except ValueError:
                continue
        if ip.version == net.version and ip in net:
            return True
    return False


def proxy_chain(forwarded_for: str, peer: str, hops: int, networks) -> dict:
    """Por dónde ha pasado la petición y qué dirección se toma como la del usuario.

    ``X-Forwarded-For`` va de izquierda a derecha (el usuario primero, luego cada proxy añade a quien le habló) y
    quien conecta (``peer``) es el último proxy. Como ``ProxyFix`` con ``x_for=hops``, se toma el valor
    ``hops``-ésimo por la derecha (si no hay tantos, la de quien conecta). Lo que **parece** correcto: saltar por la
    derecha los valores de las redes de confianza (proxies) y quedarse con el primero que no lo es, sin quedarse sin
    ninguno; ``suggested`` es ese número de saltos. Una persona de la red local que entra por el proxy no cuenta
    como proxy: es el único valor y se queda."""
    values = [v.strip() for v in str(forwarded_for or "").split(",") if v.strip()]
    hops = max(1, int(hops or 1))
    taken = values[-hops] if len(values) >= hops else peer
    skipped = 0
    for value in reversed(values[1:]):
        if not trusted(value, networks):
            break
        skipped += 1
    suggested = min(skipped + 1, len(values)) if values else hops
    real = values[-suggested] if values else peer
    nodes = [{"ip": v, "client": i == len(values) - suggested, "taken": len(values) >= hops and i == len(values) - hops,
              "connects": False} for i, v in enumerate(values)]
    nodes.append({"ip": peer, "client": False, "taken": len(values) < hops, "connects": True})
    return {"values": values, "hops": hops, "taken": taken, "suggested": suggested, "real": real, "nodes": nodes,
            "fits": not values or suggested == hops}


def _check(checks: list, key: str, level: str, title: str, text: str = "", fix: str = "", note: bool = True) -> None:
    """Una comprobación de la pestaña *Comprobar*: ``level`` ok | info | warn | danger, ``title`` lo que se comprueba,
    ``text`` lo que pasa y ``fix`` cómo arreglarlo. ``note``: va también a los avisos de siempre (``notes``: alertas
    del Resumen e *Información*)."""
    checks.append({"key": key, "level": level, "title": title, "text": text, "fix": fix,
                   "note": note and level != "ok" and bool(text)})


def diagnose(facts: dict, headers: dict, cfg: dict, boot: dict) -> dict:
    """Comprobaciones (``checks``, ver :func:`_check`), avisos (``notes``: ``(nivel, texto)`` con nivel ok | info |
    warn | danger), la cadena de proxies (``chain``, :func:`proxy_chain`) y datos para los ejemplos.

    ``facts``: ``scheme``, ``host``, ``prefix``, ``client``, ``peer`` y ``base`` de la petición.
    ``cfg`` son los ajustes efectivos y ``boot`` los de arranque.
    """
    server, public = boot["server"], cfg["network"]["public_url"]
    behind_proxy, cookie_secure = server["behind_proxy"], boot["session"]["cookie_secure"]
    scheme, host = facts["scheme"], facts["host"]
    pub = urlsplit(public) if public else None
    networks = cfg["network"].get("trusted_proxies") or []
    chain = proxy_chain(headers.get("X-Forwarded-For", ""), facts["peer"], cfg["network"].get("proxy_hops", 1),
                        networks)
    checks: list[dict] = []
    real_ip = _("The user's address is the real one")

    # La dirección del usuario: sin proxy, la de quien conecta; con él, la que dice X-Forwarded-For
    if any(headers.values()) and not behind_proxy:
        _check(checks, "ip", "warn", real_ip,
               _("The request carries X-Forwarded-* headers but server.behind_proxy is disabled: they are ignored, so "
                 "the client address and the scheme are those of the proxy."),
               _("If there is a reverse proxy in front, set server.behind_proxy to true in config.json and restart."))
    elif behind_proxy and not headers.get("X-Forwarded-For"):
        level = "danger" if server["host"] not in LOOPBACK else "warn"
        text = _("server.behind_proxy is enabled but this request has no X-Forwarded-For: it did not go through the "
                 "proxy.")
        if level == "danger":
            text += " " + _("The service listens on %(host)s, so anyone who reaches it directly can fake their "
                            "address. Listen on 127.0.0.1.", host=server["host"])
        _check(checks, "ip", level, real_ip, text,
               _("Check that the proxy sends X-Forwarded-For and that it connects from one of the trusted proxies "
                 "(Proxy and HTTPS tab)."))
    elif behind_proxy and not chain["fits"]:
        _check(checks, "ip", "warn", real_ip,
               _("With %(hops)s chained proxies the user's address is taken to be %(taken)s, which looks like a "
                 "proxy; with %(suggested)s it would be %(real)s.", hops=chain["hops"], taken=chain["taken"],
                 suggested=chain["suggested"], real=chain["real"]),
               _("Set Chained proxies to %(num)s (Proxy and HTTPS tab) and save: it applies without restarting.",
                 num=chain["suggested"]))
    elif behind_proxy:
        _check(checks, "ip", "ok", real_ip,
               ngettext("%(ip)s, after %(num)s proxy.", "%(ip)s, after %(num)s proxies.", chain["hops"],
                        ip=facts["client"]), note=False)
    else:
        _check(checks, "ip", "ok", real_ip, _("Without a proxy in front: the address is that of whoever connects."),
               note=False)

    # El proxy de confianza y si se puede llegar sin pasar por él
    if behind_proxy:
        if trusted(facts["peer"], networks):
            _check(checks, "trusted", "ok", _("The proxy is trusted"),
                   _("It connects from %(peer)s, one of the trusted proxies: its headers are accepted.",
                     peer=facts["peer"]), note=False)
        else:
            _check(checks, "trusted", "warn", _("The proxy is trusted"),
                   _("This request comes from %(peer)s, which is not one of the trusted proxies: its X-Forwarded-* "
                     "headers are removed.", peer=facts["peer"]),
                   _("If %(peer)s is your proxy, add it to Trusted proxies (Proxy and HTTPS tab).", peer=facts["peer"]))
        if server["host"] in LOOPBACK:
            _check(checks, "direct", "ok", _("Nobody arrives without the proxy"),
                   _("StorageWeb listens on %(host)s: from outside it is only reached through the proxy.",
                     host=server["host"]), note=False)
        else:
            _check(checks, "direct", "info", _("Nobody arrives without the proxy"),
                   _("StorageWeb listens on %(host)s: it can be reached without the proxy, but only the trusted "
                     "proxies can say who the user is.", host=server["host"]), note=False)

    # La dirección pública, el esquema y el nombre
    if not public:
        _check(checks, "public", "info", _("Public address"),
               _("There is no public address: external URLs use the host of each request (%(base)s now). Set it if "
                 "users can arrive through more than one name.", base=facts["base"]),
               _("Set it in the Public name tab."))
    else:
        if pub.scheme == "https" and scheme != "https":
            _check(checks, "https", "warn", _("It arrives as HTTPS"),
                   _("The public address is HTTPS but the application sees this request as HTTP: the proxy does not "
                     "send X-Forwarded-Proto or server.behind_proxy is disabled."))
        elif scheme == "https":
            _check(checks, "https", "ok", _("It arrives as HTTPS"), _("The application sees this request as HTTPS."),
                   note=False)
        if pub.netloc.lower() != host.lower():
            _check(checks, "host", "info", _("The name matches the public one"),
                   _("You are using %(host)s; the public address is %(public)s.", host=host, public=public),
                   _("Normal if you are on the server itself. If not, check that the proxy keeps the Host or sends "
                     "X-Forwarded-Host."))
        else:
            _check(checks, "host", "ok", _("The name matches the public one"),
                   _("This request arrives through %(host)s.", host=host), note=False)
        if pub.scheme == "http" and pub.hostname not in LOOPBACK:
            _check(checks, "public_https", "warn", _("The public address is HTTPS"),
                   _("The public address is not HTTPS: Entra ID only accepts HTTPS return addresses and passwords "
                     "travel in clear text."))

    # La cookie de la sesión
    if cookie_secure and scheme != "https" and not public:
        _check(checks, "cookie", "warn", _("The session cookie is secure"),
               _("The session cookie is HTTPS-only but the application sees this request as HTTP: the proxy probably "
                 "does not send X-Forwarded-Proto. Generated URLs will be http://."))
    elif not cookie_secure and (scheme == "https" or (pub and pub.scheme == "https")):
        _check(checks, "cookie", "warn", _("The session cookie is secure"),
               _("session.cookie_secure is disabled: enable it in production (config.json)."))
    elif cookie_secure:
        _check(checks, "cookie", "ok", _("The session cookie is secure"),
               _("session.cookie_secure is on: the session only travels over HTTPS."), note=False)

    for method in providers.methods():  # p. ej. la dirección de vuelta de Entra ID
        if method.enabled(cfg):
            for level, text in method.network_notes(method.section(cfg), public):
                _check(checks, method.key, level, str(method.label), text)

    notes = [(c["level"], c["text"]) for c in checks if c["note"]]
    if not any(level in ("warn", "danger") for level, _text in notes):
        notes.insert(0, ("ok", _("The proxy, the scheme and the public address match.")))

    target = pub or urlsplit(facts["base"])
    return {"seen": facts, "forwarded": headers, "notes": notes, "checks": checks, "chain": chain,
            "boot_server": server, "cookie_secure": cookie_secure,
            "example": {"host": target.hostname or "files.example.com", "prefix": (target.path or "").rstrip("/"),
                        "upstream": f"{'127.0.0.1' if server['host'] in ('0.0.0.0', '::') else server['host']}"
                                    f":{server['port']}",
                        "port": server["port"], "body_mb": server["max_upload_mb"] + 16}}


def tabs(diagnosis: dict, cfg: dict) -> dict:
    """El estado y el resumen de una línea de cada pestaña de *Red y HTTPS* (``public``, ``check``, ``proxy``)."""
    public = cfg["network"]["public_url"]
    public_tab = ("ok", urlsplit(public).netloc) if public else ("warn", _("Not set"))
    levels = [c["level"] for c in diagnosis["checks"]]
    problems = sum(1 for level in levels if level in ("warn", "danger"))
    if "danger" in levels:
        check = ("err", ngettext("%(num)s problem", "%(num)s problems", problems))
    elif problems:
        check = ("warn", ngettext("%(num)s to look at", "%(num)s to look at", problems))
    else:
        check = ("ok", _("No problems"))
    proxy = ("info", ngettext("Behind a proxy · %(num)s hop", "Behind a proxy · %(num)s hops",
                              cfg["network"]["proxy_hops"])
             if diagnosis["boot_server"]["behind_proxy"] else _("Without a proxy"))
    return {"public": public_tab, "check": check, "proxy": proxy}


def warnings(diagnosis: dict) -> list[tuple[str, str]]:
    """Solo los avisos que hay que atender (``warn`` y ``danger``)."""
    return [(level, text) for level, text in diagnosis["notes"] if level in ("warn", "danger")]


@source("network", order=40)
def _network_alerts(ctx):
    return [alert(level, "network", text, "", "network", _("Review the network"))
            for level, text in (warnings(ctx.network) if ctx.network else [])]
