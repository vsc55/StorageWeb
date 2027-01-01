"""Las hojas de estilo: cada una de static/css/ está enlazada en base.html (ninguna se queda sin cargar ni se enlaza una
que no existe), y las de archivos (css/files/) y administración (css/admin/) van todas y en su orden: a igual especificidad gana la regla de
después, así que el orden es parte del diseño."""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "storageweb" / "web"
CSS = WEB / "static" / "css"
NOT_LINKED = {"debug.css"}          # la carga debug.js, solo en desarrollo (su dirección va en data-css-url de su <script>)


def _linked() -> list[str]:
    html = (WEB / "templates" / "base.html").read_text(encoding="utf-8")
    return [name for name in re.findall(r"filename='css/([^']+\.css)'", html) if name not in NOT_LINKED]


def test_every_stylesheet_is_linked_and_exists():
    linked = _linked()
    files = sorted(p.relative_to(CSS).as_posix() for p in CSS.rglob("*.css")
                   if p.name not in NOT_LINKED and "vendor" not in p.parts)
    assert sorted(linked) == files
    assert len(linked) == len(set(linked)), "una hoja enlazada dos veces"


def test_stylesheets_in_their_order():
    """base y layout; luego las de archivos (css/files/) y las de administración (css/admin/), cada carpeta por su
    número, seguidas y sin huecos: a igual especificidad gana la regla de después."""
    linked = _linked()
    files = [name for name in linked if name.startswith("files/")]
    admin = [name for name in linked if name.startswith("admin/")]
    assert linked == ["base.css", "layout.css", *files, *admin]
    for group, where in ((files, "css/files/"), (admin, "css/admin/")):
        assert group == sorted(group), f"las de {where}, por su número"
        numbers = [int(Path(name).name.split("-")[0]) for name in group]
        assert numbers == list(range(1, len(group) + 1)), f"{where}: numeradas seguidas, sin huecos ni repetidas"


# --- las escalas (DESIGN_SYSTEM.md: *Letra*, *Medidas y espacios*) ---------------------------------------------------
LETTERS = {11, 12, 13, 14, 15, 16, 18, 20, 22, 26}
BIG_LETTERS = (".error-page-hero", ".mt-service-page-code")          # el número enorme de una página de estado
RADII = {0, 2, 3, 4, 6, 8, 10, 12, 999}
GAPS = {0, 1, 2, 4, 6, 8, 10, 12, 14, 16, 20, 24}
MAX_WIDTHS, MIN_WIDTHS = {640, 760, 1000, 1279, 1500}, {641, 761, 1001, 1280, 1501}
# Un color escrito a mano solo donde tiene que ser siempre el mismo: la página pública de un enlace y sus dibujos (van
# sobre una foto), la foto de la entrada, las miniaturas de los temas y las muestras de color, el fondo blanco de un
# código QR, un vídeo y lo elegido en el editor
FIXED_COLORS = (".links-public", ".brand-link-", ".login-", ".theme-", ".color-swatch", ".mfa-qr",
                ".links-qr", ".viewer-media video", ".editor-text::selection")


def _rules():
    """(hoja, selector, propiedad, valor) de cada declaración, sin comentarios."""
    for name in _linked():
        text = re.sub(r"/\*.*?\*/", "", (CSS / name).read_text(encoding="utf-8"), flags=re.S)
        for selector, body in re.findall(r"([^{};]+)\{([^{}]*)\}", text):
            for part in re.split(r";(?![^(]*\))", body):
                prop, sep, value = part.partition(":")
                if sep:
                    yield name, " ".join(selector.split()), prop.strip(), value.strip()


def _px(value: str) -> list[float]:
    return [float(n) for n in re.findall(r"(?<![\w.-])(\d+(?:\.\d+)?)px", value)]


def test_sizes_follow_the_scales():
    wrong = []
    for name, selector, prop, value in _rules():
        scale = (LETTERS if prop == "font-size" else RADII if prop.endswith("radius")
                 else GAPS if prop in ("gap", "row-gap", "column-gap") else None)
        if scale is None or (prop == "font-size" and any(s in selector for s in BIG_LETTERS)):
            continue
        allowed = scale | {18} if prop == "border-radius" and ".links-public-" in selector else scale   # sus tarjetas, sobre la foto
        fixed = re.sub(r"round\([^()]*\)", "", value)                          # redondeado al punto: cae en la escala
        if any(n not in allowed for n in _px(fixed)) or prop == "font-size" and re.search(r"\d(?:r?em|%)", fixed):
            wrong.append(f"{name}: {selector} {{ {prop}: {value} }}")
    assert not wrong, "fuera de la escala:\n" + "\n".join(wrong)


def test_breakpoints_are_the_common_ones():
    wrong = []
    for name in _linked():
        for query in re.findall(r"@media([^{]+)\{", (CSS / name).read_text(encoding="utf-8")):
            sides = [(MAX_WIDTHS, n) for n in re.findall(r"max-width: (\d+)px", query)]
            sides += [(MIN_WIDTHS, n) for n in re.findall(r"min-width: (\d+)px", query)]
            wrong += [f"{name}: @media{query}" for allowed, n in sides if int(n) not in allowed]
    assert not wrong, "cortes que no son los comunes:\n" + "\n".join(wrong)


def test_colors_come_from_the_variables():
    wrong = [f"{name}: {selector} {{ {prop}: {value} }}" for name, selector, prop, value in _rules()
             if re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(", value) and not prop.startswith("--")
             and "url(" not in value and "shadow" not in prop and not any(s in selector for s in FIXED_COLORS)
             and not re.search(r"color-mix\(.*#000", value)]
    assert not wrong, "colores a mano (van en variables, base.css):\n" + "\n".join(wrong)


def test_important_only_hides():
    wrong = [f"{name}: {selector}" for name, selector, prop, value in _rules()
             if "!important" in value and not (selector == "[hidden]" and prop == "display")]
    assert not wrong, "!important:\n" + "\n".join(wrong)
