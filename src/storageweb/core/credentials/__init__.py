"""Las credenciales guardadas (*Seguridad → Credenciales*): usuarios, contraseñas, claves y secretos escritos una vez
y usados en varios sitios; cambiarla aquí la cambia en todos. Qué son y cómo se validan: ``settings/credentials.py``.

``uses`` (quién usa cada una y qué secretos escritos a mano se repiten), ``manage`` (crear, cambiar, quitar, enlazar
una ubicación, pasar a credencial lo escrito en una), ``testing`` (probarla en todos los sitios que la usan, también
con valores sin guardar), ``page`` (lo que enseña su página) y ``due`` (cuándo toca cambiarla y su aviso).
"""
from __future__ import annotations

from .due import days_left, due_list, state_of_due
from .manage import (CredentialError, change, clone, create, from_use, items, link, origin_of, place_secret, remove,
                     update)
from .testing import test_uses, test_draft
from .uses import can_link, counts, find, hand_written, offered, places, repeated, uses

__all__ = ["CredentialError", "can_link", "change", "clone", "counts", "create", "days_left", "due_list", "find",
           "from_use", "hand_written", "items", "link", "offered", "origin_of", "place_secret", "places", "remove", "repeated", "state_of_due",
           "test_uses", "test_draft", "update", "uses"]
