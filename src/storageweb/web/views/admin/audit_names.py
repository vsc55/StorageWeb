"""Los nombres que enseña la ventana de una entrada de la auditoría en vez de los códigos de su detalle: los de las
claves (core/audit/detail_labels) y los de sus valores, con los de core/audit/value_labels y los que ya tienen nombre
en su sitio (un rol, una tarea, una página, un método de entrar…)."""
from __future__ import annotations

from collections.abc import Callable

from ....core import blocking, browse, home, integrity, maintenance, notifications, permissions, tokens, vias
from ....core.accounts.auth_methods import source_labels
from ....core.audit.detail_labels import KEY_LABELS
from ....core.audit.value_labels import BY_ACTION, VALUE_LABELS, name_value
from ....core.notifications.events import CHANNEL_LABELS
from ....i18n import LOCALE_NAMES
from ....providers.ldap import presets as ldap_presets
from ....providers.oidc import presets as oidc_presets
from ....settings import credentials, fields
from ... import nav
from ..profile import THEME_LABELS


class _Lookup(dict):
    """Una tabla que no se hace entera: el nombre de cada código se busca con ``find`` (``""``: no tiene)."""

    def __init__(self, find: Callable[[str], str]):
        super().__init__()
        self.find = find

    def get(self, key, default=None):
        return super().get(key) or self.find(key) or default


def _widget(key: str) -> str:
    """Una pieza de Inicio, con su modo si no es el de serie (``activity:list@1`` → «Mi actividad (Solo la lista)»)."""
    base, mode, _size = home.split_key(key)
    widget = home.WIDGETS.get(base)
    if widget is None:
        return ""
    if widget.modes and mode in home.MODES and mode != widget.modes[0]:
        return f"{widget.title} ({home.MODES[mode][0]})"
    return str(widget.title)


def key_names() -> dict[str, str]:
    """Cómo se llama cada clave de un detalle (admin/audit-log.js)."""
    return {key: str(label) for key, label in KEY_LABELS.items()}


def value_tables(cfg: dict) -> dict[str, dict]:
    """``{clave: {código: nombre}}``, con todo lo que tiene nombre."""
    sources = dict(source_labels())
    events = {e.key: e.label for e in notifications.EVENTS}
    roles = _Lookup(lambda key: permissions.role_label(cfg, key))
    tables = {
        "task": {t.name: t.label for t in maintenance.tasks()},
        "kind": {**{k.key: k.label for k in credentials.KINDS.values()}, **integrity.KIND_SHORT_LABELS},
        "via": vias.VIA_LABELS, "scope": tokens.SCOPE_LABELS, "role": roles,
        "permissions": permissions.PERMISSION_LABELS, "method": sources, "source": sources,
        "services": blocking.SERVICE_LABELS, "section": {key: page.label for key, page in nav.PAGES.items()},
        "fields": _Lookup(lambda path: fields.label(path) if "." in path else ""),
        "channel": CHANNEL_LABELS, "channels": CHANNEL_LABELS, "email": events, "telegram": events,
        "widgets": _Lookup(_widget), "browse": {k: browse.column(k).label for k in browse.COLUMN_KEYS},
        "theme": THEME_LABELS, "locale": LOCALE_NAMES,
        "preset": {p.key: p.label for p in (*ldap_presets.PRESETS.values(), *oidc_presets.PRESETS.values())}}
    for key, names in VALUE_LABELS.items():
        table = tables.get(key, {})
        if isinstance(table, _Lookup):
            table.update(names)
        else:
            tables[key] = {**table, **names}
    return tables


def named_values(cfg: dict, rows: list[tuple[str, dict[str, str]]]) -> list[dict[str, str]]:
    """De cada entrada (``(acción, claves con su valor)``), los valores que tienen nombre: ``{clave: nombre}``."""
    tables = value_tables(cfg)
    roles = {"from": tables["role"], "to": tables["role"]}
    own = {**BY_ACTION, "role_changed": roles, "role_kept": roles}
    found = []
    for action, pairs in rows:
        mine = own.get(action, {})
        named = {key: name_value(key, value, mine) or name_value(key, value, tables)
                 for key, value in pairs.items()}
        found.append({key: name for key, name in named.items() if name and name != pairs[key]})
    return found
