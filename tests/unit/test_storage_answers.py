"""Qué errores son que una ubicación no responde (``core/backends/answers.py``), con los de verdad de cada
biblioteca."""
from __future__ import annotations

import errno
import ftplib
import http.client
import socket
import ssl
import urllib.error

import pytest

from storageweb.core.backends.answers import from_library, lost_connection, no_answer

SILENT = [TimeoutError("timed out"), ConnectionResetError(), BrokenPipeError(), EOFError(), socket.gaierror(11001, "x"),
          OSError(errno.EHOSTUNREACH, "no route"), http.client.IncompleteRead(b""), http.client.RemoteDisconnected("x"),
          urllib.error.URLError(TimeoutError()), ssl.SSLEOFError()]
ANSWERS = [FileNotFoundError("a"), PermissionError("a"), OSError(errno.ENOSPC, "full"), ftplib.error_perm("550 no"),
           ftplib.error_temp("450 busy"), ValueError("x"),
           urllib.error.URLError(ssl.SSLCertVerificationError("self-signed"))]


def _wrapped(exc: Exception) -> Exception:
    try:
        try:
            raise exc
        except Exception as cause:
            raise RuntimeError("envuelto") from cause
    except RuntimeError as found:
        return found


@pytest.mark.parametrize("exc", SILENT, ids=lambda e: type(e).__name__)
def test_no_answer(exc):
    assert no_answer(exc) and no_answer(_wrapped(exc))


@pytest.mark.parametrize("exc", ANSWERS, ids=lambda e: type(e).__name__)
def test_an_answer(exc):
    assert not no_answer(exc) and not no_answer(_wrapped(exc))


def test_a_lost_connection_is_not_a_silence_nor_a_refusal():
    for lost in (ConnectionResetError(), BrokenPipeError(), EOFError(), http.client.RemoteDisconnected("x")):
        assert lost_connection(lost) and lost_connection(_wrapped(lost))
    for other in (TimeoutError("timed out"), ConnectionRefusedError(), socket.gaierror(11001, "x"), *ANSWERS):
        assert not lost_connection(other) and not lost_connection(_wrapped(other))


def test_the_libraries():
    paramiko = pytest.importorskip("paramiko")
    botocore = pytest.importorskip("botocore.exceptions")
    azure = pytest.importorskip("azure.core.exceptions")
    smb = pytest.importorskip("smbprotocol.exceptions")
    assert no_answer(paramiko.SSHException("Timeout opening channel."))
    assert not no_answer(paramiko.AuthenticationException("no"))             # ha contestado: la contraseña no vale
    assert no_answer(botocore.EndpointConnectionError(endpoint_url="x", error="x"))
    assert no_answer(botocore.ReadTimeoutError(endpoint_url="x", error="x"))
    assert not no_answer(botocore.ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject"))
    assert no_answer(azure.ServiceRequestError("x")) and no_answer(azure.ServiceResponseTimeoutError("x"))
    assert not no_answer(azure.ResourceNotFoundError("x"))
    assert no_answer(smb.SMBConnectionClosed("x")) and lost_connection(smb.SMBConnectionClosed("x"))
    assert not no_answer(smb.SMBAuthenticationError("x"))
    assert all(map(from_library, (paramiko.SSHException(), azure.AzureError("x"), smb.SMBException(),
                                  ftplib.error_perm())))
    assert not any(map(from_library, (ValueError(), OSError(), KeyError())))
