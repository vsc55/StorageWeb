"""Un nombre por cosa, en cada capa: los que no se usan (y cuál va en su lugar) y lo que queda por cambiar.

Cada regla de :data:`FORBIDDEN` dice, en una capa, qué nombre no vale y cuál es el bueno. Lo que todavía no se ha
cambiado está en ``names_pending.txt`` (capa, nombre, dónde), y esa lista **solo encoge**: un sitio nuevo hace fallar
el test, y uno ya arreglado también, hasta quitar su línea (``python -m tests.unit.test_names`` quita las que sobran;
nunca añade). Lo que es así a propósito va en :data:`EXCEPTIONS`, con su motivo."""
from __future__ import annotations

import ast
import functools
import re
import sqlite3
from pathlib import Path

import pytest

from storageweb.db.connection import MIGRATIONS_DIR

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src" / "storageweb"
PENDING = Path(__file__).with_name("names_pending.txt")
# Los campos que no son el valor del ajuste, sino una parte (dos listas a la par, la otra opción) o un archivo que se sube
# a su propia ruta
OTHER_FORM_NAMES = {
    ("auth.pam.role_mappings", "pam_mapping_group"), ("auth.pam.role_mappings", "pam_mapping_role"),
    ("branding.link_art", "branding_link_art_mode"), ("branding.logo", "logo"),
    ("branding.login_image", "login_image"), ("branding.link_image", "link_image")}

# Las fechas acaban en _at (cuándo pasó algo; «at» a secas en la fila de un suceso) o en _until (hasta cuándo)
_DATES = {"ts": "at", "expires": "expires_at", "last_login": "last_login_at", "last_seen": "last_seen_at",
          "started": "started_at", "finished": "finished_at", "ended": "ended_at", "next_try": "next_try_at"}
# Un identificador dice de qué es
_IDS = {"pid": "provider_uid", "sid": "session_id", "tid": "test_id", "gid": "group_id o group_uid",
        "vid": "advisory_id"}
# Entrar es login; Entra ID, entraid; la verificación en dos pasos, mfa
_LOGIN = {"signin": "login o auth", "sign_in": "login", "two_step": "mfa", "desktop_sign_in": "desktop_login",
          "entra": "entraid", "entra_app_id": "entraid_client_id", "entra_tenant_id": "entraid_tenant_id",
          "sso_provider": "sso_library", "graph_tenant": "graph_tenant_id", "enrol": "enroll"}

# Lo que elige una página: en qué pestaña, qué periodo y qué vista; con varias listas en ella, cada una con su nombre
_PAGE = {**dict.fromkeys(("mtab", "ltab", "ftab", "ctab", "rtab"), "tab"),
         **dict.fromkeys(("aperiod", "bperiod", "fperiod", "lperiod", "mperiod", "pperiod", "tperiod", "vperiod", "range"),
                         "period"), "speriod": "period o summary_period",
         **dict.fromkeys(("kview", "nview", "sview", "dview", "lview"), "view o <pestaña>_view"),
         **dict.fromkeys(("dp", "lpage", "apage", "bpage", "cpage"), "<lista>_page"),
         **dict.fromkeys(("lper", "dper_page", "aper_page", "bper_page", "cper_page"), "<lista>_per_page"),
         "dq": "<lista>_q",
         "back": "next (una dirección) o page_key", "before": "before_byte", "seen": "seen_range", "ro": "read_only",
         "rev": "revision", "from_page": "use_form_rules", "live": "typing", "then": "test_after_save", "watch": "id"}

FORBIDDEN: dict[str, dict[str, str]] = {
    "column": {**_DATES, **_IDS, "until": "<qué>_until", "when": "at", "root": "root_key", "location": "location_uid",
                "share": "share_uid", "path": "field (un ajuste) o rel (un archivo)", "n": "<qué>_count",
                "way": "access_method", "agent": "user_agent", "last_agent": "last_user_agent", "batch": "job_id",
                "user": "username o user_id", "disabled_until": "blocked_until", "disabled_note": "blocked_note",
                "disabled_at": "blocked_at", "disabled_by_id": "blocked_by_id", "fold": "<qué>_fold", "folder": "stored_rel",
                "head": "head_hash", "ui": "ui_prefs", "telegram_chat": "telegram_chat_id", "groups": "effective_groups"},
    # Lo que se lee de una dirección o va en su ruta
    "url": {**_IDS, **_PAGE, **dict.fromkeys(("part", "partial", "modal", "rows"), "fragment"), "p": "path", "sub": "path",
    "rel": "path", "root": "address o root_key", "u": "user_uid",
                  "g": "group_uid", "r": "role", "s": "setting", "t": "topic", "w": "id", "v": "version",
                  "fowner": "owner_uid", "person": "user_uid", "who": "q", "which": "lo que sea", "ts": "at"},
    "form": {**_IDS, **_LOGIN, **_PAGE, "p": "path", "p_list": "paths", "sub": "path", "rel": "path",
                   "root": "address o root_key", "dest_root": "dest_address", "sids": "session_ids", "u": "user_uid",
                   "r": "role", "fowner": "owner_uid", "who": "q", "browse_user_uid": "user_uid"},
    # Los campos y parámetros de openapi.yaml
    "api": {**_DATES, **_IDS, "root": "address o root_key", "sub": "path", "rel": "path", "created": "created_at",
            "modified": "modified_at", "dest_root": "destination", "by": "<papel>_by", "is_dir": "type",
            "default": "default_role (el valor de serie de un esquema no es un campo)"},
    "key": {**_DATES, **_IDS, **_LOGIN, "fowner": "owner_uid", "took": "duration_text", "lasted": "duration_seconds",
              "useAs": "use_as", "verify_tls": "tls_verify", "verify_cert": "tls_verify", "secrets_key": "encryption_key",
              "wal": "wal_size", "text_pending": "texts_pending", "pending_bytes": "pending_size", "setting_label": "field_label",
              "opened_percent": "visits_percent", "every_inline": "interval_inline", "acs": "acs_url",
              "newest": "newest_backup o published_version",
              "send_failed": "send_failed_count", "told": "told_count", "noteAny": "note_any", "emptyAny": "empty_any",
              "emptyOnly": "empty_only"},
    "variable": {**_IDS, **_LOGIN, "ecfg": "section", "pcfg": "section", "ts": "at (texto ISO) o mtime (segundos)",
                 "dotted": "field", "css_class": "cls"},
    # Las constantes de un módulo: qué es, y su unidad
    "constant": {"LABELS": "<QUÉ>_LABELS", "TITLES": "<QUÉ>_LABELS", "KEY": "<QUÉ>_KEY", "MAX": "MAX_<QUÉ>", "MIN": "MIN_<QUÉ>",
                  "KEEP": "<QUÉ>_KEPT, <QUÉ>_KEEP_DAYS o UNSET", "TTL": "<QUÉ>_CACHE_SECONDS", "DAYS": "<QUÉ>_DAYS",
                  "RUN_GAP": "RUN_GAP_MINUTES",
                  "CSV_COLUMNS": "EXPORT_COLUMNS", "EXPORT_HEADER": "EXPORT_COLUMNS"},
    # Cómo acaba la constante
    "suffix": {"_MAX": "MAX_<QUÉ>", "_MIN": "MIN_<QUÉ>", "_TTL": "<QUÉ>_CACHE_SECONDS", "_KEEP": "<QUÉ>_KEPT",
              "_GAP": "<QUÉ>_GAP_MINUTES"},
    "attribute": {"data-rel": "data-path", "data-root": "data-address o data-root-key", "data-ts": "data-mtime-text",
                 "data-user": "data-user-uid", "data-place": "data-address"},
    # Un verbo por cosa: borrar es delete; sacar de una lista, remove; vaciarla, clear; purge, solo la papelera
    "function": {**dict.fromkeys(("forget", "forget_caches", "forget_tokens", "clear_clients"), "clear_cache (memoria) "
                                "o invalidate (ha cambiado)"),
                **dict.fromkeys(("purge_before", "purge_old", "purge_older", "purge_events", "purge_history"),
                                "delete_before o delete_<qué>_before"),
                "list_rules": "list_all", "all_links": "list_all", "rows_of": "list_for_user",
                "would_remove": "would_delete", "try_draft": "test_draft", "try_values": "test_draft"},
    "action": {**dict.fromkeys(("audit_purge", "audit_purged", "links_purged", "ip_ban_prune"),
                               "<qué>_cleanup (tarea) o <qué>_cleaned (auditoría)"),
               "webdav_checked": "webdav_tested", "telegram_linked": "telegram_connected",
               "telegram_unlinked": "telegram_disconnected", "mail_app_unlinked": "mail_app_unregistered",
               "search_index": "finder_index", "search_index_cleared": "finder_index_cleared",
               "integrity_mass": "integrity_mass_changed", "integrity_mass_change": "integrity_mass_changed",
               "alert_unsnoozed": "alert_woken", "maintenance_state": "state:maintenance",
               # Lo que ya pasó, en participio; cambiar algo es _updated
               "link_download": "link_downloaded", "link_upload": "link_uploaded", "link_changed": "link_updated",
               "credential_changed": "credential_updated", "ip_ban_changed": "ip_ban_updated",
               "browse_layout_changed": "browse_layout_updated", "preference_changed": "preferences_updated",
               "integrity_download": "integrity_downloaded", "integrity_review": "integrity_quarantined",
               "integrity_read_only": "integrity_set_read_only", "location_read_only": "location_set_read_only",
               "notification_test": "notification_tested",
               "audit_forward_test": "audit_forward_tested", "system_report": "system_report_downloaded",
               "maintenance_run": "maintenance_ran", "db_vacuum": "db_vacuumed", "login_wait": "login_throttled"},
}

# (capa, nombre, dónde): por qué se queda así
EXCEPTIONS: dict[tuple[str, str, str], str] = {
    ("variable", "tid", "src/storageweb/providers/entraid/access_token.py"): "el claim «tid» del token de Microsoft",
    ("function", "forget",
    "src/storageweb/db/repositories/login_failures.py"): "un solo contador deja de contar: ni caché ni lista",
    ("column", "disabled_at", "api_tokens"): "un token en pausa se desactiva y se activa; bloquear es de las cuentas y las IP",
    ("column", "disabled_by_id", "api_tokens"): "lo mismo: quién lo desactivó",
    ("action", "db_vacuum", "src/storageweb/core/database.py"): "la clave de la tarea, no la acción de la auditoría",
    ("action", "integrity_review", "src/storageweb/core/integrity.py"): "la clave del aviso «Por revisar»",
}

# Referencias que no son la clave de otra tabla con su nombre
SAME_PROFILE = "profile"              # las tablas de ajustes repiten el perfil en su clave ajena

Found = set[tuple[str, str, str]]


def schema() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
        conn.executescript(path.read_text(encoding="utf-8"))
    return conn


def _tables(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE "
                                       "'sqlite_%' AND name NOT LIKE 'finder_text%'")]


def _columns() -> Found:
    conn = schema()
    return {("column", column[1], table) for table in _tables(conn)
            for column in conn.execute(f'PRAGMA table_info("{table}")')}


ARGS = re.compile(r"request\.(args|values|form)(?:\.get(?:list)?\(|\[)\s*[\"']([^\"']+)")
ROUTE = re.compile(r"\.(?:route|get|post|put|patch|delete)\(\s*f?[\"'](/[^\"']*)")
FIELD = re.compile(r"<(?:input|select|textarea|button)\b[^>]*?\sname=\"([a-z_]+)\"", re.S)
DATA = re.compile(r"(?<![\w\"'\[-])(data-[a-z][a-z-]*)(?=[\s=>\"])")


def _requests() -> Found:
    found: Found = set()
    for path in (PACKAGE / "web").rglob("*.py"):
        text, where = path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix()
        for source, name in ARGS.findall(text):
            found.add(("form" if source == "form" else "url", name, where))
        for url in ROUTE.findall(text):
            found |= {("url", name, where) for name in re.findall(r"<(?:[a-z]+:)?([a-z_]+)>", url)}
    return found


def _templates() -> Found:
    found: Found = set()
    for path in (PACKAGE / "web" / "templates").rglob("*.html"):
        text, where = re.sub(r"\{#.*?#\}", "", path.read_text(encoding="utf-8"), flags=re.S), path.relative_to(ROOT).as_posix()
        found |= {("form", name, where) for name in FIELD.findall(text)}
        found |= {("attribute", name, where) for name in DATA.findall(text)}
    return found


def _code() -> Found:
    """Los argumentos y variables, las claves de los diccionarios que se escriben enteros, las funciones y las
    acciones de la auditoría y las tareas (textos con forma de nombre)."""
    found: Found = set()
    for path in PACKAGE.rglob("*.py"):
        where = path.relative_to(ROOT).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.arg):
                found.add(("variable", node.arg, where))
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                found.add(("variable", node.id, where))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.add(("function", node.name, where))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in FORBIDDEN["action"]:
                found.add(("action", node.value, where))
            elif isinstance(node, ast.Dict):
                found |= {("key", k.value, where) for k in node.keys
                          if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return found


def _constants() -> Found:
    """Las constantes de cada módulo (en MAYÚSCULAS y sin «_» delante) y cómo acaban."""
    found: Found = set()
    for path in PACKAGE.rglob("*.py"):
        where = path.relative_to(ROOT).as_posix()
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            for name in (t.id for t in targets if isinstance(t, ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]*", t.id)):
                found.add(("constant", name, where))
                found |= {("suffix", end, f"{where}:{name}") for end in FORBIDDEN["suffix"] if name.endswith(end)}
    return found


def _api() -> Found:
    yaml = pytest.importorskip("yaml")
    spec = yaml.safe_load((PACKAGE / "web" / "api" / "openapi.yaml").read_text(encoding="utf-8"))
    found: Found = set()

    def walk(node, where):
        if isinstance(node, list):
            for item in node:
                walk(item, where)
        elif isinstance(node, dict):
            if isinstance(node.get("properties"), dict):
                found.update(("api", name, where) for name in node["properties"])
            if node.get("in") in ("path", "query") and "name" in node:
                found.add(("api", node["name"], where))
            for key, value in node.items():
                walk(value, where)

    for url, item in spec["paths"].items():
        walk(item, url)
    for section, items in spec["components"].items():
        for name, item in items.items():
            walk(item, f"{section}/{name}")
    return found


@functools.lru_cache(maxsize=1)
def names() -> Found:
    """Todos los nombres de todas las capas (se leen una vez)."""
    return _columns() | _requests() | _templates() | _code() | _constants() | _api()


def found() -> Found:
    return {(layer, name, where) for layer, name, where in names()
            if name in FORBIDDEN[layer] and (layer, name, where) not in EXCEPTIONS}


def pending() -> list[tuple[str, str, str]]:
    lines = PENDING.read_text(encoding="utf-8").splitlines()
    return [tuple(line.split("\t")) for line in lines if line and not line.startswith("#")]


def test_no_new_forbidden_names():
    new = sorted(found() - set(pending()))
    assert not new, "nombres que no se usan (ver tests/unit/test_names.py):\n" + "\n".join(
        f"{where}: {name} ({layer}) → {FORBIDDEN[layer][name]}" for layer, name, where in new)


def test_the_pending_list_only_shrinks():
    gone = sorted(set(pending()) - found())
    assert not gone, ("ya arreglados: quítalos de names_pending.txt (python -m tests.unit.test_names):\n"
                      + "\n".join("\t".join(line) for line in gone))


def test_every_exception_is_still_needed():
    assert not [e for e in EXCEPTIONS if e not in names()]


def test_a_setting_has_the_same_name_in_its_form():
    """El campo de un ajuste se llama como él, con «_» (``trash.keep_days`` → ``trash_keep_days``): así el formulario de
    una página, los ajustes y las variables de entorno se leen igual. Los de un método de inicio de sesión empiezan por
    su clave (``pam_service``, como los de un proveedor: ``oidc-<uid>_…``)."""
    tag = re.compile(r"<(?:input|select|textarea)\b(?:[^>{]|\{\{.*?\}\}|\{%.*?%\}|\{)*>", re.S)
    wrong = set()
    for path in (PACKAGE / "web" / "templates" / "admin").rglob("*.html"):
        for found_tag in tag.findall(path.read_text(encoding="utf-8")):
            field = re.search(r"lock\('([a-z_]+(?:\.[a-z_]+)*)'\)", found_tag)
            name = re.search(r'\bname="([a-z_]+)"', found_tag)
            if field and name and name[1] != field[1].removeprefix("auth.").replace(".", "_") \
                    and (field[1], name[1]) not in OTHER_FORM_NAMES:
                wrong.add(f"{path.relative_to(PACKAGE)}: {field[1]} → {name[1]}")
    assert not wrong, "\n".join(sorted(wrong))


def test_every_reference_says_what_it_points_to():
    """Una clave ajena acaba en ``_id`` (apunta a un id) o en ``_uid`` (a un uid)."""
    conn, wrong, known = schema(), [], pending()
    for table in _tables(conn):
        for row in conn.execute(f'PRAGMA foreign_key_list("{table}")'):
            column, target = row[3], row[4] or "id"
            if column != SAME_PROFILE and not column.endswith("_" + target) \
                    and ("column", column, table) not in known:
                wrong.append(f"{table}.{column} → {row[2]}.{target}")
    assert not wrong, "\n".join(wrong)


def test_each_admin_page_has_one_key():
    """La clave de una página es su plantilla en ``admin/settings/`` (la de sus ajustes), y nunca la de una zona: con
    las dos iguales no se sabe de cuál habla ``security`` o ``system``."""
    from storageweb.web import nav
    zones = {zone.key for zone in nav.ZONES}
    assert not zones & set(nav.PAGES)
    templates = PACKAGE / "web" / "templates" / "admin" / "settings"
    pages = [p.key for zone in nav.ZONES for p in zone.pages if p.endpoint == "settings.page"]
    assert pages and [k for k in pages if not (templates / f"{k}.html").is_file()] == []


def test_templates_get_full_names():
    """Lo que una vista pasa a su plantilla dice qué es: nunca con una o dos letras (salvo ``ip``, ``at`` y ``q``) ni en mayúsculas (las
    tablas de textos también son ``<qué>_labels``)."""
    wrong = set()
    for path in sorted((PACKAGE / "web").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "render_template":
                wrong |= {f"{path.relative_to(PACKAGE)}:{node.lineno}: {k.arg}" for k in node.keywords
                          if k.arg and k.arg not in ("ip", "at", "q") and (len(k.arg) <= 2 or k.arg.isupper())}
    assert not wrong, "\n".join(sorted(wrong))


if __name__ == "__main__":                       # quita de la lista lo que ya no está; nunca añade
    now = found()
    kept = [line for line in PENDING.read_text(encoding="utf-8").splitlines()
            if not line or line.startswith("#") or tuple(line.split("\t")) in now]
    PENDING.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
