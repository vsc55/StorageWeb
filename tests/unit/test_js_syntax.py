"""Cada script de la web (``static/js/``, sin ``vendor/``) se puede leer: un error de sintaxis tumba el script entero de
su página (pasó en admin/vscode-settings.js: un ``});`` de menos y la página de VS Code se quedó sin buscador, sin ficha
de los equipos y sin pestañas de ajustes, sin que lo notara ningún otro test). Lo compila Node (sin ejecutarlo); sin
Node, se salta."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.helpers import node

JS = Path(__file__).resolve().parents[2] / "src" / "storageweb" / "web" / "static" / "js"
NODE = node()

# Compila cada archivo con vm.Script (solo lo lee, no lo ejecuta) y dice los que fallan, con su error
CHECK = """
const fs = require("fs"), vm = require("vm");
const bad = [];
for (const file of JSON.parse(process.argv[1])) {
  try { new vm.Script(fs.readFileSync(file, "utf8"), { filename: file }); }
  catch (err) { bad.push(file + ": " + err.message); }
}
process.stdout.write(JSON.stringify(bad));
"""


@pytest.mark.skipif(not NODE, reason="sin Node 18 o posterior")
def test_every_script_parses():
    files = sorted(str(p) for p in JS.rglob("*.js") if "vendor" not in p.parts)
    assert files
    out = subprocess.run([NODE, "-e", CHECK, json.dumps(files)], capture_output=True, text=True, timeout=60, check=True)
    assert json.loads(out.stdout) == []
