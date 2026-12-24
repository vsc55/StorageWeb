"""Bloqueos: a quién no se deja entrar y qué está cerrado (*Seguridad → Bloqueos*).

* ``ipban``    — bloquear una dirección o una red, solo, a mano o por infracciones, y la lista de permitidas.
* ``services`` — los servicios (web, unidad de red, API, enlaces): en cuáles vale un bloqueo y los cerrados del todo.
* ``page``     — lo que enseña la página: la actividad, las estadísticas de una IP o de una cuenta.

Las cuentas bloqueadas son ``core/accounts/blocks`` y los frenos de los intentos fallidos, ``core/throttle``. Aquí solo
se reexporta lo que se usa fuera.
"""
from __future__ import annotations

from .ipban import (IPBanError, allow, ban, banned, banned_everywhere, canonical_ip, configure,  # noqa: F401
                    count_bans_in_force, invalidate, is_allowed, is_shared, list_all, manual_detail,
                    normalize_network, pending_review, cleanup, record_offense, remove, review, set_duration,
                    split_networks, unban)
from .services import (CLOSABLE, SERVICE_HINTS, SERVICE_LABELS, SERVICES, ServiceError, clean_services,  # noqa: F401
                       close, closed, closed_text, closures, reopen, services_of, services_text, stored)
from .services import detail as closure_detail, history as closure_history, preview as closure_preview  # noqa: F401
