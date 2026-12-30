"""Registro de auditoría. Cada evento lleva su nivel (``storageweb/audit_levels.py``)."""
from __future__ import annotations

import logging
import re
import threading
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from dataclasses import dataclass

from ..connection import now_iso
from ..sql import (NONE, by_index, contains, day_of, escape_like, folded_like, hour_of, in_network_sql, not_by_index,
                   number_at_start)
from . import users
from ..types import Connection, DatabaseError, IntegrityError, Row
from ... import audit_levels, changes, metrics, siem, uids

_log = logging.getLogger(__name__)

# Quien quiere enterarse de cada evento ya guardado (las notificaciones, core/notifications/): ``fn(conn, event)`` con el
# diccionario de ``siem.event_of``. Lo registra el módulo que escucha al importarse; aquí no se sabe quién es.
LISTENERS: list[Callable[[Connection, dict], None]] = []


def listen(fn: Callable[[Connection, dict], None]) -> Callable[[Connection, dict], None]:
    if fn not in LISTENERS:
        LISTENERS.append(fn)
    return fn


# La persona a la que se refiere una acción (``target_uid``) cuando quien llama no la da: dónde está su nombre. En el
# objetivo, las acciones sobre una cuenta; en el detalle, ``member=<nombre>`` en las altas y bajas en grupos (el objetivo
# es el grupo) y ``owner=<nombre>`` en lo que pasa con un enlace (su dueño).
PERSON_IN_TARGET = frozenset({
    "user_created", "user_updated", "user_enabled", "user_disabled", "user_imported", "role_changed",
    "password_reset_by_admin", "mfa_reset_by_admin", "sessions_closed", "session_closed", "api_token_revoked",
    "api_token_expired", "api_token_expiry_changed", "api_token_disabled", "api_token_enabled", "api_token_offered",
    "api_token_offer_withdrawn", "favorite_added_by_admin", "favorite_removed_by_admin", "favorites_cleared_by_admin",
    "browse_layout_reset", "browse_layout_updated", "account_blocked", "account_unblocked"})
_PERSON_RE = re.compile(r"(?:^| )(?:owner|member)=(\S+)")


def _affected(conn: Connection, action: str, target: str | None, detail: str | None) -> str | None:
    if action in PERSON_IN_TARGET:
        name = target
    else:
        found = _PERSON_RE.search(detail or "")
        name = found and found.group(1)
    account = users.account_of(conn, name)
    return account["uid"] if account is not None else None


_INSERT = ("INSERT INTO audit_log (at, username, user_uid, action, target, target_uid, ip, detail, level, created_by, "
           "created_by_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")


class _Waiting:
    """Lo que esperan guardar los hilos de este proceso en una base de datos."""

    def __init__(self):
        self.saving = threading.Lock()                  # quien la tiene guarda lo de todos los que esperan
        self.rows: deque[tuple[tuple, Future]] = deque()


_waiting: dict[str, _Waiting] = {}


def _save(conn: Connection, row: tuple) -> None:
    """Guarda ``row`` y no vuelve hasta que está en el disco. Los eventos que llegan mientras otro se guarda van juntos
    en la vez siguiente: ver una carpeta o descargar algo escribe aquí, y cada confirmación espera al disco."""
    if any(each.in_transaction for each in conn.opened()):         # va con lo que se está guardando
        conn.execute(_INSERT, row)
        conn.commit()
        return
    waiting, mine = _waiting.setdefault(conn.db_path, _Waiting()), Future()
    waiting.rows.append((row, mine))
    with waiting.saving:
        if not mine.done():                             # no se lo ha guardado el de antes: ahora, él, lo de todos
            _save_all(conn, [waiting.rows.popleft() for _n in range(len(waiting.rows))])
    mine.result()


def _save_all(conn: Connection, batch: list[tuple[tuple, Future]]) -> None:
    try:
        conn.executemany(_INSERT, [row for row, _saved in batch])
        conn.commit()
    except Exception as exc:  # noqa: BLE001 (cada uno recibe el suyo)
        conn.rollback()
        if isinstance(exc, IntegrityError) and len(batch) > 1:       # el de una cuenta recién borrada: los demás, sí
            for each in batch:
                _save_all(conn, [each])
            return
        for _row, saved in batch:
            saved.set_exception(exc)
        return
    for _row, saved in batch:
        saved.set_result(None)


def log(conn: Connection, action: str, target: str | None = None, *, username: str | None = None,
        user_uid: str | None = None, target_uid: str | None = None, ip: str | None = None, detail: str | None = None,
        level: str | None = None) -> None:
    """Registra un evento. Nunca lanza excepciones: la auditoría no debe romper la operación. ``level``: el de la
    acción si no se da (``audit_levels.level_of``); por debajo de ``audit.min_level`` no se guarda. Cada evento
    suma también en la métrica ``storageweb_events_total`` (inicios de sesión, fallos, subidas, descargas…) y, si
    ``audit.*`` lo pide, se reenvía al SIEM (``storageweb/siem.py``, en segundo plano).

    Quién lo hizo va por su nombre (``username``, el de ese momento: en Entra ID, el UPN; «cli», «system») y por su
    cuenta (``user_uid``); a quién le pasa, por su cuenta (``target_uid``: :data:`PERSON_IN_TARGET`…). Si quien llama
    no los da, se buscan ahora por el nombre, que en este momento es de esa cuenta; una cuenta ya borrada hay que
    darla (``user_deleted``)."""
    metrics.inc("storageweb_events_total", action=action)
    level = level if level in audit_levels.RANK else audit_levels.level_of(action, detail)
    if not audit_levels.recorded(level):
        return
    at = now_iso()
    user_id = None                     # su cuenta, para created_by_id (la misma que user_uid)
    try:
        if user_uid is None and username in uids.ACTORS:          # «system», «cli»: su uid fijo (uids.py)
            user_uid = uids.ACTORS[username]
        elif user_uid is None and username:
            account = users.account_of(conn, username)
            user_uid = account["uid"] if account is not None else None
            user_id = account["id"] if account is not None else None
        elif user_uid and user_uid not in uids.ACTORS.values():
            found = users.who_by(conn, "uid", [user_uid])
            user_id = found[0]["id"] if found else None
        if target_uid is None:
            target_uid = _affected(conn, action, target, detail)
    except DatabaseError:
        _log.exception("Could not read the account of an audit event")
    event = siem.event_of(at, username, action, target, ip, detail, level, user_uid=user_uid, target_uid=target_uid)
    siem.emit(event)   # a la cola del SIEM, si lo hay
    try:
        _save(conn, (at, username or None, user_uid, action, target or None, target_uid, ip or None, detail or None, level,
                     username or None, user_id))
        # La página de la auditoría y la «Mi actividad» de quien lo hizo y de a quién le pasa, abiertas, se ponen al
        # día solas (web/live.py)
        changes.bump(changes.AUDIT, *(changes.activity_of(u) for u in {user_uid, target_uid} if u))
    except DatabaseError:
        _log.exception("Could not write to audit_log")
    for listener in LISTENERS:
        try:
            listener(conn, event)
        except Exception:  # noqa: BLE001 (quien escucha nunca rompe la operación auditada)
            _log.exception("Audit listener failed")


# La exportación CSV (la página y la API): lo guardado tal cual, el nombre de entonces y la cuenta (uid) de quien lo
# hizo y de a quién le pasa
EXPORT_COLUMNS = ("at", "level", "username", "user_uid", "action", "target", "target_uid", "ip", "detail")


def csv_cells(rows):
    """Las filas para ``downloads.csv_response`` (vacío en vez de NULL)."""
    return ([r[c] if r[c] is not None else "" for c in EXPORT_COLUMNS] for r in rows)


def for_user(conn: Connection, user_uid: str, limit: int = 10) -> list:
    """Eventos hechos por una cuenta o que le pasan a ella (por su uid: también los de antes de renombrarse)."""
    return conn.execute(
        "SELECT * FROM audit_log WHERE user_uid = ? OR target_uid = ? ORDER BY id DESC LIMIT ?",
        (user_uid, user_uid, int(limit))).fetchall()



def _filters(username: str | None, action: str | None, min_level: str | None = None,
             user_uid: str | None = None, since: str | None = None, actions: tuple[str, ...] | None = None,
             text: str | None = None, until: str | None = None, ip: str | None = None) -> tuple[str, list]:
    """La condición de los filtros de la auditoría. ``since``: desde esa fecha; ``actions``: alguna de esas acciones
    (``x_*`` = las que empiezan así: los temas de la página); ``text``: contiene ese texto (ya sin tildes ni
    mayúsculas, ``text.fold``) en el nombre, la acción, el objeto, la IP o el detalle; ``until``: antes de esa fecha;
    ``ip``: esa dirección o, con «/», las de esa red (``db/sql.in_network_sql``)."""
    where, params = " WHERE 1=1", []
    if since:
        where += " AND at >= ?"
        params.append(since)
    if until:
        where += " AND at < ?"
        params.append(until)
    if ip and "/" in ip:
        net_sql, net_args = in_network_sql("ip", ip)
        where += f" AND ({net_sql})"
        params += net_args
    elif ip:
        where += " AND ip = ?"
        params.append(ip)
    if actions:
        exact = [a for a in actions if not a.endswith("*")]
        likes = [escape_like(a[:-1]) + "%" for a in actions if a.endswith("*")]
        terms = [f"action IN ({', '.join('?' * len(exact))})"] if exact else []
        terms += ["action LIKE ? ESCAPE '\\'"] * len(likes)
        where += f" AND ({' OR '.join(terms)})"
        params.extend([*exact, *likes])
    if text:
        where += " AND " + folded_like("COALESCE(username, '') || ' ' || action || ' ' || COALESCE(target, '') || ' ' || "
                                       "COALESCE(ip, '') || ' ' || COALESCE(detail, '')")
        params += [contains(text)] * 2
    if min_level and min_level != "debug":
        levels = audit_levels.levels_from(min_level)
        # Desde «info» entra casi todo: sin el índice de nivel, para que lo más reciente se lea por el de la
        # fecha y se pare en las que hacen falta (con él, SQLite tomaba todas las de esos niveles y las ordenaba: 80 ms
        # con 70 000 entradas, para enseñar 8). Desde «warning», pocas: su índice es el bueno
        column = not_by_index("level") if min_level == "info" else "level"
        where += f" AND {column} IN ({', '.join('?' * len(levels))})"
        params.extend(levels)
    if user_uid:                    # una cuenta: todo lo suyo, también con el nombre que tenía antes
        where += " AND user_uid = ?"
        params.append(user_uid)
    elif username:                  # un nombre que no es una cuenta («cli», un intento con un usuario que no existe)
        where += " AND username = ?"
        params.append(username)
    if action and action.endswith("*"):  # «integrity_*»: todas las que empiezan así
        where += " AND action LIKE ? ESCAPE '\\'"
        params.append(escape_like(action[:-1]) + "%")
    elif action:
        where += " AND action = ?"
        params.append(action)
    return where, params


# Por qué columnas se puede ordenar la tabla de la auditoría (el nombre de fuera → la expresión SQL, fija: nunca lo que
# llega en la petición). El nivel, por gravedad, no por orden alfabético.
SORTS = {"at": "id", "username": "lower(username)", "action": "action", "target": "lower(target)",
         "ip": "ip", "level": "CASE level " + " ".join(f"WHEN '{name}' THEN {rank}" for name, rank in
                                                     audit_levels.RANK.items()) + " ELSE 0 END"}


def recent(conn: Connection, limit: int = 100, username: str | None = None,
           action: str | None = None, offset: int = 0, min_level: str | None = None, sort: str = "at",
           descending: bool = True, user_uid: str | None = None, since: str | None = None,
           actions: tuple[str, ...] | None = None, text: str | None = None, until: str | None = None,
           ip: str | None = None) -> list:
    """Las más recientes primero (o por ``sort``, una de :data:`SORTS`; lo vacío al final); ``offset`` para paginar;
    ``min_level``: de ese nivel hacia arriba; ``user_uid`` (o ``username``, si no es una cuenta): de quién;
    ``since``, ``actions``, ``text``: los de :func:`_filters`."""
    where, params = _filters(username, action, min_level, user_uid, since, actions, text, until, ip)
    column = SORTS.get(sort, SORTS["at"])
    way = "DESC" if descending else "ASC"
    # Por fecha (nunca vacía), con el índice de at (y el id, que va en él): sin ordenar toda la tabla
    # (con «at IS NULL» delante, 200 ms con 70 000 entradas). Lo demás, lo vacío al final
    order = f"at {way}, id {way}" if column == SORTS["at"] else f"{column} IS NULL, {column} {way}, id DESC"
    return conn.execute(f"SELECT * FROM audit_log{where} ORDER BY {order} LIMIT ? OFFSET ?",
                        [*params, int(limit), max(int(offset), 0)]).fetchall()


def count(conn: Connection, username: str | None = None, action: str | None = None,
          min_level: str | None = None, user_uid: str | None = None, since: str | None = None,
          actions: tuple[str, ...] | None = None, text: str | None = None, until: str | None = None,
          ip: str | None = None) -> int:
    where, params = _filters(username, action, min_level, user_uid, since, actions, text, until, ip)
    return conn.execute(f"SELECT COUNT(*) FROM audit_log{where}", params).fetchone()[0]


def count_since(conn: Connection, action: str, since: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = ? AND at >= ?",
                        (action, since)).fetchone()[0]


def counts_since(conn: Connection, actions: tuple[str, ...], since: str) -> dict[str, int]:
    """Cuántos de cada una de ``actions`` hay desde una fecha, de una vez (las que no hay, 0)."""
    marks = ",".join("?" * len(actions))
    found = dict(conn.execute(f"SELECT action, COUNT(*) FROM audit_log WHERE action IN ({marks}) AND at >= ? "
                              "GROUP BY action", (*actions, since)).fetchall())
    return {a: int(found.get(a, 0)) for a in actions}


def of_actions_since(conn: Connection, actions: tuple[str, ...], since: str, limit: int | None = 20000) -> list:
    """Las entradas de ``actions`` desde una fecha, sin orden y solo lo que hace falta para sumar (``action``,
    ``target``, ``detail``, ``username``, ``user_uid``, ``at``): va por el índice de acción y fecha, no recorre todo lo
    del periodo ordenado (``recent`` con un mes de auditoría tardaba 100 ms). Con ``limit=None``, todas."""
    marks = ",".join("?" * len(actions))
    most, last = ("", ()) if limit is None else (" LIMIT ?", (limit,))
    return conn.execute("SELECT action, target, detail, username, user_uid, at FROM audit_log "
                        f"WHERE action IN ({marks}) AND at >= ?{most}", (*actions, since, *last)).fetchall()


# Los bytes de una subida (``upload``) sacados de su detalle en la propia consulta: «size=123 via=webdav …»
# (solo si detrás del «=» hay una cifra); el acceso directo y lo que no los dice, NULL. Lo mismo que
# ``core/files/page.size_of`` (las de un enlace, «link=… owner=… size=123», las lee aquel)
_UPLOAD_SIZE = ("CASE WHEN substr(detail, 1, 5) = 'size=' AND substr(detail, 6, 1) BETWEEN '0' AND '9' "
                f"THEN {number_at_start('substr(detail, 6)')} END")
_LINK_SIZE_AT = "instr(detail, ' size=') + 6"
_LINK_UPLOAD_SIZE = ("CASE WHEN instr(detail, ' size=') > 0 "
                     f"AND substr(detail, {_LINK_SIZE_AT}, 1) BETWEEN '0' AND '9' "
                     f"THEN {number_at_start(f'substr(detail, {_LINK_SIZE_AT})')} END")


def upload_counts(conn: Connection, since: str | None) -> list:
    """Las subidas (``upload``) desde una fecha (``None``: desde siempre), sumadas por SQLite: una fila por minuto, persona
    y programa, la más reciente primero, con cuántas (``count``), sus bytes (``size``), cuándo fue la primera (``first_at``)
    y la marca de por dónde (``via_mark``: ``via=…``; ``NULL``, la web). Sin los accesos directos que deja
    *Quedarme con una*, que no son subidas (``core/files/page.is_shortcut``). *Sistema → Archivos → Ahora*."""
    where = "at >= ? AND " if since else ""
    return conn.execute(
        "SELECT MIN(at) AS first_at, username, user_uid, "
        "CASE WHEN instr(detail, 'via=') > 0 THEN substr(detail, instr(detail, 'via=')) END AS via_mark, "
        f"COUNT(*) AS count, COALESCE(SUM({_UPLOAD_SIZE}), 0) AS size FROM audit_log "
        f"WHERE {where}action = 'upload' AND COALESCE(detail, '') NOT LIKE '%mode=shortcut%' "
        "GROUP BY substr(at, 1, 16), username, user_uid, via_mark ORDER BY first_at DESC", (since,) if since else ()).fetchall()


def upload_sizes(conn: Connection, since: str, min_size: int, limit: int) -> dict:
    """Las subidas (``upload``) desde una fecha que dicen sus bytes, sumadas por SQLite (por el índice de acción y
    fecha, sin traer las filas; aun así lee el detalle de cada una: con decenas de miles, cientos de ms, por eso la
    página lo pide solo al abrir su pestaña): cuántas (``count``), cuántas pasan de ``min_size`` bytes (``over_count``) y las
    ``limit`` más grandes (``largest``: filas ``target``, ``username``, ``user_uid``, ``size``)."""
    sized = (f"(SELECT target, username, user_uid, {_UPLOAD_SIZE} AS size FROM audit_log "
             "WHERE action = 'upload' AND at >= ?) sized")
    count, bigger = conn.execute("SELECT COUNT(size), COALESCE(SUM(CASE WHEN size > ? THEN 1 ELSE 0 END), 0) "
                                 f"FROM {sized}", (min_size, since)).fetchone()
    largest = conn.execute(f"SELECT target, username, user_uid, size FROM {sized} WHERE size IS NOT NULL "
                           "ORDER BY size DESC LIMIT ?", (since, limit)).fetchall()
    return {"count": count, "over_count": bigger, "largest": largest}


def count_by_detail_since(conn: Connection, action: str, since: str) -> list:
    """Cuántos de ``action`` hay desde una fecha por cada ``detail``: filas ``(detail, count)``."""
    return conn.execute("SELECT detail, COUNT(*) AS count FROM audit_log WHERE action = ? AND at >= ? GROUP BY detail",
                        (action, since)).fetchall()


def recent_of(conn: Connection, actions, limit: int) -> list:
    """Los últimos sucesos de esas acciones, lo más reciente primero."""
    actions = list(actions)
    return conn.execute(f"SELECT * FROM audit_log WHERE action IN ({', '.join('?' * len(actions))}) "
                        "ORDER BY at DESC, id DESC LIMIT ?", (*actions, int(limit))).fetchall()


def count_levels_since(conn: Connection, levels, since: str) -> int:
    """Cuántos sucesos de esos niveles (``warning``, ``error``…) desde una fecha."""
    levels = list(levels)
    return conn.execute(f"SELECT COUNT(*) FROM audit_log WHERE at >= ? AND level IN ({','.join('?' * len(levels))})",
                        (since, *levels)).fetchone()[0]


def delete_before(conn: Connection, before: str) -> int:
    """Borra los sucesos anteriores a una fecha (la retención). Devuelve cuántos."""
    cur = conn.execute("DELETE FROM audit_log WHERE at < ?", (before,))
    conn.commit()
    return cur.rowcount


def per_day(conn: Connection, tz_offset: str, since: str, actions) -> list:
    """Cuántos de cada acción por día (``d`` en la zona de ``tz_offset``, p. ej. ``+02:00``) desde una fecha."""
    actions = list(actions)
    return conn.execute(
        f"SELECT {day_of('at')} AS date, action, COUNT(*) AS count FROM audit_log WHERE at >= ? "
        f"AND action IN ({','.join('?' * len(actions))}) GROUP BY date, action", (tz_offset, since, *actions)).fetchall()


def per_hour(conn: Connection, tz_offset: str, since: str, actions) -> list:
    """Cuántos de cada acción por hora (``h``: «AAAA-MM-DDTHH» en la zona de ``tz_offset``, p. ej. ``+60 minutes``)
    desde una fecha: los intentos fallidos de *Seguridad → Bloqueos → Ahora*."""
    actions = list(actions)
    return conn.execute(
        f"SELECT {hour_of('at')} AS hour, action, COUNT(*) AS count FROM audit_log WHERE at >= ? "
        f"AND action IN ({','.join('?' * len(actions))}) GROUP BY hour, action", (tz_offset, since, *actions)).fetchall()


# Los intentos fallidos de *Seguridad → Bloqueos → Ahora*: contraseñas (de la web y, con «via=webdav» en el detalle, de
# la unidad de red), códigos del segundo paso, contraseñas de enlaces y formularios rechazados (CSRF). Una contraseña
# buena de una cuenta desactivada no cuenta (:data:`ACCOUNT_DISABLED`, su detalle)
ACCOUNT_DISABLED = "reason=account_disabled"
FAILED_ACTIONS = ("login_failed", "mfa_failed", "link_password_failed", "csrf_rejected")
_FAILED = (f"action IN ({','.join(repr(a) for a in FAILED_ACTIONS)}) "
           f"AND NOT (action = 'login_failed' AND COALESCE(detail, '') = '{ACCOUNT_DISABLED}')")


def failures_per_hour(conn: Connection, tz_offset: str, since: str) -> list:
    """Los intentos fallidos por hora (``h``: «AAAA-MM-DDTHH» en la zona de ``tz_offset``) y por tipo (``kind``: la
    acción, o ``webdav`` para las contraseñas de la unidad de red) desde una fecha."""
    return conn.execute(
        f"SELECT {hour_of('at')} AS hour, CASE WHEN action = 'login_failed' AND detail LIKE '%via=webdav%' "
        f"THEN 'webdav' ELSE action END AS kind, COUNT(*) AS count FROM audit_log WHERE at >= ? AND {_FAILED} "
        "GROUP BY hour, kind", (tz_offset, since)).fetchall()


# Las columnas por las que se cuenta lo más frecuente (Seguridad → Auditoría → Ahora): fijas, nunca de la petición
TOP_COLUMNS = ("action", "username", "ip")


def levels_between(conn: Connection, edges: list[str]) -> list[dict[str, int]]:
    """Cuántas entradas de cada nivel hay en cada tramo ``[edges[i], edges[i+1])`` (fechas ISO en UTC): el gráfico del
    resumen de la auditoría. Una consulta corta por tramo sobre el índice (at, level): agrupar toda la tabla por un
    ``strftime`` de la fecha la ordenaba entera (con 70 000 entradas, 190 ms frente a 60)."""
    return [{r[0]: r[1] for r in conn.execute("SELECT level, COUNT(*) FROM audit_log WHERE at >= ? AND at < ? "
                                              "GROUP BY level", (lo, hi)).fetchall()}
            for lo, hi in zip(edges, edges[1:], strict=False)]


def top_of(conn: Connection, column: str, since: str | None, limit: int = 5) -> list:
    """Los valores de ``column`` (una de :data:`TOP_COLUMNS`) que más se repiten desde una fecha: ``value`` y ``count``."""
    if column not in TOP_COLUMNS:
        raise ValueError(column)
    where = "WHERE at >= ?" if since else "WHERE 1=1"
    return conn.execute(f"SELECT {column} AS value, COUNT(*) AS count FROM audit_log {where} AND {column} IS NOT NULL "
                        f"GROUP BY {column} ORDER BY count DESC LIMIT ?",
                        ((since, limit) if since else (limit,))).fetchall()


def distinct_since(conn: Connection, column: str, since: str | None) -> int:
    """Cuántos valores distintos de ``column`` (una de :data:`TOP_COLUMNS`) hay desde una fecha."""
    if column not in TOP_COLUMNS:
        raise ValueError(column)
    where = "WHERE at >= ?" if since else "WHERE 1=1"
    return conn.execute(f"SELECT COUNT(DISTINCT {column}) FROM audit_log {where} AND {column} IS NOT NULL",
                        (since,) if since else ()).fetchone()[0]


def names_like(conn: Connection, text: str, limit: int = 20) -> list[str]:
    """Los nombres distintos de quien hizo algo (``username``) que contienen ``text`` (ya sin tildes ni mayúsculas,
    ``text.fold``; vacío = todos), por orden alfabético: el buscador de «Quién» del registro, para los que no son una
    cuenta (un intento con un usuario que no existe, una cuenta borrada). Recorre el índice por nombre."""
    return [r[0] for r in conn.execute(
        f"SELECT DISTINCT username FROM audit_log {by_index('idx_audit_log_username_at')} WHERE username IS NOT NULL "
        f"AND {folded_like('username')} ORDER BY username LIMIT ?",
        (*([contains(text) if text else "%"] * 2), int(limit))).fetchall()]


def oldest(conn: Connection) -> str | None:
    """La fecha de la entrada más antigua (o ``None`` si no hay ninguna)."""
    return conn.execute("SELECT MIN(at) FROM audit_log").fetchone()[0]


def count_before(conn: Connection, before: str) -> int:
    """Cuántas entradas son anteriores a una fecha: lo que borraría una retención (antes de guardarla)."""
    return conn.execute("SELECT COUNT(*) FROM audit_log WHERE at < ?", (before,)).fetchone()[0]


# Por dónde se hizo (``… via=webdav token="<nombre>"``, al final del detalle; core/vias, la pone
# web/guards/auditing.with_via): lo de la web no lleva ninguna
def via_per_day(conn: Connection, tz_offset: str, since: str) -> list:
    """Lo hecho por los programas desde una fecha, por día (``d``, en la zona de ``tz_offset``) y por vía (``via``,
    ``via=`` en el detalle): ``vscode`` (la extensión), ``webdav`` (la unidad de red) o ``api``
    (cualquier otro token). Los intentos fallidos, aparte (Seguridad → Bloqueos). API y WebDAV → Ahora."""
    return conn.execute(
        f"SELECT {day_of('at')} AS date, CASE WHEN detail LIKE '%via=vscode%' THEN 'vscode' "
        "WHEN detail LIKE '%via=webdav%' THEN 'webdav' ELSE 'api' END AS via, COUNT(*) AS count FROM audit_log "
        f"WHERE at >= ? AND (detail LIKE '%via=webdav%' OR detail LIKE '%token=\"%') AND NOT ({_FAILED}) "
        "GROUP BY date, via", (tz_offset, since)).fetchall()


# Lo que dice el detalle de por dónde se hizo: su final, desde ``via=`` o, sin vía, desde ``token=`` (un ``=`` dentro de
# un nombre va escapado: core/audit/details)
_PROGRAM_MARK = ("CASE WHEN instr(detail, 'via=') > 0 THEN substr(detail, instr(detail, 'via=')) "
                 "ELSE substr(detail, instr(detail, 'token=\"')) END")
_TOKEN_EVENT = ("action IN ('api_token_created', 'api_token_rotated', 'api_token_revoked', 'api_token_expired', "
                "'api_token_expiry_changed', 'api_token_disabled', 'api_token_enabled')")


def program_activity(conn: Connection, since: str | None, *, vscode: bool = False) -> list:
    """Lo hecho por los programas (con un token: ``detail`` con «token="<nombre>"»; o por la unidad de red con la
    contraseña de la cuenta: «via=webdav»; con ``vscode``, solo por la extensión), sin los intentos fallidos, y cuándo se
    crearon, rotaron y revocaron tokens, desde una fecha (``None``: desde siempre), lo más reciente primero: el *Ahora* de
    API y WebDAV y el de VS Code. Lo repetido en el mismo minuto (la misma acción, persona y programa) es una sola fila: la
    última, con cuántas fueron (``count``) y cuándo fue la primera (``first_at``). Una sincronización deja miles."""
    where = "at >= ? AND " if since else ""
    programs = "detail LIKE '%via=vscode%'" if vscode else "(detail LIKE '%token=\"%' OR detail LIKE '%via=webdav%')"
    return conn.execute(
        "SELECT a.at, g.first_at, g.count, a.action, a.target, a.detail, a.username, a.user_uid, a.ip FROM ("
        "SELECT MAX(id) AS id, MIN(at) AS first_at, COUNT(*) AS count FROM audit_log "
        f"WHERE {where}(({programs} AND NOT ({_FAILED})) OR {_TOKEN_EVENT}) "
        f"GROUP BY CASE WHEN {_TOKEN_EVENT} THEN id END, substr(at, 1, 16), action, username, {_PROGRAM_MARK}"
        ") g JOIN audit_log a ON a.id = g.id ORDER BY g.id DESC", (since,) if since else ()).fetchall()


def token_history(conn: Connection, name: str, owner_uid: str, label_pair: str) -> list:
    """Cuándo se crearon, rotaron, revocaron, caducaron, cambiaron de caducidad, desactivaron o activaron los tokens de la cuenta
    ``owner_uid`` que se llaman ``name`` (en los cinco últimos, el nombre va en el detalle: ``label_pair``, «label="<nombre>"»;
    también si lo hizo la administración), lo más reciente primero. Cuál es cada uno lo dice ``prefix`` en el detalle. Los pares
    los escribe ``core/audit/details.pair``."""
    return conn.execute(
        "SELECT at, action, detail FROM audit_log WHERE (user_uid = ? OR target_uid = ?) "
        "AND ((action IN ('api_token_created', 'api_token_rotated') AND target = ?) "
        "OR (action IN ('api_token_revoked', 'api_token_expired', 'api_token_expiry_changed', 'api_token_disabled', 'api_token_enabled') "
        "AND detail LIKE ? ESCAPE '\\')) ORDER BY id DESC",
        (owner_uid, owner_uid, name, f"%{escape_like(label_pair)}%")).fetchall()


_FOREVER = "9999"               # después de cualquier fecha ISO: sin final

# De un «target» que es una ruta (``<dirección>:/<carpeta>/…``), la raíz y su primer nivel; vacío si no es una ruta
_TOP_FOLDER = """CASE WHEN instr(target, ':/') = 0 THEN ''
    WHEN instr(substr(target, instr(target, ':/') + 2), '/') = 0 THEN substr(target, 1, instr(target, ':/') + 1)
    ELSE substr(target, 1, instr(target, ':/') + instr(substr(target, instr(target, ':/') + 2), '/')) END"""


def token_activity(conn: Connection, owner_uid: str, token_pair: str, since: str, span: tuple) -> list:
    """Todo lo hecho con un token de la cuenta ``owner_uid`` (``token_pair``, «token="<nombre>"», en el detalle: la unidad de
    red, la API, la extensión) mientras valió (``span``: desde y hasta cuándo; ``None``: sigue), sumado por SQLite sin traer las filas (una sincronización deja miles): una fila por
    dirección, acción y carpeta (:data:`_TOP_FOLDER`), aparte lo de desde ``since`` (``is_recent``), con cuántas
    (``count``), sus bytes subidos (``size``), la primera (``first_at``) y la última (``last_at``)."""
    return conn.execute(
        f"SELECT ip, action, {_TOP_FOLDER} AS folder, CASE WHEN at >= ? THEN 1 ELSE 0 END AS is_recent, "
        "COUNT(*) AS count, "
        f"COALESCE(SUM(CASE WHEN action = 'upload' THEN {_UPLOAD_SIZE} END), 0) AS size, MIN(at) AS first_at, MAX(at) AS last_at "
        "FROM audit_log WHERE user_uid = ? AND at >= ? AND at <= ? AND detail LIKE ? ESCAPE '\\' "
        "GROUP BY ip, action, folder, is_recent",
        (since, owner_uid, span[0], span[1] or _FOREVER, f"%{escape_like(token_pair)}%")).fetchall()


def files_of_token(conn: Connection, owner_uid: str, token_pair: str, span: tuple) -> Iterator:
    """Lo que hizo un token (como en :func:`token_activity`) con un archivo o una carpeta, lo más reciente primero. Se leen de
    una en una: quien llama para cuando ya tiene bastante."""
    return conn.execute(
        "SELECT at, action, target FROM audit_log WHERE user_uid = ? AND at >= ? AND at <= ? AND detail LIKE ? ESCAPE '\\' "
        "AND instr(target, ':/') > 0 ORDER BY at DESC, id DESC",
        (owner_uid, span[0], span[1] or _FOREVER, f"%{escape_like(token_pair)}%"))


def app_tokens_created(conn: Connection, names: list[str]) -> list:
    """Cuándo se crearon los tokens que se llaman así al conectar una aplicación (``flow=connect`` o ``connect-desktop`` en el
    detalle), del más antiguo al más reciente."""
    if not names:
        return []
    marks = ", ".join("?" * len(names))
    return conn.execute(f"""SELECT target, detail FROM audit_log WHERE action = 'api_token_created'
                            AND detail LIKE '%flow=connect%' AND target IN ({marks}) ORDER BY id""",
                        list(names)).fetchall()


def failures_by_ip(conn: Connection, since: str, limit: int = 5000) -> list:
    """Las direcciones con intentos fallidos desde una fecha: ``ip``, ``count`` y el último (``last_at``), de más a menos."""
    return conn.execute(
        f"SELECT ip, COUNT(*) AS count, MAX(at) AS last_at FROM audit_log WHERE at >= ? AND ip IS NOT NULL AND {_FAILED} "
        "GROUP BY ip ORDER BY count DESC, last_at DESC LIMIT ?", (since, limit)).fetchall()


def failures_by_account(conn: Connection, since: str, limit: int = 8) -> list:
    """Con qué nombres se intentó entrar sin acierto (contraseña o código) desde una fecha: ``username``, ``count``, de
    cuántas direcciones (``ips``) y el último (``last_at``), de más a menos. Puede ser un nombre que no existe."""
    return conn.execute(
        "SELECT username, COUNT(*) AS count, COUNT(DISTINCT ip) AS ips, MAX(at) AS last_at FROM audit_log "
        "WHERE at >= ? AND username IS NOT NULL AND action IN ('login_failed', 'mfa_failed') "
        f"AND COALESCE(detail, '') != '{ACCOUNT_DISABLED}' GROUP BY username ORDER BY count DESC, last_at DESC LIMIT ?",
        (since, limit)).fetchall()


def failed_names_since(conn: Connection, since: str) -> int:
    """Con cuántos nombres distintos se intentó entrar sin acierto (contraseña o código) desde una fecha."""
    return conn.execute(
        "SELECT COUNT(DISTINCT username) FROM audit_log WHERE at >= ? AND username IS NOT NULL "
        f"AND action IN ('login_failed', 'mfa_failed') AND COALESCE(detail, '') != '{ACCOUNT_DISABLED}'",
        (since,)).fetchone()[0]


def names_tried_from(conn: Connection, ip: str, since: str) -> list[str]:
    """Los nombres distintos con que se intentó entrar sin acierto desde una dirección desde una fecha."""
    return [row[0] for row in conn.execute(
        f"SELECT DISTINCT username FROM audit_log WHERE at >= ? AND {not_by_index('ip')} = ? AND username IS NOT NULL "
        f"AND action IN ('login_failed', 'mfa_failed') AND COALESCE(detail, '') != '{ACCOUNT_DISABLED}'", (since, ip))]


def logins_by_ip(conn: Connection, ips, since: str) -> dict[str, int]:
    """Cuántas cuentas distintas entraron bien desde cada dirección desde una fecha (las compartidas: una oficina)."""
    found: dict[str, int] = {}
    for part in _chunks(list(ips)):
        marks = ", ".join("?" for _ in part)
        for ip, n in conn.execute(
                f"SELECT ip, COUNT(DISTINCT username) FROM audit_log WHERE at >= ? AND action = 'login' "
                f"AND ip IN ({marks}) GROUP BY ip", (since, *part)):
            found[ip] = n
    return found


def auto_bans_of(conn: Connection, ip: str, since: str) -> int:
    """Cuántos bloqueos automáticos tuvo una dirección desde una fecha (los reincidentes)."""
    return conn.execute("SELECT COUNT(*) FROM audit_log WHERE target = ? AND at >= ? "
                        f"AND {not_by_index('action')} = 'ip_banned' "
                        "AND detail LIKE '%trigger=auto%'", (ip, since)).fetchone()[0]


def ips_seen(conn: Connection, since: str) -> list[str]:
    """Las direcciones distintas de la auditoría desde una fecha (para buscar las de una red: SQLite no sabe de redes)."""
    return [row[0] for row in conn.execute("SELECT DISTINCT ip FROM audit_log WHERE at >= ? AND ip IS NOT NULL",
                                           (since,))]


def seen_span(conn: Connection, ips) -> tuple[str | None, str | None]:
    """La primera y la última vez que aparecen unas direcciones en la auditoría, hicieran lo que hicieran."""
    first = last = None
    for part in _chunks(list(ips)):
        marks = ", ".join("?" for _ in part)
        lo, hi = conn.execute(f"SELECT MIN(at), MAX(at) FROM audit_log WHERE ip IN ({marks})", part).fetchone()
        first = lo if lo and (first is None or lo < first) else first
        last = hi if hi and (last is None or hi > last) else last
    return first, last


def activity_of_username(conn: Connection, tz_offset: str, since: str, username: str) -> list:
    """Lo que se intentó con un nombre desde una fecha (las estadísticas de una cuenta de *Seguridad → Bloqueos*):
    intentos fallidos (``kind`` como en :func:`failures_per_hour`) y entradas buenas (``login``), por día (``day`` en la
    zona de ``tz_offset``) y dirección: ``day``, ``kind``, ``ip``, ``count``."""
    return conn.execute(
        f"SELECT {day_of('at')} AS date, "
        "CASE WHEN action = 'login_failed' AND detail LIKE '%via=webdav%' THEN 'webdav' "
        "ELSE action END AS kind, ip, COUNT(*) AS count FROM audit_log "
        f"WHERE username = ? AND at >= ? AND (({_FAILED}) OR action = 'login') GROUP BY date, kind, ip",
        (tz_offset, username, since)).fetchall()


def seen_span_of_username(conn: Connection, username: str) -> tuple[str | None, str | None]:
    """La primera y la última vez que aparece un nombre en la auditoría (lo hiciera él o se lo hicieran)."""
    first, last = conn.execute(
        "SELECT MIN(at), MAX(at) FROM (SELECT at FROM audit_log WHERE username = ? "
        "UNION ALL SELECT at FROM audit_log WHERE target = ?) seen", (username, username)).fetchone()
    return first, last


def days_of_username(conn: Connection, tz_offset: str, since: str, username: str, action: str) -> list[str]:
    """Los días (en la zona de ``tz_offset``) en que un nombre tuvo esa acción desde una fecha (los bloqueos de una
    cuenta: ``login_blocked``)."""
    return [row[0] for row in conn.execute(
        f"SELECT DISTINCT {day_of('at')} FROM audit_log WHERE username = ? AND at >= ? AND action = ?",
        (tz_offset, username, since, action))]


def account_events(conn: Connection, username: str, actions, limit: int = 200) -> list:
    """Lo que afecta a la seguridad de una cuenta (lo que hizo ella o le hicieron: ``username`` o ``target``), lo más
    reciente primero: ``at``, ``action``, ``username``, ``user_uid``, ``target``, ``detail``, ``ip``."""
    actions = list(actions)
    marks = ", ".join("?" for _ in actions)
    rows = "SELECT id, at, action, username, user_uid, target, detail, ip FROM audit_log"
    of_these = f"{not_by_index('action')} IN ({marks})"
    return conn.execute(
        f"{rows} WHERE username = ? AND {of_these} UNION ALL {rows} WHERE target = ? AND {of_these} "
        "AND (username IS NULL OR username != ?) ORDER BY at DESC, id DESC LIMIT ?",
        (username, *actions, username, *actions, username, limit)).fetchall()


def activity_of_ips(conn: Connection, tz_offset: str, since: str, ips) -> list:
    """Lo que hicieron unas direcciones desde una fecha (las estadísticas de una dirección o red de *Seguridad →
    Bloqueos*): intentos fallidos (``kind`` como en :func:`failures_per_hour`) y entradas buenas (``login``), por día
    (``day`` en la zona de ``tz_offset``), dirección y nombre: ``day``, ``kind``, ``ip``, ``username``, ``count``, ``first_at``,
    ``last_at``."""
    rows = []
    for part in _chunks(list(ips)):
        marks = ", ".join("?" for _ in part)
        rows += conn.execute(
            f"SELECT {day_of('at')} AS date, "
            "CASE WHEN action = 'login_failed' AND detail LIKE '%via=webdav%' THEN 'webdav' "
            "ELSE action END AS kind, ip, username, COUNT(*) AS count, MIN(at) AS first_at, MAX(at) AS last_at FROM audit_log "
            f"WHERE at >= ? AND ip IN ({marks}) AND (({_FAILED}) OR action = 'login') "
            "GROUP BY date, kind, ip, username", (tz_offset, since, *part)).fetchall()
    return rows


# Lo que no es usar un archivo: abrirlo en el visor (una descarga que no se guarda) y el acceso directo de *Quedarme con una*
_NOT_USE = "COALESCE(detail, '') NOT LIKE '%mode=view%' AND COALESCE(detail, '') NOT LIKE '%mode=shortcut%'"


def files_per_day(conn: Connection, tz_offset: str, since: str, actions) -> list:
    """Lo hecho con archivos desde una fecha: cuántos (``count``) y sus bytes (``size``, solo lo subido) por día (``date``,
    en la zona de ``tz_offset``), acción y vía (``via``, las de ``core/vias``)."""
    actions = list(actions)
    return conn.execute(
        f"SELECT {day_of('at')} AS date, action, CASE WHEN action LIKE 'link\\_%' ESCAPE '\\' THEN 'links' "
        "WHEN detail LIKE '%via=vscode%' THEN 'vscode' WHEN detail LIKE '%via=webdav%' THEN 'webdav' "
        "WHEN detail LIKE '%via=api%' OR detail LIKE '%token=\"%' THEN 'api' ELSE 'web' END AS via, "
        f"COUNT(*) AS count, COALESCE(SUM(CASE action WHEN 'upload' THEN {_UPLOAD_SIZE} WHEN 'link_uploaded' THEN {_LINK_UPLOAD_SIZE} END), 0) AS size "
        f"FROM audit_log WHERE at >= ? AND action IN ({','.join('?' * len(actions))}) AND {_NOT_USE} "
        "GROUP BY date, action, via", (tz_offset, since, *actions)).fetchall()


def names_per_day(conn: Connection, tz_offset: str, since: str, action: str) -> list:
    """Quién (``username``) hizo una acción cada día (``date``, en la zona de ``tz_offset``) desde una fecha."""
    return conn.execute(f"SELECT DISTINCT {day_of('at')} AS date, username FROM audit_log WHERE action = ? AND at >= ? "
                        "AND username IS NOT NULL", (tz_offset, action, since)).fetchall()


def people_per_day(conn: Connection, tz_offset: str, since: str, actions) -> list:
    """Quién hizo esas acciones con archivos cada día (``date``, en la zona de ``tz_offset``) desde una fecha: ``username``
    (con el que lo hizo la última vez), ``user_uid`` y ``count``."""
    actions = list(actions)
    return conn.execute(
        "SELECT g.date, a.username, a.user_uid, g.count FROM ("
        f"SELECT {day_of('at')} AS date, MAX(id) AS id, COUNT(*) AS count FROM audit_log WHERE at >= ? "
        f"AND username IS NOT NULL AND action IN ({','.join('?' * len(actions))}) AND {_NOT_USE} "
        "GROUP BY date, COALESCE(user_uid, username)) g JOIN audit_log a ON a.id = g.id",
        (tz_offset, since, *actions)).fetchall()


def edges_of(conn: Connection, start: str, end: str) -> tuple:
    """La primera y la última entrada entre dos fechas (``id`` y ``at``), por el índice, sin leer las demás: si son las
    mismas, lo que se contó de ese tramo sigue valiendo (*Resumen → Tendencias*)."""
    return tuple(tuple(row) for order in ("ASC", "DESC") for row in conn.execute(
        f"SELECT id, at FROM audit_log WHERE at >= ? AND at < ? ORDER BY at {order}, id {order} LIMIT 1", (start, end)))


def recent_ips(conn: Connection, username: str, action: str, since: str, limit: int = 500) -> list[str | None]:
    """Las direcciones de los últimos sucesos de una acción de alguien (la más reciente primero)."""
    return [row[0] for row in conn.execute(
        "SELECT ip FROM audit_log WHERE action = ? AND username = ? AND at >= ? ORDER BY id DESC LIMIT ?",
        (action, username, since, limit))]


def by_others_in_roots(conn: Connection, roots, actions, since: str, user_uid: str, limit: int) -> list:
    """Lo último que han hecho otras personas (no la cuenta ``user_uid`` ni el sistema) con ``actions`` en las carpetas
    de StorageWeb ``roots`` (objetivo ``<raíz>:/…``) desde ``since``, lo más nuevo primero (el Inicio, core/home)."""
    roots, actions = list(roots), list(actions)
    if not roots or not actions:
        return []
    likes = " OR ".join("target LIKE ?" for _ in roots)       # «_» casa con cualquiera: quien llama mira la raíz
    marks = ", ".join("?" for _ in actions)
    return conn.execute(
        f"""SELECT at, username, user_uid, action, target FROM audit_log
            WHERE at >= ? AND action IN ({marks}) AND username IS NOT NULL AND COALESCE(user_uid, '') <> ?
              AND ({likes})
            ORDER BY id DESC LIMIT ?""",
        [since, *actions, user_uid, *(f"{name}:/%" for name in roots), limit]).fetchall()


# --------------------------------------------------------------------------- «Mi actividad» (lo de una persona)

@dataclass(frozen=True)
class Mine:
    """Qué es «lo de» una persona en la auditoría (lo arma ``core/activity``), por el uid de su cuenta (así no se pierde
    al renombrarla): lo que hizo ella (``own``: ``user_uid``), lo que hizo otro sobre su cuenta (``about``) y sus altas
    y bajas en grupos (``member``: ``target_uid``, quien lo hizo es otro) y lo que pasó con sus enlaces (``links``:
    ``target_uid``, el dueño). Va por sus índices (``idx_audit_log_user_uid_at``, ``idx_audit_log_target_uid_at``)."""
    own: tuple = ()
    about: tuple = ()
    member: tuple = ()
    links: tuple = ()
    levels: tuple = ()          # solo estos niveles (vacío = todos): audit.own_activity_level


def _in(values) -> str:
    return ", ".join("?" for _ in values)


def _mine_branches(user_uid: str, mine: Mine) -> list[tuple[str, list]]:
    """Las vías de :class:`Mine`, cada una con su condición: lo que hizo, lo que otro hizo sobre su cuenta, sus enlaces."""
    branches = []
    if mine.own:
        branches.append((f"(user_uid = ? AND action IN ({_in(mine.own)}))", [user_uid, *mine.own]))
    by_others = mine.about + mine.member
    if by_others:
        branches.append((f"(target_uid = ? AND COALESCE(user_uid, '') <> ? AND action IN ({_in(by_others)}))",
                         [user_uid, user_uid, *by_others]))
    if mine.links:
        branches.append((f"(target_uid = ? AND action IN ({_in(mine.links)}))", [user_uid, *mine.links]))
    return branches


def _mine_filters(mine: Mine, since: str | None, text: str) -> tuple[str, list]:
    """Lo que se añade a cada vía: los niveles, desde cuándo y el texto buscado."""
    sql, args = "", []
    if mine.levels:
        sql += f" AND level IN ({_in(mine.levels)})"
        args += list(mine.levels)
    if since:
        sql += " AND at >= ?"
        args.append(since)
    if text:
        # Sin tildes ni mayúsculas (db/sql.folded_like) en el destino (la ruta) y el detalle (el nombre nuevo…)
        target_like, detail_like = folded_like("COALESCE(target, '')"), folded_like("COALESCE(detail, '')")
        sql += f" AND ({target_like} OR {detail_like})"
        args += [contains(text)] * 4
    return sql, args


def _mine_where(user_uid: str, mine: Mine, since: str | None, text: str) -> tuple[str, list]:
    branches = _mine_branches(user_uid, mine)
    sql = "(" + (" OR ".join(b for b, _ in branches) or NONE) + ")"
    args = [a for _, values in branches for a in values]
    extra, more = _mine_filters(mine, since, text)
    return sql + extra, args + more


def mine(conn: Connection, user_uid: str, which: Mine, since: str | None = None, text: str = "", limit: int = 25,
         offset: int = 0, sort: str = "at", descending: bool = True) -> list:
    """Lo de la cuenta ``user_uid`` (:class:`Mine`), lo más nuevo primero (o por ``sort``, una de :data:`SORTS`; lo vacío al
    final); ``since``: desde esa fecha (ISO, UTC); ``text``: ya plegado (``text.fold``), lo que contiene la ruta o el
    detalle."""
    limit, offset = int(limit), max(int(offset), 0)
    if sort == "at":
        # Por fecha (lo de siempre): cada vía lee su índice (user_uid o target_uid, at) ya en orden y se para en las que
        # hacen falta; luego se juntan (UNION: una fila de dos vías, una vez). Con el OR de todas, SQLite ordenaba todo
        # lo de la cuenta para dar 25 (con 60 000 entradas suyas, ~0,3 s)
        way = "DESC" if descending else "ASC"
        extra, more = _mine_filters(which, since, text)
        parts, args = [], []
        for branch, values in _mine_branches(user_uid, which):
            parts.append(f"SELECT * FROM (SELECT * FROM audit_log WHERE {branch}{extra} "
                         f"ORDER BY at {way}, id {way} LIMIT {limit + offset}) part_{len(parts)}")
            args += values + more
        if not parts:
            return []
        return conn.execute(" UNION ".join(parts) + f" ORDER BY at {way}, id {way} LIMIT ? OFFSET ?",
                            [*args, limit, offset]).fetchall()
    where, args = _mine_where(user_uid, which, since, text)
    column = SORTS.get(sort, SORTS["at"])
    order = f"{column} IS NULL, {column} {'DESC' if descending else 'ASC'}, id DESC"
    return conn.execute(f"SELECT * FROM audit_log WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                        [*args, limit, offset]).fetchall()


def count_mine(conn: Connection, user_uid: str, which: Mine, since: str | None = None, text: str = "") -> int:
    where, args = _mine_where(user_uid, which, since, text)
    return conn.execute(f"SELECT COUNT(*) FROM audit_log WHERE {where}", args).fetchone()[0]


def mine_counts(conn: Connection, user_uid: str, kinds: dict[str, Mine], since: str | None = None,
                text: str = "") -> dict[str, int]:
    """Cuántas hay de cada :class:`Mine` de ``kinds`` (los números de cada pestaña de *Mi actividad*) en una sola
    pasada: se cuenta por acción y por si la cuenta lo hizo o era su destino, y cada una suma lo suyo con las mismas
    reglas que :func:`_mine_where`. Todas con los mismos niveles. (Una consulta por cada una recorría lo de la cuenta
    cuatro veces.)"""
    if not kinds:
        return {}
    levels = {m.levels for m in kinds.values()}
    assert len(levels) == 1, "mine_counts: todas con los mismos niveles"
    every = Mine(own=tuple({a for m in kinds.values() for a in m.own}),
                 about=tuple({a for m in kinds.values() for a in m.about + m.member}),
                 links=tuple({a for m in kinds.values() for a in m.links}), levels=levels.pop())
    where, args = _mine_where(user_uid, every, since, text)
    rows = conn.execute("SELECT action, CASE WHEN user_uid = ? THEN 1 ELSE 0 END AS is_actor, "
                        "CASE WHEN target_uid = ? THEN 1 ELSE 0 END AS is_target, "
                        f"COUNT(*) AS count FROM audit_log WHERE {where} GROUP BY 1, 2, 3",
                        [user_uid, user_uid, *args]).fetchall()
    out = {}
    for key, m in kinds.items():
        others = set(m.about + m.member)
        out[key] = sum(n for action, actor, target, n in rows
                       if (actor and action in m.own) or (target and not actor and action in others)
                       or (target and action in m.links))
    return out


def mine_per_day_action(conn: Connection, user_uid: str, which: Mine, since: str, tz_offset: str) -> list:
    """Cuántas de cada acción y día desde ``since`` (día en la zona horaria de StorageWeb, ``tz_offset``: ``+60 minutes``):
    filas ``(day, action, count)``, de las que salen las cifras de la cabecera y las barras de cada día en una consulta."""
    where, args = _mine_where(user_uid, which, since, "")
    return conn.execute(f"SELECT {day_of('at')} AS date, action, COUNT(*) AS count FROM audit_log WHERE {where} "
                        "GROUP BY date, action", [tz_offset, *args]).fetchall()


def _chunks(items: list, size: int = 500):
    """De ``size`` en ``size``: SQLite limita los marcadores de una consulta."""
    for start in range(0, len(items), size):
        yield items[start:start + size]


# Las consultas por rutas (last_on_targets, on_targets, count_on_targets, touched_since) van por el índice
# (target, at): sin ``not_by_index``, SQLite elegía el de la acción o el de la cuenta, que con casi todas
# las filas de esas acciones lee la tabla entera (80 ms frente a 2 con 67 000 filas)
def last_on_targets(conn: Connection, targets, actions, user_uid: str | None = None) -> list:
    """La última de cada una de ``actions`` sobre cada uno de ``targets`` (``<raíz>:/<ruta>``), con quién la hizo; con
    ``user_uid``, solo las de esa cuenta. Una consulta para toda una lista (el índice ``(target, at)``): filas
    ``(target, at, username, user_uid, action, detail)``, una por ruta y acción."""
    targets, actions = list(targets), list(actions)
    if not targets or not actions:
        return []
    rows = []
    for part in _chunks(targets):
        marks, acts = ", ".join("?" for _ in part), ", ".join("?" for _ in actions)
        mine = f" AND {not_by_index('user_uid')} = ?" if user_uid else ""
        rows += conn.execute(
            f"""SELECT target, at, username, user_uid, action, detail FROM (
                  SELECT target, at, username, user_uid, action, detail,
                         ROW_NUMBER() OVER (PARTITION BY target, action ORDER BY at DESC, id DESC) AS n
                  FROM audit_log WHERE target IN ({marks}) AND {not_by_index('action')} IN ({acts}){mine}) numbered
                WHERE n = 1""",
            [*part, *actions, *([user_uid] if user_uid else [])]).fetchall()
    return rows


def _under(prefix: str) -> tuple[str, str]:
    """El intervalo de ``target`` de lo que hay bajo ``prefix`` (``proyectos:/``): ``[prefix, prefix con su último
    carácter siguiente)``, que el índice ``(target, at)`` recorre sin leer la tabla."""
    return prefix, prefix[:-1] + chr(ord(prefix[-1]) + 1)


def last_under(conn: Connection, prefixes) -> dict[str, Row]:
    """La última fila de la auditoría bajo cada uno de ``prefixes`` (``<raíz>:/``: lo último que pasó dentro de una
    carpeta compartida), con quién y qué: ``{prefijo: fila (target, at, username, user_uid, action)}``. Una consulta
    por prefijo, por el índice ``(target, at)``."""
    out = {}
    for prefix in prefixes:
        low, high = _under(prefix)
        row = conn.execute("SELECT target, at, username, user_uid, action FROM audit_log "
                           f"{by_index('idx_audit_log_target_at')} "
                           "WHERE target >= ? AND target < ? ORDER BY at DESC LIMIT 1", (low, high)).fetchone()
        if row is not None:
            out[prefix] = row
    return out


def under(conn: Connection, prefix: str, exact: str = "", limit: int = 50) -> list:
    """Lo último bajo ``prefix`` (``<raíz>:/``) y lo que tiene ``exact`` por destino (la carpeta misma: crearla,
    cambiarla), lo más reciente primero, hasta ``limit``: filas ``(target, at, username, user_uid, action, level, detail)``."""
    low, high = _under(prefix)
    return conn.execute("SELECT target, at, username, user_uid, action, level, detail FROM audit_log "
                        "WHERE (target >= ? AND target < ?) OR target = ? ORDER BY at DESC, id DESC LIMIT ?",
                        (low, high, exact, limit)).fetchall()


def on_targets(conn: Connection, targets, actions, limit: int = 50, user_uid: str | None = None) -> list:
    """Las ``actions`` sobre ``targets`` (``<raíz>:/<ruta>``), la más reciente primero, hasta ``limit``; con
    ``user_uid``, solo las de esa cuenta (la historia de un archivo en el explorador). Filas ``(target, at, username,
    user_uid, action, detail)``."""
    targets, actions = list(targets), list(actions)
    if not targets or not actions:
        return []
    marks, acts = ", ".join("?" for _ in targets), ", ".join("?" for _ in actions)
    mine = f" AND {not_by_index('user_uid')} = ?" if user_uid else ""
    return conn.execute(f"SELECT target, at, username, user_uid, action, detail FROM audit_log WHERE target IN ({marks}) "
                        f"AND {not_by_index('action')} IN ({acts}){mine} ORDER BY at DESC, id DESC LIMIT ?",
                        [*targets, *actions, *([user_uid] if user_uid else []), limit]).fetchall()


def touched_since(conn: Connection, targets, since: str) -> bool:
    """Si alguna acción de StorageWeb tocó alguno de ``targets`` desde ``since`` (Integridad: lo que cambió por
    StorageWeb no es un cambio de fuera)."""
    targets = list(targets)
    if not targets:
        return False
    marks = ", ".join("?" for _ in targets)
    return conn.execute(f"SELECT 1 FROM audit_log WHERE target IN ({marks}) AND at >= ? "
                        f"AND {not_by_index('action')} IN "
                        "('upload', 'copy', 'move', 'rename', 'edit', 'delete', 'mkdir', 'trash_restored', 'link_uploaded') "
                        "LIMIT 1", (*targets, since)).fetchone() is not None


def count_on_targets(conn: Connection, targets, action: str, user_uid: str | None = None) -> list:
    """Cuántas ``action`` hay sobre cada uno de ``targets`` (las que guarda la auditoría: su retención); con
    ``user_uid``, solo las de esa cuenta. Filas ``(target, n)``."""
    targets, rows = list(targets), []
    mine = f" AND {not_by_index('user_uid')} = ?" if user_uid else ""
    for part in _chunks(targets):
        marks = ", ".join("?" for _ in part)
        rows += conn.execute(f"SELECT target, COUNT(*) AS count FROM audit_log WHERE target IN ({marks}) "
                             f"AND {not_by_index('action')} = ?{mine} GROUP BY target",
                             [*part, action, *([user_uid] if user_uid else [])]).fetchall()
    return rows


def last_of(conn: Connection, user_uid: str, action: str):
    """La última ``action`` de la cuenta ``user_uid`` (su último inicio de sesión, su último intento fallido…)."""
    return conn.execute("SELECT * FROM audit_log WHERE user_uid = ? AND action = ? ORDER BY at DESC, id DESC LIMIT 1",
                        (user_uid, action)).fetchone()
