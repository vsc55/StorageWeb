"""Instalar las herramientas (``serve --dev``, antes de la primera petición) y desinstalar lo que vive fuera de la
aplicación (los tests).
"""
from __future__ import annotations

from datetime import timedelta
import logging

from flask import Flask, g

from ... import clock, i18n
from .common import _adv_sim, _installed, _lock, _outbox, _state, _unlock, bp
from .mail_outbox import _install_outbox
from .panel import _pam_mark
from .proxies import _PROXY_DEFAULT, _proxy_sim, _ProxySim
from .recorder import (TimedConnection, _dev_path, _finish, _on_audit, _on_exception, _on_missing, _on_notification,
    _record, _RequestLog, _start)
from .template_marks import _after_template, _before_template, _DevContext, _DevTemplate
from .unmasking import _unlock_code
from .view_as import _simulate, _view_as
from .vuln_sim import _install_advisories_sim


def _teardown(exc=None) -> None:
    """Al acabar la petición: deshace el pseudo-idioma y, si un error sin capturar se saltó ``after_request`` (en
    desarrollo Flask lo deja pasar al depurador de Werkzeug), la guarda igual, con su traza, como un 500."""
    token = g.pop("sw_pseudo", None)
    if token is not None:
        i18n.reset_pseudo(token)
    notes = g.get("sw_dev")
    if notes is not None and not notes.get("recorded") and not _dev_path():
        if exc is not None and notes.get("error") is None:
            _on_exception(None, exc)
        _record(notes, 500)


def init_devtools(app: Flask) -> None:
    """Solo en desarrollo (``serve --dev`` lo llama antes de arrancar, con ``app.debug``): los ganchos de cada
    petición, la conexión cronometrada, las marcas de las plantillas, el correo de prueba y ``/_dev/``. Los de antes
    de la petición van al final de la lista: «ver como» tiene que ir después de ``guards.load_current_user`` y
    ``select_locale``."""
    if not app.debug or app.extensions.get("storageweb.devtools"):
        return
    app.extensions["storageweb.devtools"] = True
    from flask import before_render_template, got_request_exception, template_rendered  # noqa: PLC0415
    from ...core import audit  # noqa: PLC0415
    from ...core import notifications  # noqa: PLC0415

    app.before_request_funcs.setdefault(None, []).insert(0, _start)    # antes que nada: lo demás ya apunta
    app.before_request(_view_as)                                       # tras load_current_user y select_locale
    app.before_request(_simulate)
    app.after_request(_finish)
    app.config["SW_DB_FACTORY"] = TimedConnection
    app.jinja_env.template_class = _DevTemplate
    app.jinja_env.context_class = _DevContext
    if app.jinja_env.cache is not None:
        app.jinja_env.cache.clear()
    got_request_exception.connect(_on_exception, app, weak=False)
    app.teardown_request(_teardown)
    before_render_template.connect(_before_template, app, weak=False)
    template_rendered.connect(_after_template, app, weak=False)
    audit.listen(_on_audit)
    notifications.watch(_on_notification)
    i18n.on_missing(_on_missing)
    handler = _RequestLog(level=logging.INFO)
    logging.getLogger().addHandler(handler)
    if logging.getLogger().level > logging.INFO or logging.getLogger().level == logging.NOTSET:
        logging.getLogger("storageweb").setLevel(logging.INFO)
    _installed.update(handler=handler)
    _install_outbox()
    _install_advisories_sim()
    if _pam_mark(app).exists():                 # la simulación de PAM estaba encendida antes de reiniciar
        from ...providers import pam  # noqa: PLC0415
        pam.simulate(True)
        app.extensions["storageweb.runtime"].invalidate()
    app.register_blueprint(bp)
    # El simulador de proxies, el primero de todos (antes que el filtro de cabeceras de verdad, si lo hay)
    sim = _ProxySim(app.wsgi_app, bool(app.config["SW"]["server"]["behind_proxy"]))
    app.wsgi_app = sim
    app.extensions["storageweb.dev_proxy"] = sim
    _unlock.update(code=_unlock_code(app), fails=0, until=0.0)


def uninstall() -> None:
    """Deshace lo que :func:`init_devtools` cambió fuera de la aplicación (los envíos, los avisos, el reloj): para los
    tests, que crean muchas aplicaciones en el mismo proceso."""
    from ...core import audit  # noqa: PLC0415
    from ...core import notifications  # noqa: PLC0415
    for module, name, original in _installed.pop("patches", []):
        setattr(module, name, original)
    audit.unlisten(_on_audit)
    notifications.unwatch(_on_notification)
    i18n.on_missing(None)
    handler = _installed.pop("handler", None)
    if handler is not None:
        logging.getLogger().removeHandler(handler)
    clock.set_offset(timedelta(0))
    _state.update(capture=True, delay_ms=0, status=0, times=0)
    _adv_sim.update(on=False, saved=None)
    from ...providers import pam  # noqa: PLC0415
    pam.simulate(False)
    _proxy_sim.clear()
    _proxy_sim.update(_PROXY_DEFAULT, proxies=[dict(p) for p in _PROXY_DEFAULT["proxies"]])
    _unlock.update(code="", fails=0, until=0.0)
    with _lock:
        _outbox.clear()
