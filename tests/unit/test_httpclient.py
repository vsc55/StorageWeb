"""El cliente HTTP común (storageweb/httpclient): lo que pasa por su transporte, los cuerpos que arma, que no sigue
redirecciones, el tamaño máximo, los errores sin la dirección entera y que las pruebas no salen a internet."""
from __future__ import annotations

import json

import pytest

from storageweb import httpclient
from tests.helpers import fake_http


def test_json_and_form_bodies_and_headers(monkeypatch):
    seen = []

    def transport(method, url, headers, data, timeout, verify, max_bytes):
        seen.append((method, url, headers, data))
        return httpclient.Response(200, b'{"ok": 1}')

    monkeypatch.setattr(httpclient, "transport", transport)
    assert httpclient.fetch("https://api.example.com/a", json={"x": 1}).json() == {"ok": 1}
    method, _url, headers, data = seen[-1]
    assert method == "POST" and json.loads(data) == {"x": 1}
    assert headers["Content-Type"].startswith("application/json") and headers["User-Agent"].startswith("StorageWeb/")
    httpclient.fetch("https://api.example.com/b", form={"a": "b c"})
    assert seen[-1][3] == b"a=b+c" and seen[-1][2]["Content-Type"] == "application/x-www-form-urlencoded"
    httpclient.fetch("https://api.example.com/c", method="DELETE")
    assert seen[-1][0] == "DELETE" and seen[-1][3] is None


def test_only_http_and_size_limit(monkeypatch):
    with pytest.raises(httpclient.HTTPFailure):
        httpclient.fetch("file:///etc/passwd")
    fake_http(monkeypatch, lambda method, url, body: (200, b"x" * 11))
    with pytest.raises(httpclient.ResponseTooLarge):
        httpclient.fetch("https://api.example.com/big", max_bytes=10)
    assert httpclient.fetch_json("https://api.example.com/big", max_bytes=10) == {"ok": False, "error": "too_large"}


def test_errors_for_data_sources_never_raise(monkeypatch):
    fake_http(monkeypatch, lambda method, url, body: {
        "/missing": (404, {}), "/boom": (500, {}), "/text": (200, b"<html>"), "/good": (200, [1, 2]),
    }.get(url[len("https://api.example.com"):], httpclient.HTTPFailure("api.example.com: no route")))
    assert httpclient.fetch_json("https://api.example.com/missing") == {"ok": False, "error": "not_found", "status": 404}
    assert httpclient.fetch_json("https://api.example.com/boom")["error"] == "http"
    assert httpclient.fetch_json("https://api.example.com/text") == {"ok": False, "error": "not_json"}
    assert httpclient.fetch_json("https://api.example.com/good") == {"ok": True, "data": [1, 2]}
    assert httpclient.fetch_json("https://api.example.com/none")["error"] == "unreachable"


def test_request_says_what_the_server_said_and_never_follows_a_redirect(monkeypatch):
    fake_http(monkeypatch, lambda method, url, body: {
        "https://api.telegram.org/botX/x": (400, {"ok": False, "description": "chat not found"}),
        "https://example.com/moved": (301, b""),
    }[url])
    with pytest.raises(httpclient.HTTPFailure, match="HTTP 400: chat not found"):
        httpclient.request("https://api.telegram.org/botX/x")
    # Una redirección llega como su código (el transporte de verdad no la sigue: tls.NoRedirect)
    assert httpclient.fetch("https://example.com/moved").status == 301


def test_the_tests_never_reach_internet():
    """``tests/conftest.no_internet``: lo de fuera, «inalcanzable» (sin tocar la red)."""
    with pytest.raises(httpclient.HTTPFailure, match="no internet in the tests"):
        httpclient.fetch("https://pypi.org/pypi/flask/json")
    assert httpclient.fetch_json("https://api.osv.dev/v1/querybatch", json={})["error"] == "unreachable"


def test_the_tls_context_is_made_once(tmp_path, monkeypatch):
    """Hacer un contexto TLS carga los certificados del sistema (en Windows, ~200 ms y sin paralelismo): se reusa, con
    y sin comprobar el certificado por separado, y se rehace si cambia el fichero de la CA propia o pasa su tiempo."""
    import os
    import ssl

    from storageweb import tls
    pem = _any_ca()
    monkeypatch.setattr(tls, "_contexts", {})
    made = []
    real = ssl.create_default_context
    monkeypatch.setattr(tls.ssl, "create_default_context", lambda **kw: made.append(kw) or real(**kw))
    checked = tls.client_context()
    assert tls.client_context() is checked and len(made) == 1
    loose = tls.client_context(False)
    assert loose is not checked and loose.verify_mode == ssl.CERT_NONE and not loose.check_hostname
    assert checked.verify_mode == ssl.CERT_REQUIRED and len(made) == 2
    # Una CA propia: la misma mientras el fichero no cambie
    ca = tmp_path / "ca.pem"
    ca.write_text(pem, encoding="ascii")
    own = tls.client_context(True, str(ca))
    assert tls.client_context(True, str(ca)) is own and len(made) == 3
    os.utime(ca, ns=(1, 1))
    assert tls.client_context(True, str(ca)) is not own and len(made) == 4
    assert sum(1 for key in tls._contexts if key[1] == str(ca)) == 1          # el viejo, fuera
    # Pasado su tiempo, se rehace (el almacén del sistema puede haber cambiado)
    monkeypatch.setattr(tls, "CONTEXT_CACHE_SECONDS", 0)
    assert tls.client_context() is not checked
    # Un cliente WebDAV vive en la caché de clientes: pide el contexto en cada petición, no lo guarda
    from storageweb.core.backends.webdav import WebDAVClient
    dav = WebDAVClient({"url": "https://dav.example/"})
    assert dav.context is not dav.context and dav.context.verify_mode == ssl.CERT_REQUIRED
    assert WebDAVClient({"url": "https://dav.example/", "tls_verify": False}).context.verify_mode == ssl.CERT_NONE


def _any_ca() -> str:
    """Un certificado de CA cualquiera, de los del sistema (en PEM)."""
    import ssl
    for cert in ssl.create_default_context().get_ca_certs(binary_form=True):
        return ssl.DER_cert_to_PEM_cert(cert)
    pytest.skip("sin certificados de CA en el sistema")


def test_a_cut_answer_is_no_answer():
    """Una respuesta que se corta a medias (``IncompleteRead`` de ``http.client``, que no es un ``OSError``) es
    :class:`HTTPFailure`, como no tener respuesta: quien pregunta la trata igual (p. ej. el sondeo del código de
    dispositivo de Microsoft sigue esperando en vez de dar un error 500)."""
    import socket
    import threading

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def answer():
        for _ in range(2):
            conn, _addr = server.accept()
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\nContent-Type: application/json\r\n\r\n{\"a\"")
            conn.close()
    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    try:
        with pytest.raises(httpclient.HTTPFailure):
            httpclient.fetch(f"http://127.0.0.1:{server.getsockname()[1]}/", timeout=5)
        assert httpclient.fetch_json(f"http://127.0.0.1:{server.getsockname()[1]}/")["error"] == "unreachable"
    finally:
        thread.join(5)
        server.close()


def test_a_huge_2xx_still_delivers_a_notice(monkeypatch):
    """Teams y el webhook no usan la respuesta: un 2xx de más de lo que se lee es «entregado» (si no, el aviso se
    volvería a enviar); un error grande sigue siendo un error. Lo que sí usa la respuesta, demasiado grande, falla."""
    from storageweb.providers import msteams, webhook
    fake_http(monkeypatch, lambda method, url, body: (200, b"x" * (httpclient.IGNORED_BYTES + 10)))
    assert msteams.post("https://flow.example.com/hook", {"type": "AdaptiveCard"}) == "Teams"
    assert webhook.post("https://hook.example.com/in", {"kind": "test"}, kind="test") == "hook.example.com"
    with pytest.raises(httpclient.ResponseTooLarge) as exc:
        httpclient.fetch("https://hook.example.com/in", max_bytes=10)
    assert exc.value.status == 200
    fake_http(monkeypatch, lambda method, url, body: (500, b"x" * (httpclient.IGNORED_BYTES + 10)))
    with pytest.raises(webhook.WebhookError):
        webhook.post("https://hook.example.com/in", {"kind": "test"}, kind="test")
