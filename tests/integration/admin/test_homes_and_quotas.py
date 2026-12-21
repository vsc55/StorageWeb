"""*Acceso → Carpetas personales* y *Acceso → Cuotas* con el estilo nuevo: la banda y las pestañas, lo que ocupa cada
carpeta (lo último medido, sin recorrer nada), las que aún no se han creado, las propias, de dónde sale la cuota de cada
persona y «Probar con una persona»."""
from __future__ import annotations

import pytest

from storageweb.core import groups, home_folders, quota, storage
from storageweb.web.context import get_db, settings
from tests.helpers import add_user, visible


@pytest.fixture
def app(make_app, tmp_path):
    homes = tmp_path / "homes"
    homes.mkdir()
    (homes / "ana").mkdir()
    app = make_app({"storage": {"home_template": str(homes / "{username}"), "home_quota_mb": 100,
                                "create_home": False}})
    add_user(app, "ana", display_name="Ana García")
    add_user(app, "luis")                                     # sin crear
    pablo = add_user(app, "pablo", home_path=str(tmp_path / "otra"))
    with app.app_context():
        home_folders.people.update(get_db(), pablo, quota_mb=500)
    return app


def _measure(app, username, used):
    """Lo medido de la carpeta de ``username`` (lo que la tarea dejaría en la caché de quota)."""
    with app.app_context():
        cfg = settings()
        user = next(u for u in home_folders.people.list_all(get_db()) if u["username"] == username)
        root = storage.make_root(cfg, "home", username, "", storage.home_path_for(user, cfg), key="home",
                                 quota_mb=storage.home_quota_mb(user, cfg))
        quota._store(root, used, True)


def test_personal_folders_now_and_their_own(app, admin):
    _measure(app, "ana", 95 * quota.MB)
    client, _ = admin
    html = visible(client.get("/admin/settings/storage").get_data(as_text=True))
    assert 'id="homes-band"' in html and "carpetas personales" in html and "en el disco del servidor" in html
    assert "1 por encima del aviso de su cuota" in html
    assert "Las que más ocupan" in html and "Ana García" in html
    assert "Aún sin crear" in html and "luis" in html                    # no existe y no se crea al entrar
    assert "Propias, fuera de la plantilla" in html and "otra" in html   # pablo
    assert "Por ejemplo:" in html                                        # la plantilla resuelta
    for tab in ("Ahora", "Dónde viven", "Cómo se crean", "Propias"):
        assert f"<legend>{tab}</legend>" in html


def test_quotas_say_where_each_one_comes_from(app, admin):
    _measure(app, "ana", 95 * quota.MB)
    with app.app_context():
        team = groups.create_group(get_db(), label="Equipo")
    client, _ = admin
    html = visible(client.get("/admin/settings/quotas").get_data(as_text=True))
    assert 'id="quotas-band"' in html and "Cuotas en vigor" in html and "1 por encima del aviso" in html
    assert "Cómo de llenas están" in html and "De dónde sale la cuota de cada persona" in html
    assert "Puestas a mano" in html and "pablo" in html
    tried = visible(client.get("/admin/settings/quotas?who=pablo").get_data(as_text=True))
    assert "la suya, puesta a mano" in tried
    tried = visible(client.get("/admin/settings/quotas?who=luis").get_data(as_text=True))
    assert "la de todos" in tried
    assert "Ninguna persona" not in tried and team is not None


def test_quota_source_by_group(app):
    with app.app_context():
        cfg = settings()
        user = {"username": "x", "quota_mb": None, "groups": "g1,g2", "external_groups": "", "role": "user"}
        cfg = {**cfg, "storage": {**cfg["storage"], "group_quotas": {"g1": 200, "g2": 300}}}
        assert storage.home_quota_source(user, cfg) == {"mb": 300, "source": "group", "ref": "g2"}
        cfg["storage"]["group_quotas"] = {"g1": 0, "g2": 300}              # 0 en un grupo = sin límite
        assert storage.home_quota_source(user, cfg) == {"mb": 0, "source": "group", "ref": "g1"}
        assert storage.home_quota_source({**user, "quota_mb": 50}, cfg)["source"] == "own"
