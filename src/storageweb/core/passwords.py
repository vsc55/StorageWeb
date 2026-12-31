"""La lista de contraseñas comunes que rechaza ``security.password_reject_common``: la que viene con StorageWeb
(``providers/local/common_passwords.txt``) o una propia en ``<data_dir>/common_passwords.txt``, descargada de las
direcciones de ``security.password_common_urls`` (de serie, SecLists) o subida a mano (*Seguridad → Contraseñas* o
``storageweb-admin common-passwords``). Si existe la propia, manda; *Volver a la de serie* la borra.

Como la de serie: una por línea, en minúsculas, sin repetir y solo las que llegan a la longitud mínima que se puede
pedir (``MIN_PASSWORD_LENGTH``: las más cortas ya las rechaza la longitud). Lo descargado son solo palabras (nunca
se ejecuta nada), con un tope de tamaño y solo por HTTPS. Sin Flask.
"""
from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ..db.types import Connection
from . import alerts, audit
from ..i18n import N_, _, _l
from ..providers import local, wordlists
from . import maintenance
from .audit.details import detail_of
from ..settings.errors import UserError
from ..clock import now_iso
from ..fsutil import atomic_write

FILE_NAME = "common_passwords.txt"
MAX_BYTES = wordlists.MAX_BYTES       # entre todas las fuentes (también al subirla a mano)


class PasswordListError(UserError):
    pass


def own_path(data_dir: str | os.PathLike) -> Path:
    return Path(data_dir) / FILE_NAME


def _header(path: Path) -> dict:
    """Los comentarios ``# clave: valor`` del principio de la lista propia."""
    info = {}
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.startswith("#"):
                break
            key, sep, value = line[1:].partition(":")
            if sep:
                info[key.strip()] = value.strip()
    return info


def url_parts(url: str) -> dict:
    """Una dirección de una lista, para enseñarla: ``{"url", "name", "host"}`` (el nombre, el del fichero:
    ``…/Pwdb_top-1000000.txt`` → ``Pwdb_top-1000000.txt``; sin fichero, el servidor)."""
    parts = urlsplit(url)
    name = unquote(parts.path.rstrip("/").rsplit("/", 1)[-1])
    return {"url": url, "name": name or parts.netloc or url, "host": parts.netloc}


def sources_of(source: str) -> list[dict]:
    """El origen de la cabecera de la lista propia, uno a uno: cada dirección (las descargadas) con
    :func:`url_parts`; si no son direcciones (una subida: «fichero lista.txt»), tal cual, sin dirección."""
    words = source.split()
    if words and all(w.lower().startswith("https://") for w in words):
        return [url_parts(w) for w in words]
    return [{"url": "", "name": source, "host": ""}] if source else []


def audit_target(urls: Iterable[str]) -> str:
    """El objetivo de ``common_passwords_updated`` al descargar: los ficheros, por su nombre («a.txt, b.txt»)."""
    return ", ".join(url_parts(u)["name"] for u in urls if u and u.strip())[:300]


def audit_detail(origin: str, count: int) -> str:
    """El detalle de ``common_passwords_updated``: de dónde (``source=download|upload|auto``) y cuántas tiene ahora."""
    return detail_of(source=origin, count=count)


def status(data_dir: str | os.PathLike) -> dict:
    """Qué lista se usa: ``{"own", "count", "source", "sources", "updated_at", "sha256"}`` (``sources``: el origen,
    uno a uno, :func:`sources_of`)."""
    path = own_path(data_dir)
    own = path.is_file()
    used = path if own else local.COMMON_PASSWORDS_FILE
    data = used.read_bytes()
    info = _header(used) if own else {}
    return {"own": own, "count": len(local.common_passwords(str(used))),
            "source": info.get("source", "") if own else "SecLists",
            "sources": sources_of(info.get("source", "")) if own else [],
            "updated_at": info.get("updated_at", "") if own else "",
            "sha256": hashlib.sha256(data).hexdigest()}


def _words(texts: Iterable[str]) -> list[str]:
    found: set[str] = set()
    for text in texts:
        for line in text.splitlines():
            word = line.strip().lower()
            if word.startswith("#") or "�" in word or len(word) < local.MIN_PASSWORD_LENGTH:
                continue
            found.add(word)
    return sorted(found)


def install(data_dir: str | os.PathLike, texts: Iterable[str], source: str) -> int:
    """Guarda la lista propia (escritura atómica) y devuelve cuántas tiene. Vacía: error, no se cambia nada."""
    words = _words(texts)
    if not words:
        raise PasswordListError(_("The list has no password of %(num)s characters or more: nothing was changed.",
                                  num=local.MIN_PASSWORD_LENGTH))
    path = own_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    now = now_iso()
    source = " ".join(str(source).split())[:2000]
    body = (f"# Contraseñas comunes que rechaza security.password_reject_common (lista propia de este servidor).\n"
            f"# source: {source}\n# updated_at: {now}\n" + "\n".join(words) + "\n")
    atomic_write(path, body)
    return len(words)


def download(data_dir: str | os.PathLike, urls: list[str],
             on_file: Callable[[int, str], None] | None = None) -> int:
    """Descarga y junta las listas de ``urls`` (``security.password_common_urls``) como lista propia; la descarga es
    del proveedor de listas de palabras (``providers/wordlists``), y un fallo, un :class:`PasswordListError`.
    ``on_file(i, url)``: antes de descargar cada una (el progreso de la tarea)."""
    urls = [u.strip() for u in urls if u and u.strip()]
    if not urls:
        raise PasswordListError(_("There is no address to download the list from."))
    got = wordlists.download(urls, MAX_BYTES, on_file=on_file)
    if not got["ok"]:
        if got["error"] == "not_https":
            raise PasswordListError(_("Only https:// addresses: %(url)s", url=got["url"]))
        if got["error"] == "too_large":
            raise PasswordListError(_("The lists are larger than %(mb)s MB: nothing was changed.",
                                      mb=MAX_BYTES // (1024 * 1024)))
        raise PasswordListError(_("%(url)s could not be downloaded: %(error)s", url=got["url"], error=got["detail"]))
    return install(data_dir, [data.decode("utf-8", errors="replace") for _url, data in got["files"]], " ".join(urls))


def upload(data_dir: str | os.PathLike, data: bytes, name: str) -> int:
    """Una lista subida a mano (un .txt, una por línea)."""
    if len(data) > MAX_BYTES:
        raise PasswordListError(_("The lists are larger than %(mb)s MB: nothing was changed.",
                                  mb=MAX_BYTES // (1024 * 1024)))
    return install(data_dir, [data.decode("utf-8", errors="replace")], _("file %(name)s", name=name or "?"))


def reset(data_dir: str | os.PathLike) -> bool:
    """Borra la lista propia: vuelve la de serie. False si no había."""
    path = own_path(data_dir)
    if not path.is_file():
        return False
    path.unlink()
    return True


# --------------------------------------------------------------------------- la tarea

def _list_enabled(cfg: dict) -> bool:
    """Solo con la comprobación de contraseñas comunes activa y alguna dirección de donde descargarla."""
    sec = cfg.get("security") or {}
    return bool(sec.get("password_reject_common")) and any(u.strip() for u in sec.get("password_common_urls") or [])


# De serie, nunca: sale a internet y cambia la lista de serie por la descargada (eso lo decide un administrador)
@maintenance.task("common_passwords", minutes=0, needs=_list_enabled, page="passwords",
                  field="security.password_common_urls", order=17, icon="key", topic="access", details_page="passwords",
                  audit_links={"count": "common_passwords_updated"},
                  label=_l("Common passwords list"),
                  hint=_l("Downloads the list of common passwords again from its addresses (it goes to the internet)."))
def _refresh_list(conn: Connection, cfg: dict, run) -> None:
    urls = [u.strip() for u in cfg["security"]["password_common_urls"] if u and u.strip()]
    run.total = len(urls) + 1                     # cada fichero y, al final, juntarlos e instalar la lista

    def progress(index: int, url: str) -> None:
        run.done = index
        run.current_item = _("Downloading %(name)s", name=url_parts(url)["name"])

    before = _words_hash(cfg["data_dir"])
    count = download(cfg["data_dir"], urls, on_file=progress)
    run.step(_("List installed"), done=run.total - run.done)
    # A mano (el botón «Descargar ahora» de la página, «Ejecutar ahora»): una descarga; si no, la programada
    audit.log(conn, "common_passwords_updated", audit_target(urls), username=run.by, ip=run.ip,
              detail=audit_detail("download" if run.by_hand else "auto", count))
    run.figure("count", count, N_("Passwords in the list"))
    run.figure("changed", 1 if _words_hash(cfg["data_dir"]) != before else 0, N_("New version installed"), "fixed")


def _words_hash(data_dir) -> str:
    """La huella de las contraseñas de la lista propia, sin su cabecera (que lleva la fecha); «» si no hay."""
    path = own_path(data_dir)
    if not path.is_file():
        return ""
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


@alerts.source("password_reject_common", order=30)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """La comprobación de contraseñas comunes apagada: lo que pone en naranja *Seguridad → Contraseñas*."""
    sec = ctx.cfg.get("security")
    if not sec or "password_reject_common" not in sec or sec["password_reject_common"]:
        return []
    return [alerts.alert("info", "password_check_off", _("Common passwords are not checked"),
                         _("Anyone can choose «123456» or «password» as long as it follows the other rules."),
                         "passwords", _("Turn it on"), "f-security-password_reject_common", mark=True)]
