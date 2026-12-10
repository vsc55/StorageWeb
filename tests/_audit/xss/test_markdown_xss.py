"""Auditoría: el Markdown propio no deja salir HTML activo (core/preview/markdown.py), con los resolutores del visor."""
import re

import pytest

from storageweb.core.preview import markdown

PAYLOADS = [
    "<script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    "[x](javascript:alert(1))",
    "[x](JaVaScRiPt:alert(1))",
    "[x]( javascript:alert(1))",
    "[x](java&#x73;cript:alert(1))",
    "[x](data:text/html,<script>alert(1)</script>)",
    "![x](javascript:alert(1))",
    '[x](https://a.com" onmouseover="alert(1))',
    "[x](https://a.com'onmouseover='alert(1))",
    "[x][r]\n\n[r]: javascript:alert(1)",
    '[x][r]\n\n[r]: https://a.com "t" onclick="alert(1)"',
    "`<b>`",
    "```\n</code><script>alert(1)</script>\n```",
    "```mermaid\n</pre><script>alert(1)</script>\n```",
    "# <img src=x onerror=1>",
    "# a\" onclick=\"x",
    "| a | b |\n|---|---|\n| <svg onload=1> | x |",
    "**<i onclick=1>x</i>**",
    "<https://a.com\" onclick=\"x>",
    "<javascript:alert(1)>",
    "[a](<javascript:alert(1)>)",
    "[a](https://a.com) <!-- --><script>1</script>",
    "&lt;script&gt;",
    "\\<script>x",
    "[![x](javascript:1)](javascript:2)",
    "[x](//evil.example/x)",
    "[x](\\evil\\share)",
]


def _resolver(url: str):
    """Como el del visor: http(s)/mailto o una ruta relativa; nada más."""
    if re.match(r"(?i)^(https?:|mailto:)", url):
        return url
    if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) or url.startswith("//"):
        return None
    return "/view/home/" + url


@pytest.mark.parametrize("src", PAYLOADS)
def test_no_html_activo(src):
    html = markdown.render(src, link=_resolver, image=_resolver).html
    low = html.lower()
    bare = re.sub(r'="[^"]*"', '=""', low)           # sin los valores de los atributos (ya entrecomillados)
    assert '"' not in re.sub(r'="[^"]*"', "", re.sub(r">[^<]*<", "><", low)), html   # ningún valor sin cerrar
    assert "<script" not in low, html
    assert not re.search(r"<[a-z][^>]*\son[a-z]+\s*=", bare), html      # ningún atributo on*= dentro de una etiqueta
    assert "javascript:" not in re.sub(r">[^<]*<", "><", low), html     # ni en atributos
    assert "data:text/html" not in re.sub(r">[^<]*<", "><", low), html
    tags = set(re.findall(r"<\s*([a-z0-9]+)", low))
    assert tags <= {"p", "a", "img", "code", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "table",
                    "thead", "tbody", "tr", "th", "td", "ul", "ol", "li", "blockquote", "hr", "br", "div", "span",
                    "del", "input", "sup", "sub", "details", "summary"}, (tags, html)
