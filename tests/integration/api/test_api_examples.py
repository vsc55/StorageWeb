"""Las peticiones de ejemplo de ``openapi.yaml`` se envían tal cual y funcionan: nadie copia un ejemplo que falla."""
import pytest

from tests.helpers import add_user, api_token, load_tool

pytest.importorskip("yaml")
gen_docs = load_tool("tools/gen_docs.py")


@pytest.fixture
def send(make_app, tmp_path):
    """``send(operación, **trozos de la ruta)``: envía su ejemplo con un token de administración y da la respuesta."""
    app = make_app({"security": {"admin_tokens_enabled": True}})
    add_user(app, "root", role="admin")
    add_user(app, "beto")
    client = app.test_client()
    headers = {"Authorization": f"Bearer {api_token(app, 'root', scope='admin', days=30)}"}
    spec = gen_docs.load_openapi()
    operations = {op["operationId"]: (method, path, op) for path, method, op, _params in gen_docs._operations(spec)}
    pending = {name for name, (_m, _p, op) in operations.items()
               if gen_docs.JSON in op.get("requestBody", {}).get("content", {})}

    def call(name: str, change: dict | None = None, **parts):
        method, path, op = operations[name]
        body = {**op["requestBody"]["content"][gen_docs.JSON]["example"], **(change or {})}
        pending.discard(name)
        answer = client.open(path.format(**parts), method=method, headers=headers, json=body)
        assert answer.status_code < 300, f"{name}: {answer.status_code} {answer.get_data(as_text=True)}"
        return answer.get_json(silent=True)

    def put(where: str, data: bytes = b"hola"):
        answer = client.put(f"/api/v1/content/{where}", data=data, headers=headers)
        assert answer.status_code < 300, answer.get_data(as_text=True)
    call.pending, call.put, call.client, call.headers, call.folder = pending, put, client, headers, tmp_path
    return call


def test_request_examples_work(send):
    # Administración: un rol, un grupo que lo da, una persona en él, una carpeta y sus accesos
    send("adminRolesCreate")
    send("adminRolesUpdate", key="editores")
    send("adminRolesDefault")
    group = send("adminGroupsCreate")["uid"]
    user = send("adminUsersCreate")["uid"]
    send("adminUsersUpdate", uid=user)
    send("adminUsersPassword", uid=user)
    send("adminGroupsMemberAdd", uid=group)
    assert send("adminGroupsMembersReplace", uid=group)["added"] == ["beto"]
    folder = send.folder / "equipo"
    folder.mkdir()
    share = send("adminSharesCreate", {"path": str(folder), "access": [
        {"kind": "all", "ref": "*", "access_level": "write"}]})
    send.put("equipo/notas.txt")
    send("adminGroupsAccess", {"shares": {share["uid"]: "read"}}, uid=group)
    send("adminGroupsUpdate", uid=group)
    # Archivos, papelera y enlaces
    for name in ("Proyectos", "Docs"):
        send("createInFolder", {"folder": name}, address="home", path="")
    send("createInFolder", address="home", path="Proyectos")
    for path in ("home/Proyectos/informe.pdf", "home/Proyectos/viejo.pdf", "home/Docs/a.txt"):
        send.put(path)
    send("transfer")
    send("linksCreate")
    send("updateItem", address="home", path="Proyectos/viejo.pdf")
    assert send("uploadStart")["size"] == 10485760
    assert send("zipItems") is None                                     # el ZIP no es JSON
    for path in ("Docs/a.txt", "Proyectos/informe-final.pdf"):
        assert send.client.delete(f"/api/v1/files/home/{path}", headers=send.headers).status_code == 200
    trash = send.client.get("/api/v1/trash", headers=send.headers).get_json()
    send("trashRestore", uid=trash["items"][0]["uid"])
    send("trashEmpty", {"root_key": trash["folders"][0]["root_key"]})
    # Tokens, bloqueos, tareas y ajustes
    offer = send("adminTokensCreate")["offer"]
    assert offer["username"] == "ana"
    tokens = send.client.get("/api/v1/admin/tokens", headers=send.headers).get_json()["tokens"]
    own = next(t["id"] for t in tokens if t["is_current"])
    send("adminIpRulesAdd")
    send("adminUsersBlock", uid=user)
    send("adminServicesClose", service="links")
    send("adminMaintenanceRun")
    send("adminSettingsUpdate")
    send("adminSharesUpdate", uid=share["uid"])
    send("adminTokensUpdate", {"enabled": True}, token_id=own)            # el de esta prueba: en pausa no podría seguir
    send("adminTokensRevoke", token_id=own)
    assert send.pending == {"connectToken"}                             # su código es de un solo uso (test_connect)
