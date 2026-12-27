"""El registro de auditoría (tabla ``audit_log``): la única puerta a ``db/repositories/audit``. Nada más de la
aplicación (la web, la CLI, el resto de core) importa ese repositorio (``tests/unit/test_data_doors.py``).

Anotar es :func:`log` (todo lo que hace una persona o StorageWeb solo; en las vistas, ``web/guards.audit_event``): guarda
el suceso con su nivel, la cuenta de quien lo hizo y la de a quién le pasa, avisa a quien escucha (:func:`listen`: las
notificaciones, las herramientas de desarrollo) y lo reenvía al SIEM. Leer es la página *Seguridad → Auditoría* y su API
(:func:`recent`, :func:`count`, el CSV), el *Resumen*, la ficha de una persona, *Mi actividad* (``Mine``…) y las
novedades de *Inicio*. Casi todo es el repositorio con el mismo nombre; lo propio de aquí es la retención (lo que
borra la tarea de mantenimiento ``audit_cleanup``, :func:`delete_before_days`) y el aviso de que no llega al SIEM."""
from __future__ import annotations

from collections.abc import Iterator
from sqlite3 import Connection

from .. import maintenance
from ... import siem
from ...clock import iso_ago
from ...db.repositories import audit as repo
from ...i18n import N_, _, _l
from ..alerts import alert, source
from .details import detail_of, pair, value_of


# Anotar y escuchar
log = repo.log
listen = repo.listen


def unlisten(fn) -> None:
    """Deja de avisar a ``fn`` (lo contrario de :func:`listen`; las herramientas de desarrollo, al desmontarse)."""
    if fn in repo.LISTENERS:
        repo.LISTENERS.remove(fn)


# La página de auditoría, su API y su CSV
SORTS = repo.SORTS
EXPORT_COLUMNS = repo.EXPORT_COLUMNS
csv_cells = repo.csv_cells
recent = repo.recent
count = repo.count
count_since = repo.count_since
counts_since = repo.counts_since
of_actions_since = repo.of_actions_since
upload_sizes = repo.upload_sizes
upload_counts = repo.upload_counts
count_by_detail_since = repo.count_by_detail_since          # cuántos de una acción por detalle (Integridad: intentos por vía)
recent_of = repo.recent_of                  # los últimos de varias acciones (Integridad: «Lo último»)
count_levels_since = repo.count_levels_since      # los avisos de la semana (warning y más)

# La retención (mantenimiento) y las tendencias del *Resumen*
delete_before = repo.delete_before
per_day = repo.per_day
details_per_day = repo.details_per_day
count_between = repo.count_between
people_since = repo.people_since
busiest_people = repo.busiest_people
recent_ips = repo.recent_ips                      # «inicio de sesión desde una dirección nueva»
# *Seguridad → Bloqueos → Ahora*: los intentos fallidos por hora y de qué direcciones
per_hour = repo.per_hour
FAILED_ACTIONS = repo.FAILED_ACTIONS
failures_per_hour = repo.failures_per_hour
names_like = repo.names_like                    # «Quién» del registro: los nombres que no son una cuenta
levels_between = repo.levels_between            # Seguridad → Auditoría → Ahora: el gráfico por nivel
top_of = repo.top_of                            # lo más frecuente (acciones, personas, direcciones)
distinct_since = repo.distinct_since
oldest = repo.oldest                            # la entrada más antigua (la banda, la retención)
count_before = repo.count_before                # lo que borraría una retención
via_per_day = repo.via_per_day                  # lo hecho por los programas, por día y vía (API y WebDAV)

program_activity = repo.program_activity
ACCOUNT_DISABLED = repo.ACCOUNT_DISABLED    # el detalle de una contraseña buena de una cuenta desactivada: no es un fallo


def token_history(conn: Connection, name: str, owner_uid: str) -> list:
    """Lo que le ha pasado al token ``name`` de la cuenta ``owner_uid`` (creado, rotado, revocado, caducado), lo más reciente
    primero."""
    return repo.token_history(conn, name, owner_uid, pair("label", name))


def token_activity(conn: Connection, name: str, owner_uid: str, since: str, span: tuple) -> list:
    """Todo lo hecho con ese token mientras valió (``span``: desde y hasta cuándo; ``None``: sigue), ya sumado por dirección, acción y carpeta (``repo.token_activity``)."""
    return repo.token_activity(conn, owner_uid, pair("token", name), since, span)


def files_of_token(conn: Connection, name: str, owner_uid: str, span: tuple) -> Iterator:
    """Los sucesos de ese token con un archivo o una carpeta, de uno en uno y lo más reciente primero."""
    return repo.files_of_token(conn, owner_uid, pair("token", name), span)


def app_tokens_created(conn: Connection, names: list[str]) -> dict[str, str]:
    """Cómo se creó cada token de una aplicación conectada, por su nombre: ``connect`` (desde el navegador) o
    ``connect-desktop`` (con la cuenta del sistema); el último si hay varios con el mismo nombre."""
    return {row["target"]: value_of(row["detail"], "flow") for row in repo.app_tokens_created(conn, names)}


failures_by_ip = repo.failures_by_ip
failures_by_account = repo.failures_by_account
ips_seen = repo.ips_seen
seen_span = repo.seen_span
activity_of_username = repo.activity_of_username
seen_span_of_username = repo.seen_span_of_username
days_of_username = repo.days_of_username
account_events = repo.account_events
names_tried_from = repo.names_tried_from
logins_by_ip = repo.logins_by_ip
auto_bans_of = repo.auto_bans_of
failed_names_since = repo.failed_names_since
activity_of_ips = repo.activity_of_ips

# Lo de una persona: su ficha (lo último), *Mi actividad* y las novedades de *Inicio*
for_user = repo.for_user
Mine = repo.Mine
mine = repo.mine
count_mine = repo.count_mine
mine_counts = repo.mine_counts
mine_per_day_action = repo.mine_per_day_action
last_of = repo.last_of
last_on_targets = repo.last_on_targets
count_on_targets = repo.count_on_targets
on_targets = repo.on_targets
last_under = repo.last_under
under = repo.under
touched_since = repo.touched_since
by_others_in_roots = repo.by_others_in_roots


# --------------------------------------------------------------------------- retención y SIEM

def delete_before_days(conn: Connection, days: int) -> int:
    """Borra las entradas de auditoría de hace más de ``days`` días."""
    if days <= 0:
        return 0
    return repo.delete_before(conn, iso_ago(days=days))


@maintenance.task("audit_cleanup", minutes=1440, needs=lambda cfg: bool(cfg["maintenance"]["audit_keep_days"]),
                  page="maintenance", field="maintenance.audit_keep_days", order=20, icon="audit", topic="records",
                  details_page="audit", audit_links={"removed": "audit_cleaned"}, label=_l("Audit retention"),
                  hint=_l("Deletes the audit entries older than the retention."))
def _cleanup_audit(conn: Connection, cfg: dict, run: maintenance.Run) -> None:
    days = cfg["maintenance"]["audit_keep_days"]
    if not days:
        run.note(N_("The audit retention is off (0 days): nothing is deleted."))
        return
    removed = delete_before_days(conn, days)
    if removed:
        log(conn, "audit_cleaned", None, username=run.by, ip=run.ip, detail=detail_of(count=removed))
    run.figure("removed", removed, N_("Entries older than %(days)s days deleted"), "fixed", days=days)


@source("audit_forward", order=35)
def _audit_forward_failing(ctx):
    """El reenvío de la auditoría al SIEM falla (lo último que se intentó no llegó)."""
    status = siem.FORWARDER.status()
    if not status["active"] or not status["failing"]:
        return []
    return [alert("warn", "audit_forward_failing", _("The audit log is not reaching the SIEM"),
                  status["last_error"], "audit", _("See the settings"), "siem-title")]
