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


# Un icono por verbo: el mismo botón se reconoce igual en toda la web. Lo que empieza por el mismo verbo pero hace otra
# cosa (el texto entero) lleva el suyo
VERB_ICONS = {"Delete": "delete", "Download": "download", "Test": "check-circle", "Try": "check-circle", "Add": "plus", "New": "plus",
              "Create": "plus", "Copy": "copy", "Rename": "rename", "Save": "save", "Restore": "restore", "Run": "sync", "Apply": "check", "Edit": "rename"}
OTHER_ICONS = {"Try again": "sync", "Add to favorites": "star", "Add and register in Entra ID": "microsoft", "Restore the default columns": "reset",
               "Restore to another folder…": "folder", "New recovery codes": "sync", "Save it as a credential": "key"}


def test_one_icon_per_verb():
    seen, wrong = set(), []
    for where, text in _templates():
        found = [(re.findall(r"#i-([\w-]+)", m[1]), re.findall(r'_\("([^"]+)"', m[1]))
                 for m in re.finditer(r"<(?:a|button|summary)\b[^>]*\bbtn\b[^>]*>(.*?)</(?:a|button|summary)>", text, re.S)]
        found += [(re.findall(r"icon='([\w-]+)'", m[1]), re.findall(r'_\("([^"]+)"', m[1]))
                  for m in re.finditer(r"(?:post_button|form_button)\((.*?)\)\s*\}\}", text, re.S)]
        for icons, labels in found:
            if not icons or not labels:
                continue
            verb = labels[0].split()[0].rstrip("…")
            right = OTHER_ICONS.get(labels[0], VERB_ICONS.get(verb))
            if right:
                seen.add(verb)
                if icons[0] != right:
                    wrong.append(f"{where}: «{labels[0]}» lleva {icons[0]}, no {right}")
    assert len(seen) > 10 and not wrong, "\n".join(wrong)
