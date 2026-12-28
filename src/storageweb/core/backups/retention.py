"""Qué copias de seguridad se quedan y cuáles se eliminan solas (``maintenance.backup_keep_*``; las de fuera del servidor,
``offsite_keep_*``): por escalones, muchas de las recientes y unas pocas de las antiguas. Aquí, solo la cuenta: la hacen
igual el borrado (:func:`prune`, tras cada copia; ``offsite.send``, fuera), la lista de *Copias* (por qué se guarda cada
una y hasta cuándo), «Ver qué copias se irían», *Ahora* (cuánto se ha llenado cada escalón, :func:`coverage`, y las que se
irán en las próximas, :func:`upcoming`) y el calendario de lo que se tendrá con el tiempo (:func:`forecast`).

Una copia se guarda si la pide algún escalón (:data:`STEPS`): las últimas ``n``, o la más nueva de cada día, semana (de
lunes a domingo), mes o año de los ``n`` últimos, contando el de hoy y en la zona horaria de StorageWeb. Aparte:

* **Nunca se eliminan solas** las protegidas (:data:`PROTECTED`, en su fichero de al lado), las que se suben y, salvo que
  ``backup_rotate_manual`` diga que entran en los escalones, las que se hacen a mano.
* Las que no se podrán restaurar nunca aquí (de una versión anterior, dañadas) no ocupan sitio en ningún escalón: se van a
  los ``backup_unusable_keep_days`` días de saberlo. Las de antes de restaurar, a los ``backup_safety_keep_days``.
* Con ``backup_max_mb``, si las que se quedan por los escalones pasan de ahí, se van antes las más antiguas.
* La más nueva que se puede restaurar se queda siempre.

De qué clase es cada copia lo dice su nombre (:func:`archive.class_of`), no la auditoría: vale también para las de fuera y
después de restaurar una base de datos anterior."""
from __future__ import annotations

import logging
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ...clock import iso_from_ts, parse_iso, utcnow, zone_of
from . import archive

_log = logging.getLogger(__name__)

STEPS = ("latest", "daily", "weekly", "monthly", "yearly")
# El ajuste de cada escalón, tras ``backup_`` u ``offsite_`` (:data:`PLACES`)
STEP_SETTINGS = {"latest": "keep_count", "daily": "keep_daily_count", "weekly": "keep_weekly_count",
                 "monthly": "keep_monthly_count", "yearly": "keep_yearly_count"}
PLACES = ("backup", "offsite")          # en este servidor, fuera de él
# Las políticas ya hechas (los botones de la pestaña Retención), en el orden de STEPS
PRESETS = {"simple": (7, 0, 0, 0, 0), "balanced": (7, 14, 8, 12, 3), "long": (14, 31, 26, 24, 10)}
UNUSABLE = ("older", "damaged")         # no se podrán restaurar nunca aquí (archive.compatibility)
PROTECTED, UNUSABLE_SINCE = "protected", "unusable_since"      # lo que se apunta de una copia al lado (archive.marks)


@dataclass(frozen=True)
class Policy:
    steps: tuple[int, ...]              # cuántas de cada escalón (STEPS); 0 = ese no cuenta
    rotate_manual: bool = False         # si las hechas a mano entran en los escalones
    max_bytes: int = 0                  # 0 = sin límite
    unusable_days: int = 0              # 0 = con la próxima copia
    safety_days: int = 0                # 0 = no se eliminan solas


@dataclass(frozen=True)
class Copy:
    name: str
    at: datetime
    size: int = 0
    compatibility: str = "ok"           # archive.compatibility, o damaged
    protected: bool = False
    unusable_since: datetime | None = None
    kind: str = field(init=False)       # archive.class_of

    def __post_init__(self):
        object.__setattr__(self, "kind", archive.class_of(self.name))


@dataclass(frozen=True)
class Fate:
    """Qué será de una copia: si se queda (``keep``), por qué (``reason``: un escalón, ``protected``, ``manual``,
    ``uploaded``, ``safety``, ``unusable`` o ``last_usable``; si se va, el escalón en cuyo periodo hay otra más nueva,
    ``steps`` —más antigua que todos—, ``unusable``, ``safety`` o ``space``) y hasta qué día, si se sabe (``until``)."""
    keep: bool
    reason: str
    until: date | None = None


def policy(cfg: dict, place: str = "backup") -> Policy:
    """La de los ajustes (``cfg``, los efectivos) para las copias de este servidor o las de fuera (``offsite``: allí solo
    cuentan los escalones; el espacio y los días son del disco de aquí)."""
    maint = cfg["maintenance"]
    steps = tuple(int(maint[f"{place}_{key}"]) for key in STEP_SETTINGS.values())
    manual = bool(maint["backup_rotate_manual"])
    if place == "offsite":
        return Policy(steps, manual)
    return Policy(steps, manual, int(maint["backup_max_mb"]) * 1024 * 1024, int(maint["backup_unusable_keep_days"]),
                  int(maint["backup_safety_keep_days"]))


# --------------------------------------------------------------------------- los periodos de cada escalón

def _index(step: str, day: date) -> int:
    """El número de orden del día, la semana (de lunes a domingo), el mes o el año de ``day``."""
    if step == "daily":
        return day.toordinal()
    if step == "weekly":
        return (day.toordinal() - 1) // 7
    return day.year * 12 + day.month - 1 if step == "monthly" else day.year


def _last_day(step: str, index: int) -> date:
    """El último día del periodo ``index`` (:func:`_index`)."""
    if step == "daily":
        return date.fromordinal(index)
    if step == "weekly":
        return date.fromordinal(index * 7 + 7)
    if step == "monthly":
        year, month = divmod(index + 1, 12)
        return date(year, month + 1, 1) - timedelta(days=1)
    return date(index, 12, 31)


def _by_steps(copies: list[Copy], steps: tuple[int, ...], today: date, zone) -> dict[str, Fate]:
    """Las que pide algún escalón. ``copies``, de la más nueva a la más antigua."""
    kept: dict[str, Fate] = {}
    days = {c.name: c.at.astimezone(zone).date() for c in copies}

    def keep(name: str, step: str, until: date | None = None) -> None:
        found = kept.get(name)
        if found is None:
            kept[name] = Fate(True, step, until)
        elif until and (found.until is None or until > found.until):
            kept[name] = replace(found, until=until)

    for c in copies[:steps[0]]:
        keep(c.name, "latest")
    for step, count in zip(STEPS[1:], steps[1:], strict=True):
        now, seen = _index(step, today), set()
        for c in copies if count else ():
            index = _index(step, days[c.name])
            if now - index >= count:
                break                                   # de aquí en adelante, más antiguas todavía
            if index in seen:
                continue
            seen.add(index)
            # Hasta cuándo: con la semana (el mes, el año) sin acabar, otra más nueva puede ocupar su sitio
            settled = step == "daily" or index < now
            keep(c.name, step, _last_day(step, index + count - 1) if settled else None)
    return kept


def _outdone(c: Copy, steps: tuple[int, ...], today: date, zone) -> str:
    """Por qué no pide ningún escalón la copia ``c``: el primero que llega hasta su día (``daily``… ``yearly``) ya tiene otra
    más nueva de ese periodo; ``steps``, si ninguno llega tan atrás."""
    day = c.at.astimezone(zone).date()
    return next((step for step, count in zip(STEPS[1:], steps[1:], strict=True)
                 if _index(step, today) - _index(step, day) < count), "steps")


# --------------------------------------------------------------------------- qué será de cada una

def _aside(c: Copy, rule: Policy) -> str:
    """Por qué no entra en los escalones la copia ``c`` (el motivo de su :class:`Fate`); vacío si entra."""
    if c.protected:
        return "protected"
    if c.kind == "uploaded" or (c.kind == "manual" and not rule.rotate_manual):
        return c.kind
    if c.kind == "safety":
        return "safety"
    return "unusable" if c.compatibility in UNUSABLE else ""


def plan(copies: Iterable[Copy], rule: Policy, now: datetime, zone) -> dict[str, Fate]:
    """Qué será de cada copia (:class:`Fate`, por su nombre) si se eliminan ahora las que sobran."""
    newest_first = sorted(copies, key=lambda c: (c.at, archive.stamp_of(c.name)[1], c.name), reverse=True)
    today, fates = now.astimezone(zone).date(), {}
    rotating, unusable = [], []
    for c in newest_first:
        aside = _aside(c, rule)
        if not aside:
            rotating.append(c)
        elif aside == "unusable":
            unusable.append(c)
            fates[c.name] = _for_days("unusable", c.unusable_since or now, rule.unusable_days, today, zone)
        elif aside == "safety" and rule.safety_days:
            fates[c.name] = _for_days("safety", c.at, rule.safety_days, today, zone)
        else:
            fates[c.name] = Fate(True, aside)
    kept = _by_steps(rotating, rule.steps, today, zone)
    fates.update({c.name: kept.get(c.name, Fate(False, _outdone(c, rule.steps, today, zone))) for c in rotating})
    best = next((c for c in rotating if c.compatibility == "ok"), None)
    _fit(rule.max_bytes, [*reversed(unusable), *reversed(rotating)], best, fates)
    # Nunca sin ninguna que se pueda restaurar: la más nueva se queda aunque ya le tocara irse
    usable = [c for c in newest_first if c.compatibility == "ok"]
    if usable and not any(fates[c.name].keep for c in usable):
        fates[usable[0].name] = Fate(True, "last_usable")
    return fates


def after_next(copies: Iterable[Copy], rule: Policy, when: datetime, zone) -> dict[str, Fate]:
    """Qué será de cada una al hacer, en ``when``, la próxima automática (de lo que ocupa la más nueva)."""
    copies = list(copies)
    coming = _coming(copies, when)
    return {name: fate for name, fate in plan([*copies, coming], rule, when, zone).items() if name != coming.name}


def _coming(copies: list[Copy], when: datetime) -> Copy:
    """La automática que se hará en ``when``, de lo que ocupa la más nueva."""
    size = max(copies, key=lambda c: c.at).size if copies else 0
    return Copy(f"{archive.PREFIX}{when.astimezone(timezone.utc):%Y%m%d-%H%M%S}-99999{archive.SUFFIX}", when, size)


def upcoming(copies: Iterable[Copy], rule: Policy, runs: Iterable[datetime], zone, limit: int) -> list[tuple[datetime, dict[str, Fate]]]:
    """Las de ahora que se eliminarán al hacer cada una de las próximas automáticas (``runs``, cuándo), con su :class:`Fate`:
    solo las veces que se va alguna, como mucho ``limit``."""
    left, out = list(copies), []
    mine = {c.name for c in left}
    for when in runs:
        if len(out) == limit or not mine:
            break
        left.append(_coming(left, when))
        fates = plan(left, rule, when, zone)
        left = [c for c in left if fates[c.name].keep]
        gone = {name: fates[name] for name in fates if name in mine and not fates[name].keep}
        if gone:
            out.append((when, gone))
            mine -= gone.keys()
    return out


def coverage(copies: Iterable[Copy], rule: Policy, now: datetime, zone) -> dict[str, list[Copy | None]]:
    """Cuánto se ha llenado cada escalón que cuenta: un sitio por copia que puede guardar, de hoy hacia atrás, con la que lo
    ocupa (la más nueva de ese día, semana, mes o año) o ``None``. Una copia puede estar en varios."""
    rotating = sorted((c for c in copies if not _aside(c, rule)), key=lambda c: c.at, reverse=True)
    today, out = now.astimezone(zone).date(), {}
    for step, count in zip(STEPS, rule.steps, strict=True):
        if not count:
            continue
        places = {}
        for i, c in enumerate(rotating):
            places.setdefault(i if step == "latest" else _index(step, today) - _index(step, c.at.astimezone(zone).date()), c)
        out[step] = [places.get(i) for i in range(count)]
    return out


def _for_days(reason: str, since: datetime, days: int, today: date, zone) -> Fate:
    """Se queda ``days`` días desde ``since``."""
    until = since.astimezone(zone).date() + timedelta(days=days)
    return Fate(True, reason, until) if days and today <= until else Fate(False, reason)


def _fit(max_bytes: int, oldest_first: list[Copy], best: Copy | None, fates: dict[str, Fate]) -> None:
    """Si las que se quedan ocupan más de ``max_bytes`` (0 = sin límite), fuera las primeras de ``oldest_first`` hasta que
    quepan; ``best``, la más nueva que se puede restaurar, no se toca."""
    used = sum(c.size for c in oldest_first if fates[c.name].keep)
    for c in oldest_first if max_bytes else ():
        if used <= max_bytes:
            return
        if fates[c.name].keep and c is not best:
            fates[c.name] = Fate(False, "space")
            used -= c.size


# --------------------------------------------------------------------------- las copias de la carpeta

def copy_of(name: str, size: int, created_at: str, compatibility: str = "ok", marks: dict | None = None) -> Copy:
    """Una copia para :func:`plan`. Cuándo se hizo lo dice su nombre; si no, la fecha del fichero (``created_at``)."""
    marks = marks or {}
    at = archive.stamp_of(name)[0] or parse_iso(created_at) or utcnow()
    return Copy(name, at, size, compatibility, bool(marks.get(PROTECTED)), parse_iso(marks.get(UNUSABLE_SINCE) or ""))


def _read(path: Path) -> Copy:
    stat = path.stat()
    try:
        compatibility = archive.compatibility(archive.info(path)["manifest"])
    except archive.BackupError:
        compatibility = "damaged"
    return copy_of(path.name, stat.st_size, iso_from_ts(stat.st_mtime), compatibility, archive.marks(path))


def prune(folder: Path, rule: Policy, cfg: dict, made: Path | None = None) -> list[str]:
    """Elimina de ``folder`` las que ya no se guardan (nunca ``made``, la que se acaba de hacer) y devuelve sus nombres. De
    paso apunta desde cuándo no se puede restaurar una copia. Una que no se deja borrar (abierta por otro programa) se queda
    para la próxima vez."""
    now, removed = utcnow(), []
    copies = [_read(p) for p in archive.list_backups(folder)]
    for c in copies:
        lost = c.compatibility in UNUSABLE
        if lost != bool(c.unusable_since):
            with suppress(OSError):                     # sin poder apuntarlo, los días empiezan a contar otra vez
                archive.mark(folder / c.name, UNUSABLE_SINCE, now.isoformat(timespec="seconds") if lost else None)
    for name, fate in plan(copies, rule, now, zone_of(cfg)).items():
        if fate.keep or (made and name == made.name):
            continue
        try:
            archive.remove(folder / name)
            removed.append(name)
        except OSError as exc:
            _log.warning("Could not delete the backup %s: %s", name, exc)
    return removed


def protected_names(folder: Path) -> set[str]:
    """Las protegidas de ``folder``: tampoco se eliminan solas fuera del servidor."""
    return {p.name for p in archive.list_backups(folder) if archive.marks(p).get(PROTECTED)}


# --------------------------------------------------------------------------- lo que se tendrá con el tiempo

def forecast(rule: Policy, every_hours: float, size: int, now: datetime, zone) -> list[tuple[datetime, str]]:
    """Las que habría dentro de unos años haciendo una automática cada ``every_hours`` horas de ``size`` bytes: cuándo se
    hizo cada una y el escalón que la guarda, de la más nueva a la más antigua."""
    daily, weekly, monthly, yearly = rule.steps[1:]
    horizon = now - timedelta(days=max(daily, weekly * 7, monthly * 31, yearly * 366) + 1)
    step, at, copies = timedelta(hours=every_hours), now, []
    while at > horizon or len(copies) < rule.steps[0]:
        copies.append(Copy(f"{archive.PREFIX}{at:%Y%m%d-%H%M%S}{archive.SUFFIX}", at, size))
        # Pasadas las últimas, con una al día basta: los demás escalones se quedan con la más nueva de cada día
        at -= step if len(copies) < rule.steps[0] + 1 else max(step, timedelta(days=1))
    # Todas automáticas, buenas y ya en orden: bastan los escalones y el espacio, sin pasar por plan (se hace en cada visita)
    fates = _by_steps(copies, rule.steps, now.astimezone(zone).date(), zone)
    kept = [c for c in copies if c.name in fates]
    _fit(rule.max_bytes, kept[::-1], copies[0], fates)
    return [(c.at, fates[c.name].reason) for c in kept if fates[c.name].keep]
