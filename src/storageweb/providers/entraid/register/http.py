"""Las peticiones a Microsoft (Graph y login): la única puerta a la red del registro. Los tests sustituyen
``_request`` o ``_graph`` aquí; el resto del paquete los llama por este módulo (``http._graph(...)``).
"""
from __future__ import annotations

import urllib.parse

from .... import httpclient
from ....i18n import _
from ...base import SSOError
from .. import oauth2


GRAPH = "https://graph.microsoft.com/v1.0"


GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"


TIMEOUT = 20


def portal_url(client_id: str) -> str:
    """La aplicación en el Centro de administración de Entra (Registros de aplicaciones → la aplicación)."""
    return ("https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade"
            f"/~/Overview/appId/{urllib.parse.quote(client_id, safe='')}")


class RegisterError(Exception):
    pass


def _request(method: str, url: str, *, token: str | None = None, form: dict | None = None,
             body: dict | None = None, timeout: float = TIMEOUT) -> tuple[int, dict]:
    """Petición HTTP que devuelve (estado, JSON). Los errores HTTP no lanzan: devuelven su cuerpo. Todas las de
    Entra ID y Microsoft Graph pasan por aquí (y aquí, por :mod:`storageweb.httpclient`: sin redirecciones, con
    tiempo máximo); sin respuesta, :class:`RegisterError`.

    La URL se codifica aquí: las consultas de Graph llevan espacios y comillas (``$filter=appId eq '…'``), y
    Python 3.14 rechaza las URLs con espacios. Lo ya codificado (``%xx``) y los separadores se respetan."""
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        answer = httpclient.fetch(url, method=method, form=form, json=body if form is None else None,
                                  headers=headers, timeout=timeout)
    except httpclient.HTTPFailure as exc:
        raise RegisterError(_("Could not contact Microsoft: %(error)s", error=exc)) from exc
    if 300 <= answer.status < 400:
        # No se sigue (httpclient nunca sigue redirecciones) y no es una respuesta de la API: sin cuerpo, el sondeo del
        # código de dispositivo la tomaría por «sin token» y daría el flujo por acabado
        redirect = f"HTTP {answer.status} (redirect)"
        raise RegisterError(_("Could not contact Microsoft: %(error)s", error=redirect))
    if not answer.body:
        return answer.status, {}
    try:
        return answer.status, answer.json()
    except ValueError as exc:
        if answer.ok:
            raise RegisterError(_("Could not contact Microsoft: %(error)s", error="not JSON")) from exc
        return answer.status, {"error": {"message": answer.body[:300].decode("utf-8", "replace")}}


def _message(data: dict) -> str:
    err = data.get("error")
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or "")
    return str(data.get("error_description") or err or "")


def _graph(method: str, path: str, token: str, body: dict | None = None, ok=(200, 201, 204)) -> dict:
    status, data = _request(method, f"{GRAPH}{path}", token=token, body=body)
    if status not in ok:
        raise RegisterError(_message(data) or f"HTTP {status}")
    return data


def _claims(access_token: str) -> dict:
    """Claims del token (sin verificar firma: solo se usan tid y oid para llamar a Graph)."""
    try:
        return oauth2.decode_jwt_claims(access_token)
    except SSOError:
        return {}
