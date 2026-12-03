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
    with pytest.raises(httpclient.TooLarge):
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
