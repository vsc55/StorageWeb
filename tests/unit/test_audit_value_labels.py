"""El nombre de los códigos del detalle de la auditoría (core/audit/value_labels): ninguno que escriba StorageWeb
sale sin traducir en la ventana de una entrada. Los códigos se leen del código."""
from __future__ import annotations

import ast
from pathlib import Path

from storageweb.core.audit.value_labels import BY_ACTION, LISTS, REASONS, VALUE_LABELS, name_value
from storageweb.providers.ldap.client import AD_CODES

SRC = Path(__file__).resolve().parents[2] / "src" / "storageweb"
# Las claves que tienen todos sus valores en la tabla
CODED = ("flow", "stage", "mfa", "trigger", "mode", "action", "result", "home", "details")
# Qué argumento de cada error es su código
ERRORS = {"SSOError": 0, "LDAPUnavailable": 0, "PasskeyError": 0, "CeremonyError": 0, "AuthDenied": 1}
# Los de la actividad de un enlace, que tiene su tabla (links.REFUSED_LABELS)
LINK_ONLY = {"revoked", "used_up", "integrity_blocked", "throttled", "too_large", "quota_exceeded"}


def _name(call: ast.Call) -> str:
    return getattr(call.func, "id", getattr(call.func, "attr", ""))


def _texts(node: ast.AST) -> set[str]:
    """Los textos que puede valer una expresión: una constante, o las dos ramas de un «si no»."""
    if isinstance(node, ast.Constant):
        return {node.value} if isinstance(node.value, str) else set()
    if isinstance(node, ast.IfExp):
        return _texts(node.body) | _texts(node.orelse)
    return set().union(*map(_texts, node.values)) if isinstance(node, ast.BoolOp) else set()


def _calls():
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                yield node


def _written(key: str) -> set[str]:
    """Los códigos que se escriben en ``key=`` en los detalles de la auditoría (no en la actividad de un enlace)."""
    writers = {"detail_of", "audit_detail", "new_audit_detail", "revoke", "withdraw"}
    skipped = {id(inner) for call in _calls_cached if _name(call) in ("_record", "record") for inner in ast.walk(call)}
    return {text for call in _calls_cached if _name(call) in writers and id(call) not in skipped
            for k in call.keywords if k.arg == key for text in _texts(k.value)}


_calls_cached = list(_calls())


def test_every_code_has_its_name():
    for key in CODED:
        named = set(VALUE_LABELS[key]).union(*(a.get(key, {}) for a in BY_ACTION.values()))
        assert _written(key) - named == set(), f"códigos de «{key}» sin nombre (core/audit/value_labels.py)"
    assert {"zip", "trash", "forever"} <= _written("mode"), "no se leen los códigos"


def test_every_reason_has_its_name():
    assert {"replaced", "directory", "mfa_requires_token"} <= _written("reason"), "no se leen los motivos"
    errors = {"_".join(text.split()) for call in _calls_cached if len(call.args) > ERRORS.get(_name(call), 99)
              for text in _texts(call.args[ERRORS[_name(call)]])}
    assert {"invalid_nonce", "signature_does_not_verify", "tenant", "service_bind"} <= errors, "no se leen los errores"
    named = set(REASONS).union(*(a.get("reason", {}) for a in BY_ACTION.values()))
    assert (_written("reason") | errors | set(AD_CODES.values())) - named - LINK_ONLY == set(), "motivos sin nombre"


def test_a_list_names_each_one():
    tables = {"fields": {"theme": "Tema", "locale": "Idioma"}, "reason": {"user": "A mano"}}
    assert "fields" in LISTS
    assert name_value("fields", "locale,otro,theme", tables) == "Idioma, otro, Tema"
    assert name_value("fields", "otro,mas", tables) == ""             # nada con nombre: se enseña tal cual
    assert name_value("reason", "user", tables) == "A mano" and name_value("to", "user", tables) == ""
