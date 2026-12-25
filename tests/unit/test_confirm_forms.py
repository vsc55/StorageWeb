"""Un botón que pregunta antes (``data-confirm``) y envía OTRO formulario (``form_button`` de _forms.html, o un
``<button form="…">`` escrito a mano) solo pregunta si ese formulario lleva ``class="js-confirm"``: sin ella, common.js
no lo vigila y la acción se hace sin preguntar (pasó con *Revocar el token* de *Seguridad → VS Code → Conexión*)."""
from __future__ import annotations

import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[2] / "src" / "storageweb" / "web" / "templates"


def _forms_and_asks():
    forms: dict[str, bool] = {}
    asks: list[tuple[str, str]] = []
    for path in TEMPLATES.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        where = path.relative_to(TEMPLATES).as_posix()
        for tag in re.finditer(r"<form\b[^>]*>", text):
            found = re.search(r'\bid="([^"{]+)"', tag.group(0))
            if found:
                forms[found.group(1)] = forms.get(found.group(1), False) or "js-confirm" in tag.group(0)
        for call in re.finditer(r"form_button\(\s*'([^']+)'(.*?)\)\s*(?:-?\}\}|%\})", text, re.S):
            if "confirm=" in call.group(2):
                asks.append((call.group(1), where))
        for call in re.finditer(r"revoke_token\([^\n]*form_id='([^']+)'", text):       # siempre pregunta
            asks.append((call.group(1), where))
        for button in re.finditer(r"<button\b[^>]*>", text):
            target = re.search(r'\bform="([^"{]+)"', button.group(0))
            if target and "data-confirm=" in button.group(0):
                asks.append((target.group(1), where))
    return forms, asks


def test_buttons_that_ask_target_a_form_that_asks():
    forms, asks = _forms_and_asks()
    assert asks, "no encontró ningún botón que pregunte: ¿cambió form_button?"
    wrong = sorted({f"{form} ({where})" for form, where in asks if form in forms and not forms[form]})
    assert not wrong, f"formularios sin class=\"js-confirm\": sus botones no preguntan: {wrong}"


TONES = {"danger", "warn", "info"}


def test_confirm_tones_are_the_known_ones():
    """``tone=`` de ``post_button``/``form_button`` y ``data-confirm-tone``: solo los que dibuja common.js."""
    used = []
    for path in TEMPLATES.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        where = path.relative_to(TEMPLATES).as_posix()
        for call in re.finditer(r"(?:post|form)_button\((.*?)\)\s*(?:-?\}\}|%\})", text, re.S):
            used += [(tone, where) for tone in re.findall(r"\btone='([^']*)'", call.group(1))]
        used += [(tone, where) for tone in re.findall(r'data-confirm-tone="([^"{]*)"', text)]
    assert {tone for tone, _where in used} >= {"warn", "info"}, "¿cambió cómo se dice el tono?"
    assert not [u for u in used if u[0] not in TONES]
