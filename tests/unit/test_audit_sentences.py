"""Las frases de la auditoría (core/audit/sentences): cada acción tiene la suya, y ninguna página enseña un código."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from storageweb.core.audit import sentences

ROOT = Path(__file__).resolve().parents[2]


def _row(action, target=None, username="ana", detail=None) -> dict:
    return {"action": action, "target": target, "username": username, "user_uid": None, "detail": detail,
            "at": "2026-12-25T10:00:00+00:00", "level": "info"}


def _said(*args, **kwargs) -> tuple:
    found = sentences.sentence(_row(*args, **kwargs))
    return found["who"], found["text"]


def _documented() -> set[str]:
    """Las acciones de docs/referencia/auditoria.md: las que tienen su nivel (las demás tablas no llevan)."""
    text = (ROOT / "docs" / "referencia" / "auditoria.md").read_text(encoding="utf-8")
    return set(re.findall(r"^\| `([a-z_]+)` \| `(?:debug|info|warning|error|critical)`", text, re.M))


def test_every_action_has_its_sentence():
    documented = _documented()
    assert len(documented) > 150, "no se leen las acciones de la documentación"
    assert documented - set(sentences.SENTENCES) == set(), "acciones sin frase (core/audit/sentences.py)"
    assert set(sentences.SENTENCES) - documented == set(), "frases de acciones que ya no existen"


def test_sentences_can_always_be_filled():
    """Con objeto y sin él, en español: sin huecos a la vista ni marcas de formato."""
    for action, found in sentences.SENTENCES.items():
        always = not isinstance(found, tuple) and "%(target)s" in str(found)      # la que siempre lleva objeto
        for target in ("docs:/a.pdf",) if always else (None, "docs:/a.pdf"):
            who, text = _said(action, target)
            assert text and "%(" not in text and "  " not in text, (action, target, text)
            assert who is None or not text[0].isupper(), (action, text)       # detrás de un nombre, en minúscula
        assert "%(" not in sentences.action_label(action)


@pytest.mark.parametrize(("args", "expected"), [
    (("upload", "home:/Proyectos/a.pdf"), ("ana", "subió Proyectos/a.pdf")),
    (("download", "docs:/a.pdf", "ana", "mode=view"), ("ana", "abrió docs/a.pdf")),
    (("folder_listed", "home:/"), ("ana", "abrió su carpeta personal")),
    (("search", "*:/"), ("ana", "buscó archivos")),
    (("sessions_closed", "*", "root", "count=3"), ("root", "cerró las sesiones de todo el mundo")),
    (("sessions_closed", "*", "root", "count=3 kind=selected"), ("root", "cerró varias sesiones")),
    (("session_closed", "ana"), ("ana", "cerró una de sus sesiones")),              # la suya
    (("session_closed", "ana", "root"), ("root", "cerró una sesión de ana")),
    (("service_closed", "links", "root"), ("root", "cerró «Enlaces para compartir» para todos")),
    (("role_updated", "user", "root"), ("root", "cambió el rol Usuario")),
    # Sin nadie delante, empieza la frase; el nombre de un archivo, tal cual
    (("integrity_changed", "docs:/a.pdf", "system"), (None, "docs/a.pdf cambió fuera de StorageWeb")),
    (("backup_created", "copia.tar.gz", "system"), (None, "Hizo una copia de seguridad")),
    # El nombre que se probó no es de quien lo hizo
    (("login_denied", None, "juan"), (None, "Se rechazó el inicio de sesión de juan")),
    (("login_throttled", None, "juan"), (None, "Inicio de sesión frenado para juan")),
    # Quien abre un enlace no tiene cuenta
    (("link_downloaded", "docs:/a.pdf", None), ("Alguien", "descargó docs/a.pdf con un enlace")),
])
def test_sentences(args, expected):
    assert _said(*args) == expected


def test_an_unknown_action_keeps_its_code():
    assert _said("de_otra_version", "x") == ("ana", "")
    assert sentences.action_label("de_otra_version") == "de_otra_version"
    assert sentences.action_label("upload") == "Subió …"


def test_the_target_can_be_said_another_way():
    """La ficha de una carpeta no repite la carpeta en cada línea, y pinta el objeto aparte."""
    found = sentences.sentence(_row("upload", "docs:/2027/a.pdf"), target="2027/a.pdf")
    assert found["parts"] == [("subió ", False), ("2027/a.pdf", True)]
