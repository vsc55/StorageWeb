"""Herramientas de desarrollo del servidor: solo con ``serve --dev`` (Flask en depuración); en producción no se instala
nada.

Recogen lo que pasa en cada petición, para el panel de ``static/js/debug.js``:

* las consultas SQL con su tiempo, sus parámetros y **de dónde salen** (el fichero y la línea de Python que la lanzó),
  y las repetidas, que delatan una consulta por fila;
* las plantillas que se pintan, lo que tarda cada una y su fichero; con :class:`_DevTemplate`, cada plantilla y cada
  bloque dejan en el HTML una marca invisible (``<!--sw-tpl nombre-->`` … ``<!--/sw-tpl nombre-->``) para que el panel
  diga de qué plantilla sale un elemento;
* lo que deja la petición: los eventos de auditoría, las notificaciones puestas en cola y los mensajes del log;
* los textos que salen sin traducir (el idioma no es el inglés y el texto no está en el catálogo).

La página que se pinta lo lleva en ``#sw-debug`` (:func:`page_info`, desde ``templating.dev_info``); todas las peticiones
(también las acciones por detrás y los envíos que redirigen) se guardan en memoria, las últimas :data:`REQUESTS_KEPT`, y el panel
las pide en ``/_dev/requests``. Y para probar sin montar el escenario a mano:

* «Ver como» otro idioma (``?_lang=en``), otra persona (``?_as=user:<uid>``) o un rol (``?_as=role:<clave>``): se
  recuerda en la sesión hasta ``off``; persona o rol, solo si quien está de verdad es administrador;
* el correo de prueba: las notificaciones no se envían, se guardan y el panel enseña cómo quedarían
  (``/_dev/outbox``); se puede apagar;
* simular lentitud o un fallo en las siguientes peticiones (``/_dev/simulate``) y adelantar el reloj (``/_dev/clock``);
* simular vulnerabilidades conocidas (CVE) y versiones nuevas en varias bibliotecas (``/_dev/advisories``): en las
  comprobaciones que se hagan mientras está encendido y, al momento, en el último resultado guardado (y quitarlas);
* simular uno o varios proxies inversos delante (``/_dev/proxy``, :class:`_ProxySim`): cada petición llega como si
  pasara por ellos, para probar *Red y HTTPS → Ahora*, la IP real y los bloqueos sin montar un nginx;
* lo que corre por detrás (el programador, los trabajos, las tareas) y las cachés del proceso, con un botón para
  vaciarlas.

Todo lo de ``/_dev/`` contesta solo desde el propio equipo.

Un módulo por herramienta; este, solo reexporta lo que usan ``serve --dev``, ``templating`` y los tests:

* ``common.py``       — el blueprint, los límites y el estado en memoria (las peticiones, la bandeja, lo instalado)
* ``recorder.py``     — lo de cada petición: SQL, lo que deja (auditoría, avisos, log), guardarla; ``/_dev/requests``
* ``template_marks.py`` — las plantillas: su tiempo, su contexto y las marcas ``<!--sw-tpl-->``
* ``mail_outbox.py``  — el correo de prueba: guardar los envíos en vez de mandarlos (``/_dev/outbox``)
* ``vuln_sim.py``     — vulnerabilidades y versiones nuevas simuladas (``/_dev/advisories``)
* ``proxies.py``      — proxies inversos simulados (``/_dev/proxy``)
* ``view_as.py``      — «Ver como» otro idioma, otra persona o un rol; simular lentitud o un fallo
* ``masking.py``      — tapar los secretos y pasar cualquier valor a JSON
* ``page.py``         — lo de la página que se pinta (``#sw-debug``)
* ``panel.py``        — el resto de botones del panel: PAM simulado, el reloj, la sesión, lo de fondo, las cachés, el
  CSS en vivo
* ``sql_console.py``  — la base de datos, solo para leer: el plan de una consulta y la consola
* ``notify_sample.py`` — una notificación de ejemplo de cualquier evento
* ``unmasking.py``    — ver lo tapado, con el PIN del depurador
* ``live_pages.py``   — las páginas al día (``changes``)
* ``throttle_sim.py`` — direcciones y cuentas frenadas simuladas (``/_dev/throttle``)
* ``install.py``      — instalar y desinstalar las herramientas
"""
from __future__ import annotations
from .common import (  # noqa: F401
    _adv_sim,
    _installed,
    _lock,
    _recent,
    _state,
    _unlock,
    bp,
    CONSOLE_ROWS,
    CONSOLE_SECONDS,
    CONTEXT_KEYS_SHOWN,
    JSON_DEPTH,
    JSON_ITEMS,
    REQUESTS_KEPT,
    KEY_OWNERS,
    MASKED_TABLES,
    MAX_SQL,
    OUTBOX_KEPT,
    PACKAGE,
    PROFILE_ROWS,
    REPEATED,
    SECRET_KEYS,
    SECRET_WORDS,
    SLOW_SQL_MS,
    UNLOCK_TRIES,
    UNLOCK_WAIT_SECONDS,
    UNMASK_SECONDS,
)
from .recorder import (  # noqa: F401
    _finish,
    _on_audit,
    _record,
    _start,
    _summary,
    _where,
    one_request,
    recent_requests,
    TimedConnection,
    TimedCursor,
)
from . import template_marks  # noqa: F401
from .masking import (  # noqa: F401
    _plain,
)
from .mail_outbox import (  # noqa: F401
    outbox,
    outbox_capture,
    outbox_clear,
    outbox_html,
)
from .vuln_sim import (  # noqa: F401
    _bumped,
    _with_fake_vulns,
    advisories_sim,
    SIM_NEWER,
)
from .proxies import (  # noqa: F401
    _proxy_headers,
    _ProxySim,
    proxy_sim,
)
from .view_as import (  # noqa: F401
    simulate,
)
from .page import (  # noqa: F401
    page_info,
)
from .panel import (  # noqa: F401
    background,
    caches,
    caches_clear,
    css_version,
    end_session,
    PAM_MARK,
    pam_sim,
    people,
    shift_clock,
)
from .sql_console import (  # noqa: F401
    console,
    explain,
)
from .notify_sample import (  # noqa: F401
    notify_events,
    notify_sample,
)
from .unmasking import (  # noqa: F401
    _unlock_code,
    _walk,
    lock,
    reveal,
    unlock,
    unmask_code,
)
from .live_pages import (  # noqa: F401
    live_bump,
    live_rescan,
    live_state,
)
from .throttle_sim import (  # noqa: F401
    throttle_sim,
    throttle_state,
)
from .install import (  # noqa: F401
    init_devtools,
    uninstall,
)
