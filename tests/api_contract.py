"""Cada respuesta de la API que pide un test es como la describe ``openapi.yaml``: el código, los campos y sus tipos.

Lo engancha ``make_app`` a cada app de prueba (:func:`attach`), así que todos los tests de la API lo comprueban sin
hacer nada: un campo que cambia de nombre en el código y no en la descripción (o al revés) hace fallar el primero que
lo pida. Solo entiende lo que usa nuestra descripción de JSON Schema; no hace falta otra dependencia."""
from __future__ import annotations

import functools
import re
from pathlib import Path

SPEC = Path(__file__).resolve().parents[1] / "src" / "storageweb" / "web" / "api" / "openapi.yaml"
BLUEPRINTS = ("api_v1", "api_v1_admin")
# Los que puede responder cualquier operación (lo dice la introducción de openapi.yaml, «Errores»)
ANYWHERE = (400, 403, 503)
ERROR = {"$ref": "#/components/schemas/Error"}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


@functools.lru_cache(maxsize=1)
def spec() -> dict | None:
    try:
        import yaml
    except ImportError:                          # sin las herramientas de desarrollo no se comprueba
        return None
    return yaml.load(SPEC.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


def _resolve(node: dict) -> dict:
    while "$ref" in node:
        target = spec()
        for part in node["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        node = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
    return node


def _is(value, kind: str) -> bool:
    if kind in ("integer", "number"):
        return isinstance(value, int if kind == "integer" else (int, float)) and not isinstance(value, bool)
    return isinstance(value, TYPES[kind])


def _merged(schema: dict) -> dict:
    """Un ``allOf`` como un solo objeto."""
    schema = _resolve(schema)
    if "allOf" not in schema:
        return schema
    whole = {**schema, "properties": dict(schema.get("properties", {})), "required": list(schema.get("required", []))}
    for part in map(_merged, whole.pop("allOf")):
        whole["properties"] = {**part.get("properties", {}), **whole["properties"]}
        whole["required"] += part.get("required", [])
        whole.setdefault("type", part.get("type", "object"))
    return whole


def problems(value, schema: dict, where: str = "") -> list[str]:
    schema = _merged(schema)
    here = where or "(respuesta)"
    for choice in ("oneOf", "anyOf"):
        if choice in schema:
            tried = [problems(value, option, where) for option in schema[choice]]
            return [] if [] in tried else min(tried, key=len)
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds and not any(_is(value, kind) for kind in kinds):
        return [f"{here}: es {type(value).__name__} y no {' o '.join(kinds)}"]
    if "enum" in schema and value not in schema["enum"] and value is not None:
        return [f"{here}: {value!r} no está entre {schema['enum']}"]
    found = []
    if isinstance(value, dict):
        fields, others = schema.get("properties", {}), schema.get("additionalProperties")
        found += [f"{where}.{name}: falta".lstrip(".") for name in schema.get("required", []) if name not in value]
        for name, item in value.items():
            path = f"{where}.{name}".lstrip(".")
            if name in fields:
                found += problems(item, fields[name], path)
            elif isinstance(others, dict):
                found += problems(item, others, path)
            elif fields and not others:
                found.append(f"{path}: no está descrito")
    elif isinstance(value, list) and "items" in schema:
        for item in value:
            found += problems(item, schema["items"], f"{where}[]")
    return list(dict.fromkeys(found))


def _path_of(rule: str) -> str:
    """La ruta de Flask, como la escribe ``openapi.yaml`` (igual que ``test_docs.test_openapi_matches_routes``)."""
    path = re.sub(r"<(?:[a-z]+:)?([a-z_]+)>", r"{\1}", rule.replace("<path:sub>", "{path}"))
    return path + "{path}" if path.endswith("/{address}/") else path


def check(method: str, rule: str, response) -> list[str]:
    operation = spec()["paths"].get(_path_of(rule), {}).get(method.lower())
    if operation is None:
        return []                                # las rutas que faltan las mira test_docs
    answers = operation.get("responses", {})
    answer = answers.get(str(response.status_code)) or answers.get("default")
    if answer is None and response.status_code not in ANYWHERE:
        return [f"responde {response.status_code} y no está descrito"]
    if not response.is_json:
        return []
    kind = _resolve(answer or {}).get("content", {}).get("application/json")
    if kind is None and response.status_code < 400:
        return ["responde JSON y no está descrito"]
    return problems(response.get_json(), (kind or {}).get("schema", ERROR))


def attach(app) -> None:
    from flask import request

    @app.after_request
    def _contract(response):
        if request.blueprint in BLUEPRINTS and request.url_rule and request.method != "HEAD" and spec():
            wrong = check(request.method, request.url_rule.rule, response)
            assert not wrong, f"{request.method} {request.url_rule.rule} → {response.status_code}: " + "; ".join(wrong)
        return response
