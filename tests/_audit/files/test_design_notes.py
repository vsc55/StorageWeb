"""Comportamientos de diseño que conviene conocer (las pruebas afirman lo que pasa HOY, no son fallos)."""
from __future__ import annotations

from storageweb.core import accounts
from storageweb.db.repositories import users as users_repo
from storageweb.web.context import get_db
from tests.helpers import PU, S, add_user, update_settings


def test_info_new_account_with_old_name_inherits_home(world):
    """Al eliminar una cuenta sus archivos se conservan (documentado); una cuenta NUEVA con el mismo nombre los
    hereda (su ``home_template`` es la misma ruta). Lo de su papelera (filas por id) no lo ve."""
    luis, tok = world.client("luis")
    (world.home("luis") / "borrado.txt").write_text("PAPELERA-VIEJA", encoding="utf-8")
    assert luis.post("/delete/home/borrado.txt", data={"_csrf": tok}).status_code == 302
    with world.app.app_context():
        accounts.delete_account(get_db(), users_repo.get_by_username(get_db(), "luis"), None)
    add_user(world.app, "luis")
    world._clients.pop("luis", None)
    recreated, _ = world.client("luis")
    assert recreated.get("/download/home/luis.txt").data == b"LUIS"                 # hereda los archivos
    assert "borrado.txt" not in recreated.get("/trash").get_data(as_text=True)     # pero no la papelera


def test_info_read_only_user_still_writes_when_share_open_to_all(world):
    """``share_access``: se escribe si ALGUNA vía lo permite. Con la compartida abierta a todos («*», escritura),
    poner además a luis en ``read_only_users`` no le quita la escritura (documentado en CLAUDE.md/ADR 0011)."""
    update_settings(world.app, storage={"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(world.team), "users": ["*", PU("luis")],
         "read_only_users": [PU("luis")]}]})
    luis, tok = world.client("luis")
    roots = {r["address"]: r for r in luis.get("/roots").get_json()["roots"]}
    assert roots["equipo"]["read_only"] is False
