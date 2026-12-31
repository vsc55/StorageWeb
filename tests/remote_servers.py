"""Servidores de WebDAV y FTP de mentira, con su protocolo de verdad, para probar los clientes de las ubicaciones:
apuntan quién pregunta cada cosa y cuántas conexiones se abren (:class:`Seen`)."""
from __future__ import annotations

import base64
import http.server
import re
import socket
import socketserver
import threading

PEOPLE = {"ana": "clave-de-ana", "luis": "clave-de-luis"}


class Seen:
    """Quién ha preguntado y cuántas conexiones ha abierto cada uno. :meth:`drop`: el servidor las cierra todas."""

    def __init__(self):
        self.asked: list[tuple[str, str]] = []          # (quién, qué)
        self.logins: list[tuple[str, str]] = []
        self.open: list[socket.socket] = []
        self.opened = 0
        self.hang_up_on = ""                            # lo siguiente que se pida con esto se queda sin respuesta
        self.let_go = threading.Event()                 # hasta entonces, lo lento no contesta
        self.content = b"x"                             # lo que hay en cada archivo

    def drop(self) -> None:
        for sock in self.open:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.open.clear()

    def hangs_up(self, command: str) -> bool:
        if command != self.hang_up_on:
            return False
        self.hang_up_on = ""
        return True


def serve(handler: type, seen: Seen) -> socketserver.ThreadingTCPServer:
    class Server(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def process_request(self, request, client_address):
            seen.open.append(request)
            seen.opened += 1
            super().process_request(request, client_address)

        def handle_error(self, _request, _client_address):
            pass                                        # se cortan a propósito
    server = Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --------------------------------------------------------------------------- WebDAV, S3 y Azure

def http_handler(seen: Seen) -> type:
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args):
            pass

        def _who(self) -> str:
            said = self.headers.get("Authorization") or ""
            if said.startswith("Basic "):
                name, _sep, password = base64.b64decode(said[6:]).decode().partition(":")
                seen.logins.append((name, password))
                return name
            found = re.search(r"Credential=(\w+)/|SharedKey (\w+):", said)
            return (found[1] or found[2]) if found else ""

        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.asked.append((self._who(), self.path))
            if seen.hangs_up(self.command):
                self.close_connection = True
                return
            body = seen.content if self.command == "GET" else b""
            status = 200
            if "missing" in self.path:
                status = 404
            elif self.command == "PROPFIND":
                status, body = 207, (f'<d:multistatus xmlns:d="DAV:"><d:response><d:href>{self.path}</d:href>'
                                     "<d:propstat><d:prop>"
                                     f"<d:getcontentlength>{len(seen.content)}</d:getcontentlength></d:prop>"
                                     "</d:propstat></d:response></d:multistatus>").encode()
            self.send_response(status)
            for name, value in {"ETag": '"1"', "Last-Modified": "Tue, 29 Feb 2000 00:00:00 GMT",
                                "x-ms-blob-type": "BlockBlob",
                                "Content-Length": str(len(body) or int(self.command == "HEAD"))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
        do_PROPFIND = do_HEAD = do_GET = do_MOVE = _answer
    return Handler


# --------------------------------------------------------------------------- FTP

def ftp_handler(seen: Seen) -> type:
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            name, data = "", None

            def say(text: str) -> None:
                self.wfile.write((text + "\r\n").encode())
            say("220 listo")
            for line in self.rfile:
                command, _sep, value = line.decode().strip().partition(" ")
                if seen.hangs_up(command):
                    return
                if command == "USER":
                    name = value
                    say("331 contraseña")
                elif command == "PASS":
                    seen.logins.append((name, value))
                    say("230 dentro")
                elif command == "PASV":
                    data = socket.create_server(("127.0.0.1", 0))
                    port = data.getsockname()[1]
                    say(f"227 aquí (127,0,0,1,{port >> 8},{port & 255})")
                elif "missing" in value:
                    say("550 no existe")
                elif command in ("MLSD", "RETR"):
                    seen.asked.append((name, value))
                    say("150 va")
                    conn, _addr = data.accept()
                    with conn, data:
                        conn.sendall(seen.content if command == "RETR" else
                                     f"type=file;size={len(seen.content)};modify=20000229000000; a.txt\r\n".encode())
                    say("226 ya")
                elif command == "QUIT":
                    say("221 adiós")
                    return
                else:
                    say("200 bien")
    return Handler


# --------------------------------------------------------------------------- las ubicaciones

def location_of(kind: str, port: int, who: str) -> dict:
    """La ubicación de ``who`` en el servidor de ``port``."""
    password = PEOPLE[who]
    own = {"ftp": {"host": "127.0.0.1", "port": port, "tls": False, "username": who, "password": password},
           "sftp": {"host": "127.0.0.1", "port": port, "username": who, "password": password},
           "webdav": {"url": f"http://127.0.0.1:{port}/dav/", "username": who, "password": password},
           "smb": {"host": "127.0.0.1", "port": port, "share": "datos", "username": who, "password": password},
           "s3": {"bucket": "datos", "endpoint_url": f"http://127.0.0.1:{port}", "region": "x", "access_key": who,
                  "secret_key": password, "path_style": True},
           "azure": {"account": who, "container": "datos", "endpoint_url": f"http://127.0.0.1:{port}/cuenta",
                     "account_key": base64.b64encode(password.encode()).decode()}}[kind]
    return {"uid": f"{kind}-{who}", "label": f"De {who}", "type": kind, "connect_seconds": 5, "query_seconds": 5,
            "read_seconds": 5, "write_seconds": 5, **own}
