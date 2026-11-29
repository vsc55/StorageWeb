"""Modo depuración del JavaScript (static/js/debug.js): solo con «serve --dev» (Flask en depuración) la página lleva
lo que sabe el servidor y la cabecera Server-Timing; en producción, nada (la versión no se enseña)."""
from __future__ import annotations

import json
import re

from storageweb import __version__


def _debug_block(html: str):
    match = re.search(r'<script type="application/json" id="sw-debug">(.*?)</script>', html, re.S)
    return json.loads(match.group(1)) if match else None


def test_nothing_in_production(app, logged):
    client, _token = logged
    resp = client.get("/f/home/")
    html = resp.get_data(as_text=True)
    assert _debug_block(html) is None and "js/debug.js" not in html and "Server-Timing" not in resp.headers


def test_in_development_the_page_says_what_the_server_knows(app, logged):
    client, _token = logged
    app.debug = True
    try:
        resp = client.get("/f/home/")
    finally:
        app.debug = False
    info = _debug_block(resp.get_data(as_text=True))
    assert info["version"] == __version__ and info["endpoint"] == "files.browse"
    assert info["user"]["username"] == "ana" and "download" in info["user"]["permissions"]
    assert info["locale"] == "es" and info["server_ms"] >= 0
    assert "js/debug.js" in resp.get_data(as_text=True)
    assert resp.headers["Server-Timing"].startswith("app;dur=")
