#!/usr/bin/env python3
"""Genera las páginas de referencia de la documentación a partir del código.

    python tools/gen_docs.py          # regenera los archivos
    python tools/gen_docs.py --check  # falla si algún archivo está desactualizado (CI)

Fuentes únicas de verdad:
    docs/referencia/configuracion.md  <- storageweb.settings (DEFAULTS + fields.FIELDS)
    docs/referencia/cli.md            <- storageweb.cli.build_parser()
    docs/referencia/api.md            <- src/storageweb/web/api/openapi.yaml
    docs/referencia/base-de-datos.md  <- src/storageweb/db/migrations/ (el esquema) + storageweb.db.dictionary (qué es
                                         cada tabla y cada columna)
    docs/referencia/dependencias.md   <- pyproject.toml + requirements/*.txt + tools/deps.py (PURPOSE) + tools/vendor.py
    docs/referencia/openapi.yaml      <- src/storageweb/web/api/openapi.yaml (copia: la publica la documentación;
                                         la del paquete la sirve StorageWeb en /api/v1/openapi.yaml)
"""
from __future__ import annotations

import argparse
import json
import posixpath
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from storageweb import core, i18n  # noqa: E402,F401  (core registra los tipos de ubicación)
from storageweb.db import dictionary  # noqa: E402
from storageweb.db.connection import FINDER_MIGRATIONS_DIR, MIGRATIONS_DIR  # noqa: E402
from storageweb.db.shared import SHARED_MIGRATIONS_DIR  # noqa: E402
from storageweb.settings import location_types  # noqa: E402
from storageweb.settings.env import ENV_ALIASES, env_name  # noqa: E402
from storageweb.settings.fields import FIELDS  # noqa: E402
from storageweb.settings.defaults import DEFAULTS, LEAF_PATHS, RUNTIME_SECTIONS, SECRET_FIELDS, SHARE_FIELDS  # noqa: E402

# La documentación está en español: la ayuda de la CLI se genera con ese catálogo
i18n.set_locale("es")

REF = ROOT / "docs" / "referencia"
JSON = "application/json"
HEADER = "<!-- Generado por tools/gen_docs.py: no editar a mano -->\n\n"


# --------------------------------------------------------------------------- configuración

def config_leaves(tree: dict, prefix: str = "") -> list[tuple[str, object]]:
    """Claves hoja de DEFAULTS: un dict vacío o uno de LEAF_PATHS (como role_mappings, que trae los App Roles)
    cuenta como hoja, un solo ajuste."""
    out = []
    leaves = {".".join(p) for p in LEAF_PATHS}
    for key, value in tree.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict) and value and path not in leaves:
            out.extend(config_leaves(value, f"{path}."))
        else:
            out.append((path, value))
    return out


LOCATION_KEYS = [f"storage.locations[].{f}" for f in ("uid", "label", "description", "type", "quota_exempt", "search_mode", "windows_server",
                                                       "low_space_percent", "credential")]
OPTION_KIND_NAMES = {"text": "texto", "path": "ruta relativa", "server_path": "ruta en el servidor", "url": "URL",
                     "secret": "texto (secreto)", "multiline": "texto de varias líneas (secreto)", "bool": "booleano",
                     "port": "puerto", "limit": "entero"}


def location_keys() -> list[str]:
    """Campos comunes de cada ubicación; los de cada tipo salen de su esquema (render_location_types)."""
    return LOCATION_KEYS


def render_location_types() -> str:
    """Una tabla por tipo de ubicación, a partir del esquema que declara cada backend."""
    out = ["## Tipos de ubicación (`storage.locations[].type`)\n\n",
           "Cada tipo lo declara su backend en `src/storageweb/core/backends/<tipo>.py`. Además de `uid`, "
           "`label` y `type`, cada ubicación lleva las opciones de su tipo. Los secretos nunca se muestran "
           "en la web.\n\n"]
    for schema in sorted(location_types.all_schemas(), key=lambda s: s.type):
        extra = f" Requiere `pip install 'storageweb[{schema.extra}]'`." if schema.extra else ""
        out.append(f"### `{schema.type}`: {schema.short_label}\n\n{schema.doc}{extra}\n\n")
        out.append("| Opción | Tipo | Predeterminado | Obligatoria | Descripción |\n|---|---|---|---|---|\n")
        for o in schema.options:
            default = _md(o.empty) if o.empty not in ("", None, False) else ""
            required = "Sí" if o.required else ""
            out.append(f"| `{o.name}` | {OPTION_KIND_NAMES[o.kind]} | {default} | {required} | {o.doc} |\n")
        out.append("\n")
    return "".join(out)


def documented_keys() -> set[str]:
    return ({p for p, _ in config_leaves(DEFAULTS)} | {f"storage.shares[].{f}" for f in SHARE_FIELDS}
            | set(location_keys()))


def _type(value) -> str:
    return {bool: "booleano", int: "entero", str: "texto", list: "lista", dict: "objeto"}.get(type(value), "—")


def _md(value) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return f"`{text}`"


def render_config() -> str:
    secrets = {".".join(p) for p in SECRET_FIELDS}
    lines = [HEADER, "# Referencia de configuración\n\n",
             "Todas las opciones, con su valor predeterminado y su variable de entorno. Las rutas relativas se "
             "resuelven respecto a la carpeta donde está el `config.json`.\n\n",
             "Cada valor sale de la capa con más prioridad que lo fije, campo a campo: **predeterminado** < "
             "**ajustes web** < **`config.json`** < **variable de entorno**. Lo que fijan `config.json` o una "
             "variable queda bloqueado en la web.\n\n",
             "- **Web**: «Sí» = se puede cambiar desde las páginas de la administración (se aplica al momento) "
             "si no lo fijan `config.json` ni el entorno. «No» = de arranque: solo `config.json` o el entorno, "
             "y requiere reiniciar el servicio.\n",
             "- **Variable**: `STORAGEWEB_` + la ruta en mayúsculas con `__` entre niveles. Las listas y los "
             "objetos van en JSON (las listas de texto también separadas por comas); los booleanos, "
             "`true`/`false`.\n",
             "- Los valores secretos nunca se muestran en la web.\n\n"]
    leaves = config_leaves(DEFAULTS)
    sections: dict[str, list] = {}
    for path, value in leaves:
        sections.setdefault(path.split(".")[0], []).append((path, value))
    titles = {"app_name": "General", "default_locale": "General", "secret_key": "General", "data_dir": "General",
              "database": "General", "durability": "General", "settings_profile": "General",
              "network": "Red (`network`)",
              "maintenance": "Mantenimiento (`maintenance`)", "branding": "Marca (`branding`)",
              "server": "Servidor (`server`)", "session": "Sesión (`session`)",
              "storage": "Almacenamiento (`storage`)", "permissions": "Permisos (`permissions`)",
              "auth": "Autenticación (`auth`)", "security": "Seguridad (`security`)"}
    grouped: dict[str, list] = {}
    for top, items in sections.items():
        grouped.setdefault(titles.get(top, top), []).extend(items)
    for title, items in grouped.items():
        lines.append(f"## {title}\n\n")
        lines.append("| Clave | Tipo | Predeterminado | Web | Variable | Descripción |\n|---|---|---|---|---|---|\n")
        for path, value in items:
            web = "Sí" if path.split(".")[0] in RUNTIME_SECTIONS else "No"
            default = "*(secreto)*" if path in secrets and value else _md(value)
            env = f"`{env_name(path)}`" + "".join(f"<br>`{alias}`" for alias, target in ENV_ALIASES.items()
                                                  if target == path)
            lines.append(f"| `{path}` | {_type(value)} | {default} | {web} | {env} | {FIELDS[path].doc} |\n")
            if path == "storage.shares":
                for field in SHARE_FIELDS:
                    key = f"storage.shares[].{field}"
                    lines.append(f"| `{key}` | | | Sí | | {FIELDS[key].doc} |\n")
            if path == "storage.locations":
                for key in location_keys():
                    lines.append(f"| `{key}` | | | Sí | | {FIELDS[key].doc} |\n")
        lines.append("\n")
    lines.append(render_location_types())
    lines.append("## Ejemplo\n\nEl archivo `config/config.example.json` del repositorio (instalado en "
                 "`/etc/storageweb/config.json` por los paquetes) solo trae lo de arranque y la plantilla de las "
                 "carpetas personales: así lo demás se puede cambiar desde la web.\n")
    return "".join(lines)


# --------------------------------------------------------------------------- CLI

def _usage_of(action: argparse.Action) -> str:
    """Un argumento en la línea de uso: ``<obligatorio>``, ``[<opcional>]`` o ``[--opción VALOR]``."""
    name = action.metavar or action.dest
    if action.option_strings:
        return f"[{action.option_strings[-1]}{'' if action.nargs == 0 else ' ' + name.upper()}]"
    return f"[<{name}>]" if action.nargs == "?" else f"<{name}>"


def _action_name(action: argparse.Action) -> str:
    if action.option_strings:
        name = ", ".join(f"`{o}`" for o in action.option_strings)
        if action.nargs != 0:
            name += f" `{(action.metavar or action.dest).upper()}`"
        return name
    return f"`{action.metavar or action.dest}`"


def _action_help(action: argparse.Action) -> str:
    text = (action.help or "").replace("|", "\\|")
    if action.choices:
        text += f" Valores: {', '.join(f'`{c}`' for c in action.choices)}."
    if action.default not in (None, False, argparse.SUPPRESS) and action.nargs != 0:
        text += f" Predeterminado: `{action.default}`."
    if action.required and action.option_strings:
        text += " Obligatorio."
    return text.strip()


def render_cli() -> str:
    from storageweb.cli import build_parser

    parser = build_parser()
    lines = [HEADER, "# Referencia de la CLI\n\n",
             "Comando `storageweb` (también `python -m storageweb`). En un servidor instalado con paquetes, "
             "usa `sudo storageweb-admin <comando>`, que lo ejecuta como el usuario del servicio y con "
             "`/etc/storageweb/config.json`.\n\n",
             "```text\nstorageweb [--config RUTA] <comando> [opciones]\n```\n\n",
             "## Opciones globales\n\n| Opción | Descripción |\n|---|---|\n"]
    sub_action = None
    for action in parser._actions:  # API estable de argparse
        if isinstance(action, argparse._SubParsersAction):
            sub_action = action
        elif not isinstance(action, argparse._HelpAction):
            lines.append(f"| {_action_name(action)} | {_action_help(action)} |\n")
    lines.append("\n## Comandos\n\n| Comando | Descripción |\n|---|---|\n")
    helps = {a.dest: a.help for a in sub_action._choices_actions}
    for name in sub_action.choices:
        lines.append(f"| [`{name}`](#{name}) | {helps.get(name, '')} |\n")
    for name, sub in sub_action.choices.items():
        lines.append(f"\n### `{name}` {{#{name}}}\n\n{helps.get(name, '')}.\n\n")
        args = [a for a in sub._actions if not isinstance(a, argparse._HelpAction)]
        usage = " ".join([f"storageweb {name}"] + [_usage_of(a) for a in args])
        lines.append(f"```text\n{usage}\n```\n\n")
        if args:
            lines.append("| Argumento | Descripción |\n|---|---|\n")
            for a in args:
                lines.append(f"| {_action_name(a)} | {_action_help(a)} |\n")
    return "".join(lines)


# --------------------------------------------------------------------------- API

# La especificación de la API va en el paquete (la sirve el explorador de /api/v1/docs); se edita ahí
SPEC = ROOT / "src" / "storageweb" / "web" / "api" / "openapi.yaml"


def spec_text() -> str:
    return SPEC.read_text(encoding="utf-8").replace("\r\n", "\n")


def load_openapi() -> dict:
    import yaml

    return yaml.safe_load(spec_text())


def _resolve(spec: dict, obj: dict) -> dict:
    while isinstance(obj, dict) and "$ref" in obj:
        node = spec
        for part in obj["$ref"].lstrip("#/").split("/"):
            node = node[part]
        obj = node
    return obj


def _schema_fields(spec: dict, schema: dict) -> list[tuple[str, str, str]]:
    schema = _resolve(spec, schema)
    required = set(schema.get("required", []))
    out = []
    for name, prop in (schema.get("properties") or {}).items():
        prop = _resolve(spec, prop)
        one_of = [_resolve(spec, p).get("type", "object") for p in prop.get("oneOf", [])]
        kind = prop.get("type", "") or one_of
        if isinstance(kind, list):
            kind = " o ".join(k for k in kind if k != "null") + (" o null" if "null" in kind else "")
        if kind == "array":
            items = _resolve(spec, prop.get("items", {}))
            kind = "lista de " + ("objetos" if "properties" in items else items.get("type", "objetos"))
        if "enum" in prop:
            kind += " (" + ", ".join(map(str, prop["enum"])) + ")"
        out.append((f"`{name}`" + (" *" if name in required else ""), kind, prop.get("description", "")))
    return out


SCOPES = {"read": "lectura", "write": "escritura", "admin": "administración"}
METHODS = ("get", "post", "put", "patch", "delete")
WHERE = {"path": "ruta", "query": "consulta", "header": "cabecera"}


def example_of(spec: dict, node: dict):
    """Un ejemplo de lo que describe ``node`` (un cuerpo o un esquema): el suyo si lo tiene y, si no, el de cada
    campo. Un campo sin ejemplo es uno que solo viene a veces: se queda fuera (``...`` = no hay ejemplo)."""
    node = _resolve(spec, node)
    if "example" in node:
        return node["example"]
    if "schema" in node:
        return example_of(spec, node["schema"])
    if "oneOf" in node:
        return example_of(spec, node["oneOf"][0])
    if node.get("type") == "array":
        item = example_of(spec, node.get("items", {}))
        return ... if item is ... else [item]
    found = {}
    for part in node.get("allOf", []):
        found.update(example_of(spec, part))
    for name, field in node.get("properties", {}).items():
        value = example_of(spec, field)
        if value is not ...:
            found[name] = value
    return found or ...


def _example(spec: dict, media: dict, title: str) -> str:
    """El ejemplo de un cuerpo en JSON, plegado."""
    text = json.dumps(example_of(spec, media), ensure_ascii=False, indent=2)
    return f'??? example "{title}"\n\n    ```json\n' + "".join(f"    {line}\n" for line in text.split("\n")) + \
        "    ```\n\n"


def _operations(spec: dict):
    for path, item in spec["paths"].items():
        for method in METHODS:
            if method in item:
                yield path, method, item[method], item.get("parameters", [])


def _token(op: dict) -> str:
    """El token que necesita la operación: de lectura, de escritura o ninguno."""
    if op.get("security") == []:
        return "no hace falta"
    return SCOPES.get(op.get("x-scope", ""), "")


def _permission(op: dict) -> str:
    perm = op.get("x-permission", "")
    if not perm:
        return "—" if op.get("security") != [] else ""
    return f"`{perm}`" if " " not in perm else perm


# La especificación enlaza la documentación con su dirección completa (se lee también en el explorador de la app y
# en el de GitHub Pages); en referencia/api.md esos enlaces pasan a relativos, para que mkdocs --strict los compruebe
DOCS_URL = "https://vsc55.github.io/StorageWeb/"
_DOCS_LINK = re.compile(re.escape(DOCS_URL) + r"([a-z0-9/_-]+?)/?(#[a-z0-9_-]+)?\)")


def _local_links(text: str) -> str:
    def local(m: re.Match) -> str:
        target = posixpath.relpath(m.group(1) + ".md", "referencia")
        return f"{target}{m.group(2) or ''})"
    return _DOCS_LINK.sub(local, text)


def render_api() -> str:
    spec = load_openapi()
    tags = [t["name"] for t in spec.get("tags", [])]
    ops = list(_operations(spec))
    lines = [HEADER, "# Referencia de la API\n\n", spec["info"]["description"].strip(), "\n\n",
             "Para explorarla con ejemplos en varios lenguajes, el [explorador de la API](explorador.html); para "
             "**probar** las operaciones contra tu servidor, el de tu servidor: `https://tu-servidor/api/v1/docs`.\n\n",
             "La especificación completa está en [`openapi.yaml`](openapi.yaml) (OpenAPI 3.1): se abre en cualquier "
             "herramienta de OpenAPI (Swagger UI, Postman, Insomnia…) y sirve para generar un cliente.\n\n",
             "## Todas las operaciones\n\n",
             "*Token*: el alcance que necesita el token (uno de **escritura** también lee; uno de **administración**, "
             "además, administra). *Permiso*: el del rol y la carpeta de su dueño, ver [Qué permiso pide cada "
             "acción](permisos.md); «—», basta con entrar en la carpeta.\n\n"]
    for tag in tags:
        lines.append(f"**{tag}**\n\n| Operación | Método y ruta | Token | Permiso |\n|---|---|---|---|\n")
        for path, method, op, _params in ops:
            if tag in op.get("tags", []):
                lines.append(f"| [{op['summary']}](#{op['operationId']}) | `{method.upper()} {path}` | "
                             f"{_token(op)} | {_permission(op)} |\n")
        lines.append("\n")
    for tag in tags:
        info = next(t for t in spec["tags"] if t["name"] == tag)
        lines.append(f"\n## {tag}\n\n{info.get('description', '')}\n")   # en blanco antes: si no, otra fila de la tabla
        for path, method, op, path_params in ops:
            if tag in op.get("tags", []):
                lines.append(_render_operation(spec, path, method, op, path_params))
    lines.append("\n`*` = obligatorio.\n")
    return _local_links("".join(lines))


def _render_operation(spec: dict, path: str, method: str, op: dict, path_params: list) -> str:
    lines = [f"\n### {op['summary']} {{#{op['operationId']}}}\n\n`{method.upper()} {path}`\n\n",
             op.get("description", "").strip(), "\n\n"]
    meta = [f"Token: **{_token(op)}**"]
    if op.get("x-permission"):
        meta.append(f"permiso: {_permission(op)}")
    lines.append(" · ".join(meta) + "\n\n")
    params = [_resolve(spec, p) for p in path_params + op.get("parameters", [])]
    if params:
        lines.append("| Parámetro | En | Descripción |\n|---|---|---|\n")
        for p in params:
            lines.append(f"| `{p['name']}`{' *' if p.get('required') else ''} | {WHERE.get(p['in'], p['in'])} | "
                         f"{p.get('description', '')} |\n")
        lines.append("\n")
    body = op.get("requestBody")
    if body:
        for ctype, media in body["content"].items():
            fields = _schema_fields(spec, media.get("schema", {}))
            lines.append(f"Cuerpo (`{ctype}`)" + (":\n\n" if fields else ": datos binarios.\n\n"))
            if fields:
                lines.append("| Campo | Tipo | Descripción |\n|---|---|---|\n")
                lines.extend(f"| {n} | {t} | {d} |\n" for n, t, d in fields)
                lines.append("\n")
            if ctype == JSON:
                lines.append(_example(spec, media, "Ejemplo de petición"))
    answers = []
    lines.append("| Respuesta | Descripción |\n|---|---|\n")
    for code, resp in op["responses"].items():
        resp = _resolve(spec, resp)
        detail = resp["description"]
        content = resp.get("content", {}).get(JSON)
        if content:
            fields = _schema_fields(spec, content["schema"])
            if fields:
                detail += " — " + ", ".join(n.replace(" *", "") for n, _, _ in fields)
        lines.append(f"| `{code}` | {detail} |\n")
        if content and code.startswith("2"):
            answers.append((code, content))
    lines.append("\n")
    lines += [_example(spec, media, f"Ejemplo de respuesta (`{code}`)") for code, media in answers]
    return "".join(lines).rstrip("\n") + "\n"


# --------------------------------------------------------------------------- dependencias

def _tool(name: str):
    """Un programa de tools/ como módulo (deps.py, vendor.py)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"_tools_{name}", ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _only_on(marker: str) -> str:
    """Un marcador de requirements/ en palabras («Linux»)."""
    names = {"win32": "Windows", "linux": "Linux"}
    if not marker:
        return ""
    found = re.findall(r'sys_platform == "(\w+)"', marker)
    return ", ".join(names.get(p, p) for p in found) if found else f"`{marker}`"


def render_dependencies() -> str:
    deps, vendor = _tool("deps"), _tool("vendor")
    proj = deps.project()
    pinned = deps.read("dev")
    vias = deps.vias("dev")
    pypi = "https://pypi.org/project/{}/"

    def row(raw: str) -> str:
        req = deps.Requirement(raw)
        name = deps.canonicalize_name(req.name)
        purpose, without = deps.PURPOSE.get(name, ("", ""))
        version = pinned[name][0] if name in pinned else "—"
        where = _only_on(pinned[name][1]) if name in pinned else ""
        text = purpose + (f" *Solo en {where}.*" if where and "Solo en" not in purpose else "")
        text += f" **Sin ella:** {without[:1].lower()}{without[1:]}" if without else ""
        written = raw.split(";")[0].strip()[len(req.name):].strip()      # el rango tal como está en pyproject.toml
        return f"| [{req.name}]({pypi.format(req.name)}) | {text} | `{written}` | {version} |\n"

    head = "| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |\n|---|---|---|---|\n"
    out = [HEADER, "# Dependencias\n\n",
           "Lo que usa StorageWeb y para qué. `pyproject.toml` declara los **rangos** que se aceptan (es lo que "
           "necesita quien instala el paquete con pip, deb o rpm); el entorno de desarrollo, el CI y la imagen Docker "
           "instalan las versiones **fijadas** en `requirements/`, con el hash de cada archivo, y nada se actualiza "
           "solo: cómo se revisan y se actualizan está en "
           "[Dependencias fijadas](../desarrollo/index.md#dependencias-fijadas).\n\n",
           "## La aplicación\n\nSiempre se instalan.\n\n", head]
    out += [row(r) for r in proj["app"]]
    extras = proj["extras"]
    out.append("\n## Extras opcionales\n\nSe instalan con `pip install 'storageweb[<extra>]'`; la imagen Docker lleva "
               f"{', '.join(f'`{e}`' for e in deps.DOCKER_EXTRAS)}. Cada uno se carga solo al usar lo que lo "
               "necesita.\n\n")
    for name in [e for e in extras if e not in ("dev", "docs")]:
        out += [f"### `{name}`\n\n", head] + [row(r) for r in extras[name]] + ["\n"]
    out.append("## Desarrollo, documentación y construcción\n\nSolo para trabajar en StorageWeb: `dev` (tests), "
               "`docs` (esta documentación) y lo que construye el paquete (`[build-system]`).\n\n")
    out.append(head)
    seen = set()
    for raw in extras.get("dev", []) + extras.get("docs", []) + proj["build"]:
        name = deps.canonicalize_name(deps.Requirement(raw).name)
        if name not in seen:
            seen.add(name)
            out.append(row(raw))
    direct = {deps.canonicalize_name(deps.Requirement(r).name) for r in deps.targets(proj)["dev"]}
    out.append("\n## Las que llegan con otras\n\nNo las pide StorageWeb directamente: las necesita otra dependencia. "
               "También están fijadas (versión y hashes).\n\n| Paquete | Fijada | La pide | Solo en |\n"
               "|---|---|---|---|\n")
    for name in sorted(pinned):
        if name in direct:
            continue
        version, marker, _h = pinned[name]
        who = ", ".join(w for w in vias.get(name, []) if w != "pyproject.toml") or "—"
        out.append(f"| [{name}]({pypi.format(name)}) | {version} | {who} | {_only_on(marker) or '—'} |\n")
    out.append("\n## Bibliotecas JavaScript\n\nCopiadas en `static/vendor/` sin npm (`tools/vendor.py`): versión fija, "
               "huella del paquete comprobada y la de cada archivo, que comprueban los tests. Se ven también en "
               "*Sistema → Información*.\n\n| Biblioteca | Para qué | Versión | Ajuste que la usa | Licencia |\n"
               "|---|---|---|---|---|\n")
    for name, pkg in sorted(vendor.PACKAGES.items()):
        package = pkg.get("registry", name)
        link = f"https://www.npmjs.com/package/{package}"
        field = f"`{pkg['field']}`" if pkg.get("field") else "—"
        out.append(f"| [{name}]({link}) | {pkg.get('purpose', '')} | {pkg['version']} | {field} | "
                   f"{pkg.get('license', '')} |\n")
    return "".join(out)


# --------------------------------------------------------------------------- base de datos

COLUMN_TYPES = {"INTEGER": "entero", "TEXT": "texto", "REAL": "decimal", "BLOB": "binario", "": "texto"}


def empty_database() -> sqlite3.Connection:
    """Una base de datos en memoria con todas las migraciones aplicadas: el esquema de verdad. Las tablas del índice de
    Buscar y las que comparten los procesos, que van en su archivo, están aquí con las demás."""
    conn = sqlite3.connect(":memory:")
    for folder in (MIGRATIONS_DIR, FINDER_MIGRATIONS_DIR, SHARED_MIGRATIONS_DIR):
        for path in sorted(folder.glob("[0-9][0-9][0-9]_*.sql")):
            conn.executescript(path.read_text(encoding="utf-8"))
    return conn


def schema_tables(conn: sqlite3.Connection) -> list[str]:
    """Las tablas del esquema, sin las internas de SQLite ni las que guarda por dentro el índice de texto."""
    return [name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE "
                                             "'sqlite_%' AND name NOT LIKE 'finder_text_%' ORDER BY name")]


def _indexes(conn: sqlite3.Connection, table: str) -> list[tuple[str, list[str], bool, str]]:
    """Los índices de ``table``: nombre, columnas, si no admite repetidos y su origen (``c`` creado, ``u`` de un
    ``UNIQUE``, ``pk`` de la clave)."""
    found = []
    for _seq, name, unique, origin, _partial in conn.execute(f'PRAGMA index_list("{table}")'):
        columns = [row[2] or "expresión" for row in conn.execute(f'PRAGMA index_info("{name}")')]
        found.append((name, columns, bool(unique), origin))
    return sorted(found)


def _foreign_keys(conn: sqlite3.Connection, table: str) -> dict[tuple[str, ...], tuple[str, str]]:
    """Las relaciones de ``table``: sus columnas → a qué tabla van y qué pasa al borrar allí."""
    grouped: dict[int, tuple[list[str], str, str]] = {}
    for row in conn.execute(f'PRAGMA foreign_key_list("{table}")'):
        number, target, column, delete = row[0], row[2], row[3], row[6]
        grouped.setdefault(number, ([], target, delete))[0].insert(0, column)
    return {tuple(columns): (target, delete) for columns, target, delete in grouped.values()}


def _relations(conn: sqlite3.Connection, tables: list[str]) -> str:
    """El diagrama de lo que cuelga de qué: solo las relaciones en las que borrar una fila borra las suyas."""
    lines = set()
    for table in tables:
        for (target, delete) in _foreign_keys(conn, table).values():
            if delete == "CASCADE":
                lines.add(f'    {target} ||--o{{ {table} : ""\n')
    return "```mermaid\nerDiagram\n" + "".join(sorted(lines)) + "```\n\n"


def _render_table(conn: sqlite3.Connection, name: str) -> str:
    table = dictionary.TABLES[name]
    indexes, links = _indexes(conn, name), _foreign_keys(conn, name)
    alone = {columns[0] for _name, columns, unique, origin in indexes if unique and origin == "u" and len(columns) == 1}
    out = [f"### `{name}`\n\n{table.doc}\n\n| Columna | Tipo | Qué es |\n|---|---|---|\n"]
    common = []
    for _cid, column, kind, required, default, key in conn.execute(f'PRAGMA table_info("{name}")'):
        if column in dictionary.COMMON and column not in table.columns:
            common.append(f"`{column}`")
            continue
        notes = [COLUMN_TYPES[kind]]
        if key:
            notes.append("clave")
        elif required:
            notes.append("obligatoria")
        if column in alone:
            notes.append("única")
        if default is not None:
            notes.append(f"`{default}` si no se dice otro")
        target = next((to for columns, (to, _delete) in links.items() if columns == (column,)), "")
        if target:
            notes.append(f"[`{target}`](#{target})")
        out.append(f"| `{column}` | {', '.join(notes)} | {table.columns[column]} |\n")
    out.append("\n")
    if common:
        out.append(f"Y las [comunes](#columnas-comunes): {', '.join(common)}.\n\n")
    together = [columns for _name, columns, unique, origin in indexes if unique and origin != "pk" and len(columns) > 1]
    facts = [f"- **No se repite:** {' + '.join(f'`{c}`' for c in columns)}.\n" for columns in together]
    made = [f"`{index}`" for index, _columns, _unique, origin in indexes if origin == "c"]
    if made:
        facts.append(f"- **Índices:** {', '.join(made)}.\n")
    if table.kept:
        facts.append(f"- **Cuánto dura:** {table.kept[:1].lower()}{table.kept[1:]}\n")
    return "".join(out + facts) + "\n"


def render_database() -> str:
    """El diccionario de datos: el esquema que dejan las migraciones, con las palabras de ``db/dictionary.py``."""
    conn = empty_database()
    try:
        tables = schema_tables(conn)
        version = max(int(path.name[:3]) for path in MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))
        out = [HEADER, "# Base de datos\n\n",
               "Todas las tablas de `storageweb.db` (SQLite) y qué es cada columna. Es el esquema de la versión "
               f"{version}, la última migración (`PRAGMA user_version`). Las que empiezan por `finder_` están en otro "
               "archivo, `storageweb-finder.db`, con su propia cuenta de versiones. Cómo está pensado —nombres, "
               "vacíos, listas y quién cambió cada fila— está en [Datos](../arquitectura/datos.md).\n\n"
               "Con la base de datos en [un servidor](../instalacion/base-de-datos.md) las tablas y las columnas son "
               "las mismas, con los tipos de cada uno. La versión está en la tabla `schema_version`, y MySQL y MariaDB "
               "llevan además `named_locks`, para los bloqueos, y unas columnas ocultas que acaban en `_print`: la "
               "huella de los textos largos que no se pueden repetir. El índice de *Buscar* y lo que comparten los "
               "procesos siguen en sus archivos.\n\n"
               "!!! warning \"No la cambies a mano\"\n"
               "    Mirarla no tiene riesgo si se abre en solo lectura (`sqlite3 -readonly storageweb.db`; en un "
               "servidor, con una cuenta que solo pueda leer). "
               "Cambiarla por fuera se salta las comprobaciones, la auditoría y el cifrado: usa la web, la "
               "[línea de comandos](cli.md) o la [API](api.md).\n\n",
               "| Tema | Tablas |\n|---|---|\n"]
        by_area = {area: [t for t in dictionary.TABLES if dictionary.TABLES[t].area == area and t in tables]
                   for area in dictionary.AREAS}
        out += [f"| {title} | {', '.join(f'[`{t}`](#{t})' for t in by_area[area])} |\n"
                for area, title in dictionary.AREAS.items()]
        out.append("\n## Lo que cuelga de qué\n\nAl eliminar una fila de la izquierda se eliminan las suyas de la "
                   "derecha. Las demás relaciones (quién creó o cambió algo) solo se quedan vacías.\n\n")
        out.append(_relations(conn, tables))
        out.append("## Columnas comunes\n\nSignifican lo mismo en todas las tablas que las llevan. Las fechas de toda "
                   "la base de datos son texto ISO 8601 en UTC, salvo donde se dice otra cosa.\n\n"
                   "| Columna | Qué es |\n|---|---|\n")
        out += [f"| `{column}` | {doc} |\n" for column, doc in dictionary.COMMON.items()]
        out.append("\n")
        for area, title in dictionary.AREAS.items():
            out.append(f"## {title}\n\n")
            out += [_render_table(conn, name) for name in by_area[area]]
        return "".join(out).rstrip("\n") + "\n"
    finally:
        conn.close()


# --------------------------------------------------------------------------- main

TARGETS = {
    REF / "configuracion.md": render_config,
    REF / "cli.md": render_cli,
    REF / "api.md": render_api,
    REF / "openapi.yaml": spec_text,
    REF / "base-de-datos.md": render_database,
    REF / "dependencias.md": render_dependencies,
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="No escribe; falla si hay diferencias")
    args = ap.parse_args(argv)
    stale = []
    for path, render in TARGETS.items():
        content = render()
        current = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.exists() else None
        if current == content:
            continue
        if args.check:
            stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            print(f"actualizado {path.relative_to(ROOT).as_posix()}")
    if stale:
        print("Documentación desactualizada (ejecuta: python tools/gen_docs.py):\n  " + "\n  ".join(stale),
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
