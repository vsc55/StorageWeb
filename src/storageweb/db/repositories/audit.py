"""Registro de auditoría. Cada evento lleva su nivel (``storageweb/audit_levels.py``)."""
from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from sqlite3 import Connection

from ..connection import contains, now_iso
from ... import audit_levels, changes, metrics, siem

_log = logging.getLogger(__name__)

# Quien quiere enterarse de cada evento ya guardado (las notificaciones, core/notify/): ``fn(conn, event)`` con el
# diccionario de ``siem.event_of``. Lo registra el módulo que escucha al importarse; aquí no se sabe quién es.
LISTENERS: list[Callable[[Connection, dict], None]] = []


def listen(fn: Callable[[Connection, dict], None]) -> Callable[[Connection, dict], None]:
    if fn not in LISTENERS:
        LISTENERS.append(fn)
    return fn


def log(conn: Connection, action: str, target: str | None = None, *, username: str | None = None,
        ip: str | None = None, detail: str | None = None, level: str | None = None) -> None:
    """Registra un evento. Nunca lanza excepciones: la auditoría no debe romper la operación. ``level``: el de la
    acción si no se da (``audit_levels.level_of``); por debajo de ``audit.min_level`` no se guarda. Cada evento
    suma también en la métrica ``storageweb_events_total`` (inicios de sesión, fallos, subidas, descargas…) y, si
    ``audit.*`` lo pide, se reenvía al SIEM (``storageweb/siem.py``, en segundo plano)."""
    metrics.inc("storageweb_events_total", action=action)
    level = level if level in audit_levels.RANK else audit_levels.level_of(action, detail)
    if not audit_levels.recorded(level):
        return
    ts = now_iso()
    event = siem.event_of(ts, username, action, target, ip, detail, level)
    siem.emit(event)   # a la cola del SIEM, si lo hay
    try:
        conn.execute(
            "INSERT INTO audit_log (ts, username, action, target, ip, detail, level) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ts, username, action, target, ip, detail, level),
        )
        conn.commit()
        # La página de la auditoría y la «Mi actividad» de quien lo hizo y de sobre quién se hizo, abiertas, se ponen al
        # día solas (web/live.py)
        owner = _OWNER_RE.search(detail or "")
        changes.bump(changes.AUDIT, *(changes.activity_of(n) for n in {username, target, owner and owner.group(1)} if n))
    except sqlite3.Error:
        _log.exception("No se pudo escribir en audit_log")
    for listener in LISTENERS:
        try:
            listener(conn, event)
        except Exception:  # noqa: BLE001 (quien escucha nunca rompe la operación auditada)
            _log.exception("Audit listener failed")


def for_user(conn: Connection, username: str, limit: int = 10) -> list:
    """Eventos hechos por el usuario o sobre él (``target`` o ``detail`` = su nombre)."""
    return conn.execute(
        "SELECT * FROM audit_log WHERE username = ? OR target = ? OR detail = ? ORDER BY id DESC LIMIT ?",
        (username, username, username, int(limit))).fetchall()


_OWNER_RE = re.compile(r"(?:^| )owner=(\S+)")


def _filters(username: str | None, action: str | None, min_level: str | None = None) -> tuple[str, list]:
    where, params = " WHERE 1=1", []
    if min_level and min_level != "debug":
        levels = audit_levels.levels_from(min_level)
        where += f" AND level IN ({', '.join('?' * len(levels))})"
        params.extend(levels)
    if username:
        where += " AND username = ?"
        params.append(username)
    if action:
        where += " AND action = ?"
        params.append(action)
    return where, params


# Por qué columnas se puede ordenar la tabla de la auditoría (el nombre de fuera → la expresión SQL, fija: nunca lo que
# llega en la petición). El nivel, por gravedad, no por orden alfabético.
SORTS = {"ts": "id", "user": "username COLLATE NOCASE", "action": "action", "target": "target COLLATE NOCASE",
         "ip": "ip", "level": "CASE level " + " ".join(f"WHEN '{name}' THEN {rank}" for name, rank in
                                                     audit_levels.RANK.items()) + " ELSE 0 END"}


def recent(conn: Connection, limit: int = 100, username: str | None = None,
           action: str | None = None, offset: int = 0, min_level: str | None = None, sort: str = "ts",
           descending: bool = True) -> list:
    """Las más recientes primero (o por ``sort``, una de :data:`SORTS`; lo vacío al final); ``offset`` para paginar;
    ``min_level``: de ese nivel hacia arriba."""
    where, params = _filters(username, action, min_level)
    column = SORTS.get(sort, SORTS["ts"])
    order = f"{column} IS NULL, {column} {'DESC' if descending else 'ASC'}, id DESC"
    return conn.execute(f"SELECT * FROM audit_log{where} ORDER BY {order} LIMIT ? OFFSET ?",  # noqa: S608 (fija)
                        [*params, int(limit), max(int(offset), 0)]).fetchall()


def count(conn: Connection, username: str | None = None, action: str | None = None,
          min_level: str | None = None) -> int:
    where, params = _filters(username, action, min_level)
    return conn.execute(f"SELECT COUNT(*) FROM audit_log{where}", params).fetchone()[0]


def count_since(conn: Connection, action: str, since_iso: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = ? AND ts >= ?",
                        (action, since_iso)).fetchone()[0]


def by_others_in_roots(conn: Connection, roots, actions, since_iso: str, username: str, limit: int) -> list:
    """Lo último que han hecho otras personas (no ``username`` ni el sistema) con ``actions`` en las carpetas de
    StorageWeb ``roots`` (objetivo ``<raíz>:/…``) desde ``since_iso``, lo más nuevo primero (el Inicio, core/home)."""
    roots, actions = list(roots), list(actions)
    if not roots or not actions:
        return []
    likes = " OR ".join("target LIKE ?" for _ in roots)       # «_» casa con cualquiera: quien llama mira la raíz
    marks = ", ".join("?" for _ in actions)
    return conn.execute(
        f"""SELECT ts, username, action, target FROM audit_log
            WHERE ts >= ? AND action IN ({marks}) AND username IS NOT NULL AND username <> ? AND ({likes})
            ORDER BY id DESC LIMIT ?""",  # noqa: S608 (solo marcadores)
        [since_iso, *actions, username, *(f"{name}:/%" for name in roots), limit]).fetchall()


# --------------------------------------------------------------------------- «Mi actividad» (lo de una persona)

@dataclass(frozen=True)
class Mine:
    """Qué es «lo de» una persona en la auditoría (lo arma ``core/activity``): lo que hizo ella (``own``: su nombre en
    ``username``), lo que hizo otro sobre su cuenta (``about``: su nombre en ``target``), sus altas y bajas en grupos
    (``member``: su nombre en ``detail``) y lo que otros hicieron con sus enlaces (``links``: ``owner=<nombre>`` en
    ``detail``). Cada vía va por su índice (migración 021)."""
    own: tuple = ()
    about: tuple = ()
    member: tuple = ()
    links: tuple = ()


def _in(values) -> str:
    return ", ".join("?" for _ in values)


def _mine_where(username: str, mine: Mine, since: str | None, text: str) -> tuple[str, list]:
    branches, args = [], []
    if mine.own:
        branches.append(f"(username = ? AND action IN ({_in(mine.own)}))")
        args += [username, *mine.own]
    if mine.about:
        branches.append(f"(target = ? AND COALESCE(username, '') <> ? AND action IN ({_in(mine.about)}))")
        args += [username, username, *mine.about]
    if mine.member:
        branches.append(f"(action IN ({_in(mine.member)}) AND detail = ? AND COALESCE(username, '') <> ?)")
        args += [*mine.member, username, username]
    if mine.links:
        branches.append(f"(action IN ({_in(mine.links)}) AND instr(' ' || COALESCE(detail, '') || ' ', ?) > 0)")
        args += [*mine.links, f" owner={username} "]
    sql = "(" + (" OR ".join(branches) or "0") + ")"
    if since:
        sql += " AND ts >= ?"
        args.append(since)
    if text:
        # Sin tildes ni mayúsculas (sw_fold, db/connection) en el destino (la ruta) y el detalle (el nombre nuevo…)
        sql += " AND (sw_fold(COALESCE(target, '')) LIKE ? ESCAPE '\\' OR sw_fold(COALESCE(detail, '')) LIKE ? ESCAPE '\\')"
        args += [contains(text), contains(text)]
    return sql, args


def mine(conn: Connection, username: str, which: Mine, since: str | None = None, text: str = "", limit: int = 25,
         offset: int = 0, sort: str = "ts", descending: bool = True) -> list:
    """Lo de ``username`` (:class:`Mine`), lo más nuevo primero (o por ``sort``, una de :data:`SORTS`; lo vacío al
    final); ``since``: desde esa fecha (ISO, UTC); ``text``: ya plegado (``text.fold``), lo que contiene la ruta o el
    detalle."""
    where, args = _mine_where(username, which, since, text)
    column = SORTS.get(sort, SORTS["ts"]) if sort != "ts" else "ts"
    order = f"{column} IS NULL, {column} {'DESC' if descending else 'ASC'}, id DESC"
    return conn.execute(f"SELECT * FROM audit_log WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",  # noqa: S608
                        [*args, int(limit), max(int(offset), 0)]).fetchall()


def mine_count(conn: Connection, username: str, which: Mine, since: str | None = None, text: str = "") -> int:
    where, args = _mine_where(username, which, since, text)
    return conn.execute(f"SELECT COUNT(*) FROM audit_log WHERE {where}", args).fetchone()[0]  # noqa: S608


def mine_per_action(conn: Connection, username: str, which: Mine, since: str) -> dict[str, int]:
    """Cuántas de cada acción desde ``since`` (las cifras de la cabecera)."""
    where, args = _mine_where(username, which, since, "")
    return {r[0]: r[1] for r in conn.execute(
        f"SELECT action, COUNT(*) FROM audit_log WHERE {where} GROUP BY action", args)}  # noqa: S608


def mine_per_day(conn: Connection, username: str, which: Mine, since: str, offset: str) -> dict[str, int]:
    """Cuántas por día desde ``since``, en la zona horaria de StorageWeb (``offset``: ``+60 minutes``)."""
    where, args = _mine_where(username, which, since, "")
    return {r[0]: r[1] for r in conn.execute(
        f"SELECT date(ts, ?) AS d, COUNT(*) FROM audit_log WHERE {where} GROUP BY d", [offset, *args])}  # noqa: S608


def last_of(conn: Connection, username: str, action: str):
    """La última ``action`` hecha por ``username`` (su último inicio de sesión, su último intento fallido…)."""
    return conn.execute("SELECT * FROM audit_log WHERE username = ? AND action = ? ORDER BY ts DESC, id DESC LIMIT 1",
                        (username, action)).fetchone()
