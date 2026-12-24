"""Los pasos que comparten las aplicaciones: el service principal, los permisos y su consentimiento, los secretos y
su caducidad, el informe de pasos (``_step``/``_note``) y leer una aplicación existente.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import time

from ....clock import utcnow
from ....i18n import _
from . import http
from .http import GRAPH, GRAPH_APP_ID, RegisterError, _message


# Permisos de aplicación de Graph (ids fijos en todos los tenants): nombres de los grupos, estado y grupos de cada
# cuenta (revisión periódica, usuarios con más de 200 grupos, importar personas) y leer la propia aplicación (si
# exige asignación y a quién está asignada: el aviso de Personas → Importar). Solo lectura
GROUP_READ_ALL = "5b567255-7703-4780-807c-7be8301ae99b"


USER_READ_ALL = "df021288-bdef-4463-88db-98f22de89214"


APPLICATION_READ_ALL = "9a5d68dd-52b0-4cc2-bd40-abcf44ac3a30"


DIRECTORY_ROLES = {"Group.Read.All": GROUP_READ_ALL, "User.Read.All": USER_READ_ALL,
                   "Application.Read.All": APPLICATION_READ_ALL}


SECRET_MONTHS = 24       # sin secret_months (el de serie)


def _secret_end(months: int) -> datetime:
    """Cuándo caduca un secreto nuevo (su ``secret_months``; las directivas del tenant pueden pedir menos)."""
    return (utcnow() + timedelta(days=30 * int(months or SECRET_MONTHS))).replace(microsecond=0)


SP_TAGS = ["WindowsAzureActiveDirectoryIntegratedApp"]    # que se vea como aplicación empresarial integrada


def _add_secret(access_token: str, object_id: str, display_name: str, months: int) -> dict:
    """Un secreto nuevo en la aplicación (``addPassword``): ``{client_secret, secret_expires_at}``."""
    expires = _secret_end(months)
    secret = http._graph("POST", f"/applications/{object_id}/addPassword", access_token,
                    {"passwordCredential": {"displayName": display_name, "endDateTime": expires.isoformat()}})
    return {"client_secret": secret.get("secretText", ""),
            "secret_expires_at": secret.get("endDateTime", expires.isoformat())}


def _find_sp(access_token: str, client_id: str) -> str:
    """El id del service principal (la aplicación empresarial) de ``client_id``, o ``""`` si no tiene."""
    sps = http._graph("GET", f"/servicePrincipals?$filter=appId eq '{client_id}'&$select=id", access_token).get("value")
    return sps[0]["id"] if sps else ""


def _ensure_sp(access_token: str, client_id: str, *, lookup: bool = True) -> tuple[str, bool]:
    """El service principal (la aplicación empresarial) de ``client_id``: el que tiene o uno nuevo. ``(id, creado)``.
    Recién creada la aplicación (``lookup=False``) no se busca, y crearlo se reintenta: Graph tarda unos segundos en
    dejar."""
    if lookup:
        found = _find_sp(access_token, client_id)
        if found:
            return found, False
    for attempt in range(5):
        status, data = http._request("POST", f"{GRAPH}/servicePrincipals", token=access_token,
                                body={"appId": client_id, "tags": SP_TAGS})
        if status in (200, 201):
            return data.get("id", ""), True
        if attempt == 4:
            raise RegisterError(_message(data) or f"HTTP {status}")
        time.sleep(2)
    return "", False


def _ensure_access(access_token: str, entraid_app: dict, wanted: list[tuple[str, str]]) -> bool:
    """Añade a la aplicación los permisos de Microsoft Graph de ``wanted`` (``(id, "Role" | "Scope")``) que no tenga,
    sin tocar los demás. True si añadió alguno."""
    access, graph = _graph_access(entraid_app)
    have = {(a.get("id"), a.get("type")) for a in graph["resourceAccess"]}
    missing = [w for w in wanted if w not in have]
    if missing:
        graph["resourceAccess"] += [{"id": i, "type": kind} for i, kind in missing]
        http._graph("PATCH", f"/applications/{entraid_app['id']}", access_token, {"requiredResourceAccess": access})
    return bool(missing)


def _grant_delegated(access_token: str, sp_id: str, graph_sp: str, scopes) -> bool:
    """Consentimiento de administrador, para todos, a los permisos delegados ``scopes``; si ya hay uno, se le suman los
    que falten. True si cambió algo."""
    wanted = list(scopes)
    grants = http._graph("GET", f"/oauth2PermissionGrants?$filter=clientId eq '{sp_id}' and resourceId eq '{graph_sp}'",
                    access_token).get("value") or []
    grant = next((g for g in grants if g.get("consentType") == "AllPrincipals"), None)
    if grant is None:
        http._graph("POST", "/oauth2PermissionGrants", access_token, {
            "clientId": sp_id, "consentType": "AllPrincipals", "resourceId": graph_sp, "scope": " ".join(wanted)})
        return True
    have = (grant.get("scope") or "").split()
    if set(wanted) <= set(have):
        return False
    http._graph("PATCH", f"/oauth2PermissionGrants/{grant['id']}", access_token,
           {"scope": " ".join(sorted(set(have) | set(wanted)))})
    return True


def _note(steps: list[dict] | None, message: str, ok: bool | None = True) -> None:
    """Apunta un paso de registrar o reparar como los resultados de la comprobación (``key``, ``ok``, ``message``): la
    lista que enseña el modal al terminar."""
    if steps is not None:
        steps.append({"key": f"step{len(steps)}", "ok": ok, "message": message})


def _step(warnings: list[str], what: str, action, steps: list[dict] | None = None) -> None:
    """Un arreglo de «Reparar»: si falla, queda en ``warnings`` y se sigue con los demás. Cada uno, en ``steps``."""
    try:
        action()
    except (RegisterError, KeyError, IndexError, TypeError) as exc:
        warnings.append(_("%(what)s: %(error)s", what=what, error=exc))
        _note(steps, _("%(what)s: %(error)s", what=what, error=exc), False)
        return
    _note(steps, what)


def secret_expiry(entraid_app: dict, secret: str) -> str:
    """Cuándo caduca ``secret`` entre los secretos de la aplicación (``passwordCredentials``): Graph guarda sus tres
    primeros caracteres en ``hint``. ``""`` si no es ninguno de ellos."""
    found = [c.get("endDateTime") or "" for c in entraid_app.get("passwordCredentials") or []
             if secret and c.get("hint") and secret.startswith(c["hint"])]
    return max(found) if found else ""


def _read_expiry(entraid_app: dict, secret: str, result: dict) -> None:
    """Para «Reparar»: la caducidad del secreto guardado, leída de la aplicación (si lo hicieron a mano, no se sabía)."""
    expires = secret_expiry(entraid_app, secret)
    if not expires:
        raise RegisterError(_("the saved secret is not among the secrets of the application"))
    result["secret_expires_at"] = expires


def _created_but_failed(client_id: str, exc: Exception) -> RegisterError:
    return RegisterError(_("The application %(client)s was created in Entra ID, but setting it up failed: %(error)s. "
                           "Delete it in the Entra admin center (App registrations) and try again.",
                           client=client_id, error=exc))


def _graph_sp_id(access_token: str) -> str:
    return http._graph("GET", f"/servicePrincipals?$filter=appId eq '{GRAPH_APP_ID}'&$select=id",
                  access_token)["value"][0]["id"]


def _grant_role(access_token: str, sp_id: str, resource_sp: str, role_id: str) -> bool:
    """Concede un permiso de aplicación (consentimiento de administrador). Si ya estaba, no es error.
    Devuelve True si lo ha concedido ahora."""
    status, data = http._request("POST", f"{GRAPH}/servicePrincipals/{sp_id}/appRoleAssignments", token=access_token,
                            body={"principalId": sp_id, "resourceId": resource_sp, "appRoleId": role_id})
    if status in (200, 201):
        return True
    if "already exists" in _message(data).lower():
        return False
    raise RegisterError(_message(data) or f"HTTP {status}")


def _application(access_token: str, client_id: str,
                 fields: str = "requiredResourceAccess,web,optionalClaims,appRoles,passwordCredentials") -> dict:
    found = http._graph("GET", f"/applications?$filter=appId eq '{client_id}'&$select=id,appId,displayName,{fields}",
                   access_token).get("value") or []
    if not found:
        raise RegisterError(_("The application %(client)s does not exist in the tenant of the account that "
                              "signed in.", client=client_id))
    return found[0]


def rotate_secret(access_token: str, client_id: str, *, secret_months: int = SECRET_MONTHS) -> dict:
    """Crea un secreto nuevo en la aplicación existente. El anterior sigue valiendo hasta que caduque."""
    app = _application(access_token, client_id)
    name = f"{app.get('displayName') or 'StorageWeb'} {utcnow():%Y-%m-%d}"
    return _add_secret(access_token, app["id"], name, secret_months)


def _graph_access(entraid_app: dict) -> tuple[list, dict]:
    """``(requiredResourceAccess, la entrada de Microsoft Graph)`` de una aplicación; la de Graph se añade (vacía) a
    la lista si no estaba, para sumarle permisos y enviar la lista entera."""
    access = entraid_app.get("requiredResourceAccess") or []
    graph = next((r for r in access if r.get("resourceAppId") == GRAPH_APP_ID), None)
    if graph is None:
        graph = {"resourceAppId": GRAPH_APP_ID, "resourceAccess": []}
        access.append(graph)
    return access, graph
