"""Las subidas que no salen quedan en la auditoría (upload_failed): lo que rechaza el servidor y lo que el navegador
da por perdido porque se cortó la conexión (POST /api/uploads/report)."""
from __future__ import annotations

from tests.helpers import last_audit

API = "/api/uploads"


def _post(client, token, url, payload):
    return client.post(url, json=payload, headers={"X-CSRF-Token": token})


def test_what_the_server_refuses_is_audited(app, logged, home):
    client, token = logged
    resp = _post(client, token, API, {"address": "home", "path": "", "name": ".sw-trash", "size": 1})
    assert resp.status_code == 400
    row = last_audit(app, "upload_failed")
    assert row["level"] == "warning" and row["target"] == "home:/.sw-trash" and row["detail"].startswith("status=400 ")
    # Una parte con lo que sobra del tamaño anunciado
    started = _post(client, token, API, {"address": "home", "path": "", "name": "a.bin", "size": 3}).get_json()
    resp = client.put(f"{API}/{started['upload_id']}?offset=0", data=b"demasiado", headers={"X-CSRF-Token": token,
                                                                                   "Content-Type": "application/octet-stream"})
    assert resp.status_code >= 400
    assert last_audit(app, "upload_failed")["target"] == "home:/a.bin"


def test_the_normal_flow_is_not_a_failure(app, logged, home):
    client, token = logged
    assert client.get(f"{API}/no-existe").status_code == 404           # reanudar algo que ya no está
    started = _post(client, token, API, {"address": "home", "path": "", "name": "b.bin", "size": 4}).get_json()
    client.put(f"{API}/{started['upload_id']}?offset=0", data=b"ab", headers={"X-CSRF-Token": token,
                                                                        "Content-Type": "application/octet-stream"})
    again = client.put(f"{API}/{started['upload_id']}?offset=0", data=b"ab", headers={"X-CSRF-Token": token,
                                                                                "Content-Type": "application/octet-stream"})
    assert again.status_code == 409                                     # «sigue desde aquí»
    assert last_audit(app, "upload_failed") is None


def test_the_browser_reports_a_cut_connection(app, logged, home):
    client, token = logged
    started = _post(client, token, API, {"address": "home", "path": "docs", "name": "c.bin", "size": 9})
    assert started.status_code == 404                                   # docs no existe: también auditado
    (home / "docs").mkdir()
    started = _post(client, token, API, {"address": "home", "path": "docs", "name": "c.bin", "size": 9}).get_json()
    assert _post(client, token, f"{API}/report", {"upload_id": started["upload_id"], "reason": "Error de red."}).status_code == 204
    row = last_audit(app, "upload_failed")
    assert row["target"] == "home:/docs/c.bin" and row["detail"] == 'reason=client error="Error de red."' and row["username"] == "ana"
    # Sin la subida (el corte fue al empezar): lo que diga el navegador
    _post(client, token, f"{API}/report", {"address": "home", "path": "docs", "subpath": "Viaje", "name": "d.jpg",
                                           "reason": "x" * 1000})
    row = last_audit(app, "upload_failed")
    assert row["target"] == "home:/docs/Viaje/d.jpg" and len(row["detail"]) <= 230
    # Una subida de otra persona: no se usa su ruta
    other = app.test_client()
    from tests.helpers import signed_in
    other, other_token = signed_in(app, "luis", client=other)
    _post(other, other_token, f"{API}/report", {"upload_id": started["upload_id"], "address": "home", "name": "e.txt", "reason": "r"})
    assert last_audit(app, "upload_failed")["target"] == "home:/e.txt"
