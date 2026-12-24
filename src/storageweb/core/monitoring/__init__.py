"""Monitorización: las métricas para Prometheus en ``/metrics`` (Sistema → Monitorización).

* :mod:`.access`: quién puede leerlas (el token, las redes o solo el propio servidor).
* :mod:`.measure`: la tarea ``monitoring``, lo caro fuera de la lectura (el espacio de las carpetas, las ubicaciones).
* :mod:`.exposition`: lo que se calcula al leer y el texto que se envía.
* :mod:`.reads`: cada lectura, sumada por hora (la única puerta a ``metrics_reads``), y la pestaña *Ahora*.
* :mod:`.catalog`: lo que se publica, para leerlo en la página.
* :mod:`.recipes`: lo que hay que escribir en Prometheus y las reglas de alerta.

Aquí solo se reexporta lo que se usa fuera."""
from __future__ import annotations

from .access import access, allowed, enabled, refusal, who_can
from .exposition import export, families, render, snapshot
from .measure import location_states, refresh, clear_cache, share_roots

__all__ = ["access", "allowed", "enabled", "export", "families", "location_states", "refresh", "refusal", "render", "clear_cache",
           "share_roots", "snapshot", "who_can"]
