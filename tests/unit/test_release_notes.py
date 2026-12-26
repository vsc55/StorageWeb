"""Notas de la release sacadas del CHANGELOG (tools/release_notes.py)."""
import re

from tests.helpers import ROOT, load_tool

release_notes = load_tool("tools/release_notes.py")

SAMPLE = """# Registro de cambios

## [Sin publicar]

## [0.2.0] - 2026-12-01

### Añadido

- Algo nuevo.

## [0.1.0] - 2026-11-16

- Lo primero.
"""


def test_section_of_a_version_without_the_next_one():
    assert release_notes.notes("0.2.0", SAMPLE) == "### Añadido\n\n- Algo nuevo."
    assert release_notes.notes("0.1.0", SAMPLE) == "- Lo primero."


def test_missing_or_empty_section():
    assert release_notes.notes("0.3.0", SAMPLE) is None
    assert release_notes.notes("Sin publicar", SAMPLE) is None      # vacía
    assert release_notes.notes("0.1", SAMPLE) is None              # no vale un prefijo


def test_cli_fails_without_section(tmp_path, capsys):
    log = tmp_path / "CHANGELOG.md"
    log.write_text(SAMPLE, encoding="utf-8")
    assert release_notes.main(["0.2.0", "--changelog", str(log)]) == 0
    assert "Algo nuevo" in capsys.readouterr().out
    assert release_notes.main(["9.9.9", "--check", "--changelog", str(log)]) == 1


def test_a_long_section_is_cut_at_a_whole_entry():
    body = "Resumen.\n\n### Añadido\n\n" + "".join(f"- Entrada {n}: {'x' * 40}\n" for n in range(20)) + "\n### Corregido\n\n- Última."
    assert release_notes.fit(body, "1.2.0") == body
    for limit in range(300, len(body)):             # se corte por donde se corte
        cut = release_notes.fit(body, "1.2.0", limit)
        kept, more = cut.rsplit("\n\n", 1)
        assert len(cut) <= limit and "/blob/v1.2.0/CHANGELOG.md" in more
        assert body.startswith(kept) and kept.endswith("x" * 40)      # la última, entera, y sin un título suelto


def test_every_version_fits_in_a_github_release():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for version in re.findall(r"^## \[(\d[^\]]*)\]", text, re.MULTILINE):
        assert len(release_notes.fit(release_notes.notes(version, text), version)) <= release_notes.MAX_BODY, version


def test_published_versions_have_notes():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Primera versión publicada" in release_notes.notes("0.1.0", text)
