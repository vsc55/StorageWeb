"""El registro de auditoría (tabla ``audit_log``): la única puerta a ``db/repositories/audit``. Nada más de la
aplicación (la web, la CLI, el resto de core) importa ese repositorio (``tests/unit/test_data_doors.py``).

Anotar es :func:`log` (todo lo que hace una persona o StorageWeb solo; en las vistas, ``web/guards.audit_event``): guarda
el suceso con su nivel, la cuenta de quien lo hizo y la de a quién le pasa, avisa a quien escucha (:func:`listen`: las
notificaciones, las herramientas de desarrollo) y lo reenvía al SIEM. Leer es la página *Seguridad → Auditoría* y su API
(:func:`recent`, :func:`count`, el CSV), el *Resumen*, la ficha de una persona, *Mi actividad* (``Mine``…) y las
novedades de *Inicio*. No hay reglas aparte: aquí están las del repositorio con el mismo nombre."""
from __future__ import annotations

from ..db.repositories import audit as repo

# Anotar y escuchar
log = repo.log
listen = repo.listen


def unlisten(fn) -> None:
    """Deja de avisar a ``fn`` (lo contrario de :func:`listen`; las herramientas de desarrollo, al desmontarse)."""
    if fn in repo.LISTENERS:
        repo.LISTENERS.remove(fn)


# La página de auditoría, su API y su CSV
SORTS = repo.SORTS
CSV_COLUMNS = repo.CSV_COLUMNS
csv_cells = repo.csv_cells
recent = repo.recent
count = repo.count
count_since = repo.count_since
counts_since = repo.counts_since
details_since = repo.details_since          # cuántos de una acción por detalle (Integridad: intentos por vía)
recent_of = repo.recent_of                  # los últimos de varias acciones (Integridad: «Lo último»)
count_levels_since = repo.count_levels_since      # los avisos de la semana (warning y más)

# La retención (mantenimiento) y las tendencias del *Resumen*
oldest_ts = repo.oldest_ts
purge_before = repo.purge_before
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
levels_between = repo.levels_between            # Seguridad → Auditoría → Resumen: el gráfico por nivel
top_of = repo.top_of                            # lo más frecuente (acciones, personas, direcciones)
distinct_since = repo.distinct_since
oldest = repo.oldest                            # la entrada más antigua (la banda, la retención)
count_before = repo.count_before                # lo que borraría una retención
via_per_day = repo.via_per_day                  # lo hecho por los programas, por día y vía (Aplicaciones y API)
app_tokens_created = repo.app_tokens_created    # cómo se conectó cada aplicación (navegador o cuenta del sistema)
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
mine_count = repo.mine_count
mine_per_day_action = repo.mine_per_day_action
last_of = repo.last_of
last_on_targets = repo.last_on_targets
count_on_targets = repo.count_on_targets
on_targets = repo.on_targets
touched_since = repo.touched_since
by_others_in_roots = repo.by_others_in_roots
