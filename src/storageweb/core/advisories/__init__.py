"""Qué dice el mundo de las versiones instaladas: si hay una más nueva y si la instalada tiene vulnerabilidades
conocidas (CVE, avisos de GitHub, PYSEC). Basado en el de ServiceSentry (mismo autor).

Lo único de *Sistema → Información* que sale a internet, así que:

* **Nunca lo hace sin que se pida.** Ni al arrancar ni al abrir la página: un servidor en una red aislada que llama
  a pypi.org porque alguien abrió una página es un fallo. Se hace al pulsar un botón o con la tarea de
  mantenimiento ``vulnerability_check`` (de serie, una vez al día; ``maintenance.schedule``, «Nunca» = solo a mano); las
  dos cosas se auditan.
* **No puede costar nada.** Tiempos de espera cortos, pocas conexiones a la vez, y todo fallo es una frase en la
  página, nunca una excepción; también los parciales: un paquete que PyPI no contesta es una celda desconocida.
* **La lista la hace el servidor** (lo instalado y las bibliotecas de JavaScript copiadas), nunca la petición: si el
  navegador pudiera nombrar los paquetes, StorageWeb preguntaría a un servicio externo lo que otro quisiera.

**Dos fuentes**, cada una su proveedor (``storageweb/providers``: lo de hablar con ellas, sus direcciones y su
formato, está allí; aquí, la comprobación). OSV.dev (``providers/osv``) contesta las vulnerabilidades de todo en UNA
petición (y luego una por aviso distinto, para saber lo grave que es); la versión más nueva es una petición pequeña
por paquete a PyPI o a npm (``providers/pypi``, ``providers/npm``), en un grupo pequeño. Por eso la mitad de las
vulnerabilidades sigue funcionando donde pypi.org está bloqueado.

Las gravedades no son opinión de StorageWeb: la publicada por la base de datos o, si solo hay un vector CVSS 3.x, la
puntuación base que define su especificación.

Un módulo por tema; este, solo reexporta lo que se usa desde fuera (``advisories.check``…):

* ``common.py``       — lo de todos: de dónde se pregunta (``SOURCES``), el estado guardado, preguntar en paralelo
* ``rows.py``         — qué se comprueba: lo instalado y las bibliotecas JavaScript copiadas
* ``versions.py``     — la versión más nueva que se puede instalar (lo que piden los demás paquetes)
* ``vulns.py``        — las vulnerabilidades (OSV.dev), cuánto lleva publicada una versión, la comprobación entera
  (``check``) y su aviso del Resumen
* ``job.py``          — la comprobación en marcha (una a la vez para todo el proceso) y la tarea programada
* ``history.py``      — el historial de las comprobaciones
* ``dependencies.py`` — quién pide a quién: caminos, árbol y diagrama
"""
from __future__ import annotations
from .common import (  # noqa: F401
    _log,
    ECOSYSTEMS,
    MAX_DETAILS,
    project_url,
    SOURCES,
    RESULT_KEY,
    TIMEOUT,
    VENDOR_DIR,
    WORKERS,
)
from .rows import (  # noqa: F401
    default_rows,
)
from .versions import (  # noqa: F401
    compare,
    constraints,
    latest_version,
    required_by,
    loose_version_key,
)
from .vulns import (  # noqa: F401
    _vulnerable_packages,
    asked_at,
    check,
    collapse_aliases,
    BARS_SHOWN,
    keep_known,
    ripeness,
    totals,
    vulnerabilities,
    with_ripeness,
)
from .job import (  # noqa: F401
    job_status,
    run_job,
    SUMMARY_NAMES_SHOWN,
    try_start,
)
