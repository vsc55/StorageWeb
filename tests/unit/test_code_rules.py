"""Normas de CODING_STANDARDS.md y DESIGN_SYSTEM.md que se miran leyendo el código: los errores que ve la gente, los
registros en inglés, el resultado de la auditoría, los números internos en las direcciones, lo que la CSP o el idioma no
dejan en una plantilla, las ventanas del navegador y lo que solo puede ir a menos (clases ``js-*``, líneas largas)."""
from __future__ import annotations

import ast
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "storageweb"
WEB = SRC / "web"
TRANSLATORS = {"_", "ngettext", "pgettext"}

# Errores con un texto para la gente que no son UserError, y por qué
NOT_USER_ERRORS = {
    ("patterns.py", "PatternError"): "un módulo suelto no usa settings: lo traducen core/files y los ajustes",
}
# Los únicos que van por su número interno en una dirección: no tienen uid (CODING_STANDARDS.md, Rutas y parámetros)
NUMBERED = {"token_id", "offer_id", "passkey_id", "rule_id"}
# Las clases js-* que quedan. Solo se quitan de aquí: lo nuevo que busca un script es un data-*
OLD_HOOKS = set("""
js-add-chat js-confirm js-copy js-delete js-form-error js-local-only js-only js-pw-copy js-pw-generate js-pw-show
js-remove-row js-rename js-reset-field js-rules-text js-stepper js-tabs js-test-username js-try js-upload-folder
""".split())
# Líneas de Python de más de 120 caracteres (src, tests, tools y packaging). Solo baja
LONG_LINES = 3017
LONG_LINES_SLACK = 50           # cuántas menos puede haber antes de que haya que bajar el tope


@lru_cache(maxsize=1)
def _trees() -> dict[str, ast.Module]:
    return {p.relative_to(SRC).as_posix(): ast.parse(p.read_text(encoding="utf-8")) for p in SRC.rglob("*.py")}


@lru_cache(maxsize=1)
def _templates() -> dict[str, str]:
    """Cada plantilla sin sus comentarios (con sus saltos de línea, para dar el número)."""
    found = {}
    for path in (WEB / "templates").rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        found[path.relative_to(WEB / "templates").as_posix()] = re.sub(
            r"\{#.*?#\}|<!--.*?-->", lambda m: "\n" * m.group().count("\n"), text, flags=re.S)
    return found


@lru_cache(maxsize=1)
def _scripts() -> dict[str, str]:
    static = WEB / "static" / "js"
    return {p.relative_to(static).as_posix(): p.read_text(encoding="utf-8") for p in static.rglob("*.js")}


def _name(node) -> str:
    """El último trozo de un nombre: ``locks.LockError`` → ``LockError``."""
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


@lru_cache(maxsize=1)
def _user_errors() -> set[str]:
    """``UserError``, ``ConfigError`` y todo lo que hereda de ellos."""
    bases = {n.name: {_name(b) for b in n.bases} for tree in _trees().values() for n in ast.walk(tree)
             if isinstance(n, ast.ClassDef)}
    found, size = {"UserError", "ConfigError"}, 0
    while size != len(found):
        size = len(found)
        found |= {name for name, parents in bases.items() if parents & found}
    return found


def _hits(texts: dict[str, str], pattern: str) -> list[str]:
    return [f"{name}:{text.count(chr(10), 0, m.start()) + 1}: {m.group().strip()[:80]}"
            for name, text in texts.items() for m in re.finditer(pattern, text)]


def test_what_people_read_is_a_user_error():
    """Un error con un texto traducido hereda de ``UserError`` (o es un ``ConfigError``): quien lo recoge lee
    ``exc.message`` y no puede enseñar por equivocación el de otro error."""
    wrong = []
    for name, tree in _trees().items():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            error = _name(node.exc.func)
            translated = any(isinstance(n, ast.Call) and _name(n.func) in TRANSLATORS for n in ast.walk(node.exc))
            # En minúscula, una función que hace el error (settings/credentials._error)
            allowed = error in _user_errors() or (name, error) in NOT_USER_ERRORS
            if translated and error[:1].isupper() and not allowed:
                wrong.append(f"{name}:{node.lineno}: {error}")
    assert not wrong, "Heredan de UserError (settings/errors.py) los errores que ve la gente:\n" + "\n".join(wrong)


def test_the_message_of_an_error_is_read_from_it():
    """``exc.message``, nunca ``str(exc)``, en los errores que ve la gente. Un ``ConfigError`` sí tiene los dos textos,
    y el técnico es para la API y config.json: solo se mira en las vistas."""
    wrong = []
    for name, tree in _trees().items():
        errors = _user_errors() - (set() if name.startswith("web/views/") else {"ConfigError"})
        for handler in ast.walk(tree):
            if not (isinstance(handler, ast.ExceptHandler) and handler.name and handler.type is not None):
                continue
            caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
            if not {_name(c) for c in caught} & errors:
                continue
            wrong += [f"{name}:{n.lineno}" for n in ast.walk(handler)
                      if isinstance(n, ast.Call) and _name(n.func) == "str" and [_name(a) for a in n.args] == [handler.name]]
    assert not wrong, "Se lee exc.message (o backends.error_text, si puede ser del sistema):\n" + "\n".join(wrong)


def test_logs_are_in_english():
    spanish = re.compile(r"[áéíóúñ¿¡]|\b(el|los|las|del|que|una|con|para|por|falta|pero|está|se|al)\b", re.I)
    wrong = []
    for name, tree in _trees().items():
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args
                    and node.func.attr in ("debug", "info", "warning", "error", "exception", "critical")
                    and _name(node.func.value).lstrip("_") in ("log", "logger")):
                text = "".join(n.value for n in ast.walk(node.args[0])
                               if isinstance(n, ast.Constant) and isinstance(n.value, str))
                if spanish.search(text):
                    wrong.append(f"{name}:{node.lineno}: {text[:80]}")
    assert not wrong, "Los registros van en inglés y sin traducir:\n" + "\n".join(wrong)


def test_the_result_of_an_event_is_ok_or_failed():
    wrong = []
    for name, tree in _trees().items():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and _name(node.func) == "detail_of"):
                continue
            for value in [k.value for k in node.keywords if k.arg == "result"]:
                options = [value.body, value.orelse] if isinstance(value, ast.IfExp) else [value]
                wrong += [f"{name}:{node.lineno}: {o.value}" for o in options
                          if isinstance(o, ast.Constant) and o.value not in ("ok", "failed")]
    assert not wrong, "result es ok o failed (docs/referencia/auditoria.md):\n" + "\n".join(wrong)


def test_addresses_use_the_uid():
    found = {(p.relative_to(SRC).as_posix(), arg) for p in WEB.rglob("*.py") if "devtools" not in p.parts
             for arg in re.findall(r"<int:(\w+)>", p.read_text(encoding="utf-8"))}
    wrong = sorted(f"{name}: {arg}" for name, arg in found if arg not in NUMBERED)
    assert not wrong, "Una dirección lleva el uid, nunca el número interno:\n" + "\n".join(wrong)
    assert {arg for _name_, arg in found} == NUMBERED, "Quita de NUMBERED el que ya no se usa"


def test_templates_have_nothing_inline():
    """La CSP bloquea ``style=`` y ``onclick=``, y ``{% set _ = … %}`` tapa la traducción."""
    wrong = _hits(_templates(), r"<[a-z][^<>]*?\s(?:style|on[a-z]+)=[\"']")
    wrong += _hits(_templates(), r"\{%-?\s*set\s+_\s*=")
    assert not wrong, "\n".join(wrong)


def test_windows_are_the_ones_of_the_app():
    """Ni las del navegador ni un ``<dialog>`` con un aspecto propio (el buscador de Ctrl+K no es una ventana)."""
    native = _hits(_scripts(), r"(?<![\w.$])(?:window\.)?(?:confirm|alert|prompt)\((?!\))")
    own = [f"{name}: {tag[:90]}" for name, text in _templates().items() for tag in re.findall(r"<dialog\b[^>]*>", text)
           if not re.search(r'class="(?:[^"]* )?(?:sw-modal|palette)[ "]', tag)]
    assert not native + own, "SW.confirm, SW.alert o SW.prompt, y <dialog class=\"sw-modal\">:\n" + "\n".join(
        native + own)


def test_every_window_is_built_the_same():
    """La cabecera y el pie comunes, y una de las cuatro anchuras (DESIGN_SYSTEM.md, *Ventanas y preguntas*)."""
    wrong = []
    for name, text in _templates().items():
        for window in re.findall(r'<dialog\b[^>]*class="[^"]*sw-modal.*?</dialog>', text, re.S):
            wrong += [f"{name}: {window[:80]} sin {piece}" for piece in ("modal_head(", "sw-modal-actions")
                      if piece not in window]
    wrong += [f"{hit} a mano" for hit in _hits({**_templates(), **_scripts()}, r'"sw-modal-(?:head|title)"')
              if not hit.startswith(("_ui.html", "common.js"))]
    for path in (WEB / "static" / "css").rglob("*.css"):
        rules = re.findall(r"(?m)^\s*(\.[\w-]+-(?:modal|dialog))\s*\{([^}]*)\}", path.read_text(encoding="utf-8"))
        wrong += [f"{path.name}: {rule} con medidas propias" for rule, body in rules
                  if path.name != "base.css" and re.search(r"(?<![\w-])(?:width|padding)\s*:", body)]
    assert not wrong, "modal_head o SW.modalHead, .sw-modal-actions y una anchura común:\n" + "\n".join(wrong)


def test_no_new_js_classes():
    used = {m for text in _templates().values() for m in re.findall(r"(?<![\w-])js-[a-z][\w-]*", text)}
    assert not used - OLD_HOOKS, f"Lo que busca un script es un data-*, no una clase js-*: {sorted(used - OLD_HOOKS)}"
    assert not OLD_HOOKS - used, f"Ya no se usan: quítalas de OLD_HOOKS: {sorted(OLD_HOOKS - used)}"


def test_long_lines_only_go_down():
    count = sum(len(line) > 120 for folder in ("src", "tests", "tools", "packaging")
                for path in (ROOT / folder).rglob("*.py") for line in path.read_text(encoding="utf-8").splitlines())
    assert count <= LONG_LINES, f"Hay {count} líneas de más de 120 caracteres, y {LONG_LINES} de tope: parte las nuevas"
    assert count >= LONG_LINES - LONG_LINES_SLACK, f"Ya solo hay {count} líneas largas: baja LONG_LINES a ese número"
