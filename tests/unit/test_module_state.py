"""Lo que cada módulo recuerda en la memoria y cambia mientras el servidor funciona (ADR 0030): con varios procesos,
cada uno tiene lo suyo. Aquí está todo lo que hay y por qué puede ser así. Algo nuevo que no esté en la lista falla: o
se comparte (``core/processes.py``), o se apunta con su razón."""
from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "storageweb"

# archivo → nombres, por la razón de que cada proceso pueda tener lo suyo
STATE = {
    "se rellena al importar o al arrancar, igual en todos": {
        "cli/common.py": "COMMANDS", "core/alerts.py": "_SOURCES",
        "core/backends/__init__.py": "CLIENT_FACTORIES TYPES",
        "core/finder/index.py": "_AFTER_RUN _ON_HASHED _ON_LISTED _ON_MOVED _WANTS_DIGEST",
        "core/maintenance.py": "_TASKS", "core/posture.py": "_CHECKS", "core/processes.py": "_kinds",
        "changes.py": "_on_touch", "databases.py": "_known", "metrics.py": "_sources",
        "db/repositories/audit.py": "LISTENERS", "db/sql.py": "_others",
        "db/repositories/notifications.py": "WATCHERS", "providers/__init__.py": "_FAMILIES _METHODS",
        "providers/oidc/method.py": "KINDS", "qr.py": "_EXP _LOG", "registry.py": "_done _lock",
        "settings/auth_methods.py": "_CONFIGS _ITEM_DOCS _ITEM_FIELDS", "settings/location_types.py": "_SCHEMAS",
        "web/search.py": "GROUP_LABELS _ACTIONS _PROVIDERS",
        "web/views/settings/auth_forms.py": "_CONTEXTS _FAMILY_PARSERS _ITEM_PARSERS _PARSERS",
    },
    "los ajustes de ahora, que cada petición vuelve a poner": {
        "audit_levels.py": "_minimum", "core/blocking/ipban.py": "_config", "core/notifications/__init__.py": "_config",
        "core/quota.py": "_refresh_seconds _warn_percent", "fsutil.py": "_durable",
        "providers/__init__.py": "_DYNAMIC _SYNCED",
        "siem.py": "FORWARDER",
    },
    "una copia de algo que se vuelve a leer: se sabe si ha cambiado, o caduca": {
        "core/backups/page.py": "_PEEKED", "core/blocking/ipban.py": "_cache _lock", "core/database.py": "_BYTES",
        "core/diagnostics.py": "@_installed_state @network_disk _digests _installed_seen",
        "core/finder/duplicates.py": "@_base", "core/monitoring/measure.py": "_locations _lock",
        "core/notifications/m365.py": "_lock _tokens", "core/preview/thumbnails.py": "@_pillow @formats",
        "core/trends.py": "_closed _lock", "db/connection.py": "@_latest_finder", "db/mysql.py": "@_own",
        "db/postgresql.py": "@_own", "db/sql.py": "@_address @_network",
        "i18n.py": "@_datetime_format @_number_format @translations", "patterns.py": "@_compile",
        "providers/entraid/access_token.py": "_failed _fetching _keys _lock",
        "providers/entraid/directory.py": "_app_roles _assignments _info _lock _tokens",
        "providers/local/__init__.py": "@_read_list",
        "providers/oidc/client.py": "_checks _documents _failed _keys _lock",
        "providers/saml/metadata.py": "_lock _parsed", "providers/telegram/__init__.py": "_info _lock _recent",
        "tls.py": "_contexts _contexts_lock", "vsix.py": "_lock _read",
        "web/guards/current_user.py": "_DAV_CACHE _DAV_CACHE_LOCK", "web/js_messages.py": "@_written",
        "web/multistatus.py": "@_dates @_type_of_ext _big _big_lock", "web/static_files.py": "@static_url _versions",
        "web/views/settings/general.py": "@_zone_names",
    },
    "de este hilo o de esta petición": {
        "core/backends/waits.py": "_now", "core/files/locks.py": "_presented", "core/slots.py": "_thread _waiting",
        "db/connection.py": "_ACTOR _SOURCE", "i18n.py": "_current _zone",
    },
    "solo evita repetir un aviso o una limpieza": {
        "core/backends/leftovers.py": "_lock _noted", "core/integrity.py": "_REFUSED _REFUSED_LOCK",
        "core/monitoring/reads.py": "_cleaned_hour _cleanup_lock", "core/storage/roots.py": "_WARNED",
    },
    "lo que hace o tiene abierto este proceso": {
        "core/backends/__init__.py": "_clients _connecting _gates _lock",
        "core/files/operations.py": "_beat _lock _running",
        "core/finder/integrity.py": "_CHANGED", "core/notifications/__init__.py": "_wake",
        "core/quota.py": "_lock _queue _running _workers",
        "core/throttle.py": "_ended", "core/workers.py": "JOBS SEARCHES",
        "core/slots.py": "LISTINGS SLOW _most_threads changed",
        "core/preview/thumbnails.py": "_SLOTS", "db/connection.py": "_FINDER_LOCK _queues",
        "db/repositories/audit.py": "_waiting",
        "web/transfers.py": "_lock _watched _watcher", "workload.py": "_changed _closing _paused _running",
    },
    "lo que hacen los demás se ve por core/processes.py": {
        "changes.py": "_last _lock _scans _seq _shared _untold", "core/backups/__init__.py": "RESTORING _restoring",
        "core/advisories/job.py": "_JOB _JOB_LOCK", "core/claims.py": "_guard _held",
        "core/finder/index.py": "_DIRTY _DIRTY_LOCK _WRITTEN", "core/quota_ledger.py": "_folders _lock",
        "core/seats.py": "_all _lock",
        "core/finder/runs.py": "_LOCK _RUNS", "core/jobs/registry.py": "_JOBS _LOCK",
        "core/processes.py": "_count _counted _held _in_use _later _number _restoring_here _said _service _shared "
                             "_telling _tidied_mono _told_in_use _turns",
        "metrics.py": "_everyone _lock _service_start _values",
    },
    "de las pruebas y del panel de desarrollo, que solo tiene un proceso": {
        "clock.py": "_offset", "i18n.py": "_missing _pseudo", "providers/pam/__init__.py": "_simulated",
        "web/devtools/common.py": "_ids _lock _outbox _profiling _recent", "web/devtools/proxies.py": "_proxy_sim",
        "web/devtools/recorder.py": "@_relative", "web/devtools/template_marks.py": "_WRAPPED _kept _template_files",
    },
}
# Lo que todavía no vale con varios procesos, por la tarea de docs/proyecto/plan-de-concurrencia.md que lo arregla. Al
# acabar una, se vacía
PENDING: dict[str, dict[str, str]] = {}

CHANGES = {"append", "add", "pop", "popitem", "clear", "update", "setdefault", "remove", "discard", "extend", "insert",
           "popleft", "appendleft", "move_to_end", "set", "put"}
# Lo que se crea en el módulo y cambia por dentro, aunque aquí no se vea cómo
LIVING = {"Lock", "RLock", "Event", "Condition", "Semaphore", "BoundedSemaphore", "local", "count", "deque", "Counter",
          "defaultdict", "OrderedDict", "WeakKeyDictionary", "WeakValueDictionary", "WeakSet", "Queue", "SimpleQueue",
          "Slots", "Lane", "Forwarder", "ContextVar"}


def _name(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _of_module(tree: ast.Module) -> dict[str, ast.AST]:
    """Lo que asigna el módulo: nombre → lo que vale."""
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                names = [each for each in getattr(target, "elts", [target]) if isinstance(each, ast.Name)]
                out.update({each.id: node.value for each in names})
    return out


def _touched(function: ast.AST) -> set[str]:
    """Lo que cambia una función y no es suyo."""
    inside = list(ast.walk(function))
    shared = {name for node in inside if isinstance(node, ast.Global) for name in node.names}
    own = {node.id for node in inside if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)} - shared
    found = set(shared)
    for node in inside:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CHANGES:
            found.add(_name(node.func.value) if isinstance(node.func.value, ast.Name) else "")
        elif isinstance(node, (ast.Subscript, ast.Attribute)) and not isinstance(node.ctx, ast.Load):
            found.add(_name(node.value) if isinstance(node.value, ast.Name) else "")
    return found - own


def state_of(source: str) -> set[str]:
    """Lo que un módulo recuerda y cambia (``@función``: la que guarda lo que ya calculó)."""
    tree = ast.parse(source)
    values = _of_module(tree)
    found = {name for name, value in values.items() if isinstance(value, ast.Call) and _name(value.func) in LIVING}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            found |= _touched(node) & values.keys()
            for each in getattr(node, "decorator_list", []):
                if _name(each.func if isinstance(each, ast.Call) else each) in ("lru_cache", "cache"):
                    found.add(f"@{node.name}")
    return found


def test_every_state_is_known():
    listed: dict[str, list[str]] = {}
    for group in (*STATE.values(), *PENDING.values()):
        for path, names in group.items():
            listed.setdefault(path, []).extend(names.split())
    assert all(len(names) == len(set(names)) for names in listed.values()), "cada uno, con una sola razón"
    there = {path.relative_to(SRC).as_posix(): state_of(path.read_text(encoding="utf-8")) for path in SRC.rglob("*.py")}
    new = [f"{path}: {name}" for path, names in there.items() for name in sorted(names - set(listed.get(path, [])))]
    gone = [f"{path}: {name}" for path, names in listed.items() for name in sorted(set(names) - there.get(path, set()))]
    assert new == [], "estado de un solo proceso que no está en la lista (STATE, o compartirlo)"
    assert gone == [], "ya no están: quítalos de la lista"


def test_what_counts_as_state():
    assert state_of("A = {}\ndef f():\n    A['x'] = 1\n") == {"A"}
    assert state_of("n = 0\ndef f():\n    global n\n    n += 1\n") == {"n"}
    assert state_of("from functools import cache\n@cache\ndef f():\n    pass\n") == {"@f"}
    assert state_of("import threading\n_lock = threading.Lock()\n") == {"_lock"}
    assert state_of("A = {}\ndef f():\n    A = {}\n    A['x'] = 1\n    return A.get(1)\nB = (1, 2)\n") == set()
