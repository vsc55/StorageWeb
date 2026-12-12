"""Cada página de ajustes sin ``id`` repetidos (lo que avisa el panel DEV → Accesibilidad): un ``aria-labelledby``, un
``<label for>`` o un ancla ``#…`` con dos destinos apunta al primero, y las tecnologías de apoyo leen el que no es.
Las ``<template>`` no cuentan (se copian después, cada vez a otro sitio)."""
from __future__ import annotations

import re
from collections import Counter

from storageweb.web.views.settings.forms import SECTIONS

TEMPLATE = re.compile(r"<template\b.*?</template>", re.S)
ID = re.compile(r'\sid="([^"]+)"')


def test_settings_pages_have_unique_ids(admin):
    client, _token = admin
    repeated = {}
    for name in SECTIONS:
        resp = client.get(f"/admin/settings/{name}")
        if resp.status_code != 200:
            continue
        ids = Counter(ID.findall(TEMPLATE.sub("", resp.get_data(as_text=True))))
        if dup := sorted(i for i, n in ids.items() if n > 1):
            repeated[name] = dup
    assert not repeated, f"ids repetidos: {repeated}"
