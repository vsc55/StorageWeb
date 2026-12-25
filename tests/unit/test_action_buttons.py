"""Los botones de acción, iguales en todas las plantillas (docs/desarrollo/extender.md, *Guardar, cancelar y eliminar*):
«Cancelar» es un botón normal, después de la acción en una página y antes en una ventana; una sesión se cierra y un token
se revoca con las macros de ``_forms.html``; el rojo solo es para lo que destruye o corta."""
from __future__ import annotations

import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[2] / "src" / "storageweb" / "web" / "templates"
CANCEL = r"""\{\{ _\(["']Cancel["']\) \}\}"""


def _templates():
    for path in sorted(TEMPLATES.rglob("*.html")):
        yield path.relative_to(TEMPLATES).as_posix(), re.sub(r"\{#.*?#\}", "", path.read_text(encoding="utf-8"), flags=re.S)


def test_cancel_is_a_plain_button():
    found, wrong = 0, []
    for where, text in _templates():
        for tag in re.finditer(r"<(?:a|button)\b([^>]*(?:\{\{[^}]*\}\}[^>]*)*)>((?:<svg.*?</svg>)?)" + CANCEL, text):
            found += 1
            # Cancelar una subida en marcha sí corta algo
            if 'id="upload-cancel"' not in tag.group(1) and (re.search(r"btn-(danger|ghost|primary|warn)", tag.group(1)) or tag.group(2)):
                wrong.append(f"{where}: {tag.group(0)[:120]}")
    assert found > 15 and not wrong, wrong


def test_cancel_goes_after_in_a_page_and_before_in_a_window():
    wrong, pages, windows = [], 0, 0
    for where, text in _templates():
        # Una clase calculada (el formulario de la contraseña, en página y en ventana) no se puede leer aquí
        for kind, block in re.findall(r'<div class="(?:(?!if modal)[^"])*\b(form-actions|sw-modal-actions)\b(?:(?!if modal)[^"])*"[^>]*>(.*?)</div>', text, re.S):
            cancel = re.search(CANCEL, block)
            # La acción: el primer botón que envía algo y no es Cancelar (que en una ventana puede ser otro formulario)
            submit = next((b.start() for b in re.finditer(r'<button\b[^>]*type="submit".*?</button>', block, re.S)
                           if not re.search(CANCEL, b.group(0))), -1)
            if not cancel or submit < 0:
                continue
            pages, windows = pages + (kind == "form-actions"), windows + (kind != "form-actions")
            if (cancel.start() > submit) != (kind == "form-actions"):
                wrong.append(where)
    assert pages and windows and not wrong, wrong


def test_sessions_and_tokens_use_the_common_buttons():
    wrong = []
    for where, text in _templates():
        for call in re.finditer(r"(post_button|form_button)\(\s*(?:'[^']*',\s*)?url_for\('([\w.]*(?:session_close|token_revoke|device_revoke))'", text):
            if call.group(2) != "settings.metrics_token_revoke":      # el de leer las métricas, en su tarjeta
                wrong.append(f"{where}: {call.group(2)}")
    assert not wrong, f"con close_session o revoke_token de _forms.html: {wrong}"


def test_red_is_not_for_what_can_be_undone():
    """Lo que se puede deshacer pregunta en naranja (``tone='warn'``) y su botón también es naranja (``btn-warn``)."""
    wrong = []
    for where, text in _templates():
        for call in re.finditer(r"(?:post_button|form_button)\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)", text):
            if "tone='warn'" in call.group(0) and "btn-danger" in call.group(0) and "if m['origin']" not in call.group(0):
                wrong.append(f"{where}: {call.group(0)[:100]}")
    assert not wrong, wrong
