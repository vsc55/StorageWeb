"""Si una ubicación ha contestado o no: de qué clase es el fallo de una operación, con la biblioteca que sea.

«No existe», «no tienes permiso» o «no cabe» son respuestas. No poder conectar, agotar la espera o quedarse sin conexión
a mitad, no: la ubicación no responde (:class:`~.base.UnreachableError`), y con eso se decide si se la deja descansar
(``gate.py``). Las bibliotecas son opcionales: sus errores se reconocen por el nombre, sin importarlas.
"""
from __future__ import annotations

import errno
import http.client
import socket
import ssl
from collections.abc import Iterator

LIBRARIES = {"azure", "boto3", "botocore", "ftplib", "http", "paramiko", "s3transfer", "smbclient", "smbprotocol",
             "spnego", "ssl", "urllib", "urllib3"}
# El nombre exacto (``SSHException``: sus subclases son respuestas, como una contraseña mala) o el de una clase de arriba
SILENT_EXACT = {("paramiko", "SSHException")}
SILENT_BASES = {("azure", "ServiceRequestError"), ("azure", "ServiceResponseError"), ("azure", "IncompleteReadError"),
                ("botocore", "ConnectionError"), ("botocore", "HTTPClientError"), ("botocore", "IncompleteReadError"),
                ("smbprotocol", "SMBConnectionClosed"), ("urllib3", "HTTPError")}
SILENT_CODES = {getattr(errno, name) for name in (
    "ECONNABORTED", "ECONNREFUSED", "ECONNRESET", "EHOSTDOWN", "EHOSTUNREACH", "ENETDOWN", "ENETRESET", "ENETUNREACH",
    "ENOTCONN", "EPIPE", "ETIMEDOUT") if hasattr(errno, name)}
SILENT_WINDOWS_CODES = {121, *range(10050, 10066)}         # ERROR_SEM_TIMEOUT y los de WinSock


def _library(cls: type) -> str:
    return cls.__module__.partition(".")[0]


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """El error y los que lo causaron: las bibliotecas envuelven los suyos."""
    seen: set[int] = set()
    pending: list[object] = [exc]
    while pending:
        each = pending.pop()
        if not isinstance(each, BaseException) or id(each) in seen:
            continue
        seen.add(id(each))
        yield each
        pending += [each.__cause__, None if each.__suppress_context__ else each.__context__,
                    getattr(each, "reason", None)]                      # URLError


def _is_silence(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError, EOFError, socket.gaierror, ssl.SSLEOFError, ssl.SSLZeroReturnError,
                        http.client.IncompleteRead, http.client.BadStatusLine)):
        return True
    if isinstance(exc, OSError) and (exc.errno in SILENT_CODES
                                     or getattr(exc, "winerror", None) in SILENT_WINDOWS_CODES):
        return True
    cls = type(exc)
    return ((_library(cls), cls.__name__) in SILENT_EXACT
            or any((_library(base), base.__name__) in SILENT_BASES for base in cls.__mro__))


def no_answer(exc: BaseException) -> bool:
    """Si ``exc`` es que no ha contestado. Un certificado que no vale es una respuesta: hay que arreglarlo, no esperar."""
    found = list(_chain(exc))
    return not any(isinstance(each, ssl.SSLCertVerificationError) for each in found) and any(map(_is_silence, found))


def lost_connection(exc: BaseException) -> bool:
    """Si ``exc`` es que se ha caído una conexión que ya estaba abierta. No contestar a tiempo o no dejar conectar es
    otra cosa."""
    found = list(_chain(exc))
    return (not any(isinstance(each, (TimeoutError, ConnectionRefusedError)) for each in found)
            and any(isinstance(each, (ConnectionError, EOFError)) or type(each).__name__ == "SMBConnectionClosed"
                    for each in found))


def from_library(exc: BaseException) -> bool:
    """Si ``exc`` es de la biblioteca de un almacenamiento, y no un fallo de StorageWeb ni del disco del servidor."""
    return _library(type(exc)) in LIBRARIES
