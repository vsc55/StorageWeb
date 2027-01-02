"""*Seguridad → Auditoría*: una página con el registro y sus ajustes (antes *Auditoría* y *Registro de auditoría*). Las
direcciones de antes, los filtros nuevos (buscar en todo, periodo, temas), Ahora (periodos hasta todo, quién con su
nombre, la frase de un intento fallido), lo que borraría la retención, «Eliminar las antiguas ahora» y «Enviar una prueba» sin
recargar, el ajuste de *Mi actividad* por niveles y los atajos de días."""
from __future__ import annotations

import json
import re
from html import unescape

import pytest

from storageweb.core import audit
from storageweb.core.audit.details import detail_of
from storageweb.db.repositories import users
from storageweb.web.context import get_db
from tests.helpers import add_user, audit_log_part, login, signed_in, update_settings, visible


URL = "/admin/settings/audit"
JSON = {"Accept": "application/json"}


def _log(app, action, target=None, username="ana", detail=None, ip="10.0.0.1", level=None):
    with app.app_context():
        audit.log(get_db(), action, target, username=username, detail=detail, ip=ip, level=level)


def _named(client, app, action, **pairs):
    """Los nombres que la ventana de una entrada pone a los valores de su detalle."""
    _log(app, action, detail=detail_of(**pairs))
    html = client.get(f"{URL}?action={action}").get_data(as_text=True)
    return json.loads(unescape(re.search(r"data-entry='([^']+)'", html).group(1)))["named"]


def test_the_window_of_an_entry_says_the_task_by_its_name(admin, app):
    """El nombre de cada tarea, el mismo que en *Sistema → Mantenimiento*, y no su código."""
    client, _token = admin
    html = client.get(URL).get_data(as_text=True)
    assert json.loads(html.split('id="audit-keys">')[1].split("</script>")[0])["task"] == "Tarea"
    assert _named(client, app, "maintenance_ran", task="finder_index", checked=3) == {"task": "Índice de búsqueda"}


def test_the_window_of_an_entry_names_its_codes(admin, app):
    """Los códigos, con su nombre; lo que no lo tiene (un número, una ruta, un nombre) no sale en ``named``."""
    client, _token = admin
    assert _named(client, app, "login_failed", method="local", reason="bad_password", stage="verify") == {
        "method": "Local", "reason": "Contraseña equivocada", "stage": "El código, al iniciar sesión"}
    assert _named(client, app, "role_changed", from_="user", to="admin", method="inventado") == {
        "from": "Usuario", "to": "Administrador"}
    assert _named(client, app, "move", to="user", size=12) == {}                # ``to`` solo es un rol si cambia un rol
    assert _named(client, app, "user_imported", kind="created")["kind"] == "Cuenta nueva"
    assert _named(client, app, "integrity_changed", kind="created")["kind"] == "Apareció fuera"
    named = _named(client, app, "settings_updated", section=["finder", "trash"], fields="trash.enabled", enabled=False)
    assert named["section"] == "Buscador, Papelera" and named["enabled"] == "No"
    assert "trash.enabled" not in named["fields"]
    named = _named(client, app, "preferences_updated", widgets=["space", "activity:list@1"], theme="dark",
                   channels="none")
    assert named["widgets"] == "Mi carpeta, Mi actividad (Solo la lista)" and named["theme"] == "Oscuro"
    assert named["channels"] == "Sin canal"


def test_one_page_and_the_old_addresses(admin):
    client, _token = admin
    html = client.get(URL).get_data(as_text=True)
    for tab in ("Ahora", "Registro", "Ajustes", "SIEM"):
        assert f"<legend>{tab}</legend>" in html
    assert 'id="audit-band"' in html and 'id="audit-form"' in html and 'form="audit-form"' in html


def test_new_filters(admin, app):
    """Buscar en todo (sin tildes ni mayúsculas, también en el detalle), los temas (varios) y las etiquetas de lo
    puesto, que se quitan una a una; la exportación con los mismos filtros."""
    client, _token = admin
    _log(app, "upload", "home:/Presupuesto Año.xlsx")
    _log(app, "download", "home:/otra.txt")
    _log(app, "ip_banned", "203.0.113.9", username=None, detail='trigger=auto reason=trap name="admin"')
    log = audit_log_part(client.get(URL + "?q=ano").get_data(as_text=True))
    assert "Presupuesto Año.xlsx" in log and "otra.txt" not in log
    log = audit_log_part(client.get(URL + "?q=trap").get_data(as_text=True))
    assert "203.0.113.9" in log and "otra.txt" not in log
    html = client.get(URL + "?topic=security&topic=sharing").get_data(as_text=True)
    log = audit_log_part(html)
    assert "203.0.113.9" in log and "otra.txt" not in log
    # Lo puesto, en su control: «Qué» resaltado y su ✕ quita los temas; cuántas hay en total, en la paginación
    assert 'class="audit-pick is-active"' in log and 'class="audit-x" href="/admin/settings/audit"' in log
    assert "en total" in log and "audit-chips" not in log
    csv = client.get("/admin/settings/audit/export?format=csv&topic=files&q=presupuesto").get_data(as_text=True)
    assert "Presupuesto" in csv and "otra.txt" not in csv and "203.0.113.9" not in csv


@pytest.mark.parametrize("period", ["24h", "7d", "30d", "6m", "1y", "all"])
def test_summary_periods(admin, app, period):
    client, _token = admin
    add_user(app, "luis", display_name="Luis Martín")
    _log(app, "upload", "home:/a.txt", username="luis")
    _log(app, "login_failed", None, username="admin", level="warning")
    page = visible(client.get(URL + f"?period={period}").get_data(as_text=True))
    assert "Luis Martín" in page                                            # quién, con su nombre
    assert "Intento fallido como admin" in page                    # el nombre probado, al final


def test_would_remove_and_clean_now(admin, app):
    client, token = admin
    with app.app_context():
        conn = get_db()
        audit.log(conn, "upload", "home:/vieja.txt", username="ana")
        conn.execute("UPDATE audit_log SET at = '2020-01-01T00:00:00+00:00' WHERE target = 'home:/vieja.txt'")
        conn.commit()
    got = client.get("/admin/settings/audit/would-delete?days=30").get_json()
    assert got["count"] == 1 and got["days"] == 30
    assert client.get("/admin/settings/audit/would-delete?days=0").get_json()["count"] == 0
    h = {**JSON, "X-CSRF-Token": token}
    got = client.post("/admin/settings/audit/cleanup", headers=h).get_json()
    assert got["ok"] is False                                               # sin retención: no hay nada que limpiar
    update_settings(app, maintenance={"audit_keep_days": 30})
    got = client.post("/admin/settings/audit/cleanup", headers=h).get_json()
    assert got["ok"] and "1" in got["message"]


def test_send_a_test_without_reloading(admin, app, tmp_path):
    client, token = admin
    got = client.post("/admin/settings/audit/forward/test", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert got["ok"] is False and "syslog" in got["message"]
    update_settings(app, audit={"file": str(tmp_path / "audit.jsonl")})
    got = client.post("/admin/settings/audit/forward/test", headers={**JSON, "X-CSRF-Token": token}).get_json()
    assert got["ok"] and (tmp_path / "audit.jsonl").read_text(encoding="utf-8")


def test_quick_days_mark_the_value(admin, app):
    client, _token = admin
    # Se cambia en Mantenimiento → Cuánto se guarda (aquí, un enlace), con sus atajos y lo que borraría
    assert "#f-maintenance-audit_keep_days" in client.get(URL).get_data(as_text=True)
    update_settings(app, maintenance={"audit_keep_days": 0})
    html = client.get("/admin/settings/maintenance?keep_view=panels").get_data(as_text=True)
    assert 'name="maintenance_audit_keep_days" value="0"' in html and 'data-would-delete=' in html and "Se guarda todo." in html
    update_settings(app, maintenance={"audit_keep_days": 365})
    html = client.get("/admin/settings/maintenance?keep_view=table").get_data(as_text=True)
    assert 'name="maintenance_audit_keep_days" value="365"' in html


def test_my_activity_from_a_level(make_app):
    """Lo que cada persona ve de lo suyo, desde el nivel de ``audit.own_activity_level``."""
    app = make_app({})
    client, _csrf = signed_in(app, "ana", csrf_url=None)
    _log(app, "login", None, username="ana")                                # información
    _log(app, "login_failed", None, username="ana", level="warning")       # aviso
    text = visible(client.get("/profile/activity?view=table&period=all&topic=account").get_data(as_text=True))
    assert "Iniciaste sesión" in text and "fallido con tu nombre" in text
    update_settings(app, audit={"own_activity_level": "warning"})
    text = visible(client.get("/profile/activity?view=table&period=all&topic=account").get_data(as_text=True))
    assert "Iniciaste sesión" not in text and "fallido con tu nombre" in text


def test_the_summary_comes_when_its_tab_opens(admin, app):
    """Calcularlo cuesta y casi siempre se abre el registro: sin pedirlo, un hueco que su pestaña trae al abrirse
    (data-tab-load, admin/forms.js); con ?summary=1 o un periodo, entero."""
    client, _token = admin
    _log(app, "login_failed", None, username="admin", level="warning")
    html = client.get(URL).get_data(as_text=True)
    assert 'id="audit-summary" data-tab-load="/admin/settings/audit?summary=1"' in html
    assert "Lo importante" not in visible(html)
    html = client.get(URL + "?summary=1").get_data(as_text=True)
    assert "data-tab-load" not in html and "Lo importante" in visible(html)


def test_summary_days_are_those_of_the_time_zone(app):
    """Cada columna, un día de la zona horaria de StorageWeb (no de UTC): lo de un minuto antes y un minuto después de
    la medianoche de ayer (en Madrid, las 23:00 UTC) cae en días distintos."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    from storageweb.core.audit import page as audit_page
    zone = ZoneInfo("Europe/Madrid")
    midnight = datetime.combine(datetime.now(zone).date() - timedelta(days=1), datetime.min.time(), zone)
    with app.app_context():
        conn = get_db()
        for when, target in ((midnight - timedelta(minutes=1), "antes"), (midnight + timedelta(minutes=1), "después")):
            audit.log(conn, "upload", target, username="ana", level="warning")
            conn.execute("UPDATE audit_log SET at = ? WHERE target = ?",
                         (when.astimezone(timezone.utc).isoformat(timespec="seconds"), target))
        conn.commit()
        cols = audit_page.summary(conn, {"timezone": "Europe/Madrid"}, "7d")["columns"]
    assert [c["parts"]["warning"] for c in cols[-3:-1]] == [1, 1]
    assert cols[-2]["bucket"] == midnight.date().isoformat()


def test_the_hint_comes_from_the_kind_of_error():
    """En Windows el texto del error viene traducido («…denegó expresamente dicha conexión»): la pista sale de la clase."""
    from storageweb.web.views.settings.audit import hint_of
    assert "colector" in hint_of("[WinError 10061] No se puede establecer una conexión", "ConnectionRefusedError")
    assert "CA" in hint_of("algo raro", "SSLCertVerificationError")
    assert hint_of("algo raro", "ValueError") == ""


def test_the_siem_example_in_parts():
    """El ejemplo del SIEM por partes (cada una con su color): unidas, la línea exacta que se envía en cada formato, y
    cada dato en la suya."""
    from storageweb import siem
    from storageweb.web.views.settings.audit import FORMATS, SAMPLE, sample_tokens
    for fmt in FORMATS:
        line = siem.format_syslog(SAMPLE, fmt, "local0", host="storageweb")
        tokens = sample_tokens(line)
        assert "".join(text for _kind, text in tokens) == line, fmt
        kinds = {kind: text for kind, text in reversed(tokens)}       # la primera de cada clase
        assert kinds["pri"] == "<130>" and kinds["msgid"] == "ip_banned" and kinds["host"] == "storageweb", fmt
    parts = dict((k, t) for k, t in sample_tokens(siem.format_syslog(SAMPLE, "rfc5424", "local0", host="x")) if k == "sdid")
    assert parts == {"sdid": "storageweb@32473"}
    cef = [t for k, t in sample_tokens(siem.format_syslog(SAMPLE, "cef", "local0", host="x")) if k == "key"]
    assert cef[:2] == ["rt", "src"]
    assert sample_tokens("lo que sea") == [("msg", "lo que sea")]           # sin cabecera: entero, sin colores


def test_levels_with_the_same_buttons(admin, app):
    """Ajustes → Niveles: «Se guarda» y «Lo ve cada persona» con los mismos botones que el «Desde» del SIEM; lo de
    debajo de lo que se guarda, tachado en los otros dos, y cada barra desde lo que abarca. Se guarda con el
    formulario de la página (los botones son suyos con form=)."""
    import re

    from tests.helpers import page_form, stored_settings
    client, token = admin
    update_settings(app, audit={"min_level": "info", "own_activity_level": "debug", "forward_min_level": "warning"})
    html = client.get(URL).get_data(as_text=True)

    def group(name):
        return re.search(r'data-level-group="' + name + r'">(.*?)</span>', html, re.S).group(1)

    def unstored(name):
        return re.findall(r'class="segment is-unstored"[^>]*><input[^>]*value="(\w+)"', group(name))

    assert unstored("audit_min_level") == []
    assert unstored("audit_own_activity_level") == ["debug"] == unstored("audit_forward_min_level")
    bars = dict(re.findall(r'data-level-bar="(\w+)">(.*?)</span>', html, re.S))
    assert bars["audit_min_level"].count('class="is-active"') == 4                   # desde Información
    assert bars["audit_own_activity_level"].count('class="is-active"') == 4          # elegido Depuración, pero no se guarda
    data = page_form(client, URL)
    data.update({"_csrf": token, "audit_own_activity_level": "warning"})
    assert client.post(URL, data=data).status_code in (200, 302)
    assert stored_settings(app)["audit"]["own_activity_level"] == "warning"


def test_header_b_filters(admin, app):
    """La cabecera del registro: el nivel con la escala entera (también «Información y más»), la IP o una red, de un
    día a otro, y lo que se pone desde la tabla (quién, nivel, acción, IP: enlaces)."""
    from datetime import datetime, timedelta, timezone
    client, _token = admin
    _log(app, "upload", "home:/info.txt", ip="203.0.113.7")
    _log(app, "login_failed", None, username="ana", ip="198.51.100.9", level="warning")
    _log(app, "search", "home:/depurar", ip="203.0.113.200", level="debug")
    log = audit_log_part(client.get(URL + "?min_level=info").get_data(as_text=True))
    assert "info.txt" in log and "depurar" not in log
    log = audit_log_part(client.get(URL + "?ip=203.0.113.0/24").get_data(as_text=True))
    assert "info.txt" in log and "depurar" in log and "198.51.100.9" not in log
    log = audit_log_part(client.get(URL + "?ip=203.0.113.7").get_data(as_text=True))
    assert "info.txt" in log and "depurar" not in log
    assert "info.txt" in audit_log_part(client.get(URL + "?ip=no-es-una-ip").get_data(as_text=True))   # no vale: sin filtro
    assert "info.txt" not in audit_log_part(client.get(URL + "?ip=2001:db8::/32").get_data(as_text=True))
    # De un día a otro (los dos incluidos): una entrada de hace 10 días, fuera de «ayer a hoy»
    with app.app_context():
        conn = get_db()
        conn.execute("UPDATE audit_log SET at = ? WHERE target = 'home:/info.txt'",
                     ((datetime.now(timezone.utc) - timedelta(days=10)).isoformat(timespec="seconds"),))
        conn.commit()
    today = datetime.now(timezone.utc).date()
    log = audit_log_part(client.get(URL + f"?period=custom&from={today - timedelta(days=1)}&to={today}").get_data(as_text=True))
    assert "info.txt" not in log and "depurar" in log
    log = audit_log_part(client.get(URL + f"?period=custom&to={today - timedelta(days=5)}").get_data(as_text=True))
    assert "info.txt" in log and "depurar" not in log
    csv = client.get(f"/admin/settings/audit/export?format=csv&ip=203.0.113.0/24&period=custom&to={today - timedelta(days=5)}").get_data(as_text=True)
    assert "info.txt" in csv and "depurar" not in csv
    # Desde la tabla: enlaces que filtran (la fila abre el modal con el resto)
    html = audit_log_part(client.get(URL).get_data(as_text=True))
    assert 'class="audit-filter-link" href="/admin/settings/audit?ip=198.51.100.9"' in html
    assert 'href="/admin/settings/audit?action=login_failed"' in html
    assert 'href="/admin/settings/audit?min_level=warning"' in html


def test_who_finds_people(admin, app):
    """«Quién»: un buscador de personas (el texto en el cuerpo, nunca en la dirección) y StorageWeb y la CLI."""
    client, token = admin
    add_user(app, "luis", display_name="Luis Martín")
    h = {"X-CSRF-Token": token, "Accept": "application/json"}
    got = client.post("/admin/settings/audit/people", json={"q": "martin"}, headers=h).get_json()
    assert [o["label"] for o in got["options"]] == ["Luis Martín"] and got["options"][0]["value"].startswith("u:")
    got = client.post("/admin/settings/audit/people", json={"q": "storage"}, headers=h).get_json()
    assert got["options"][0] == {"value": "n:system", "label": "StorageWeb", "detail": "system", "initials": "ST", "group": "system"}
    assert client.post("/admin/settings/audit/people", json={"q": "x"}).status_code in (400, 403)          # sin CSRF


def test_export_next_to_columns_and_new_entries_held(admin, app):
    """Exportar, en la barra de la tabla (a la derecha de Columnas); fuera de la primera página, lo nuevo avisa en vez
    de cambiar las filas (data-live-hold); sin botón «Filtrar» a la vista."""
    client, _token = admin
    for i in range(30):
        _log(app, "upload", f"home:/f{i}.txt")
    html = client.get(URL).get_data(as_text=True)
    pager = html[html.index('class="pager pager-top"'):html.index('<div class="table-scroll audit-scroll">')]
    assert 'id="audit-tools"' in pager and "export-menu" in pager
    assert pager.index('id="audit-tools"') < pager.index("export-menu")
    assert "data-live-hold" not in html
    assert 'data-live-hold="Hay entradas nuevas."' in client.get(URL + "?page=2").get_data(as_text=True)
    assert 'data-live-hold' in client.get(URL + "?sort=username&order=asc").get_data(as_text=True)
    assert '<button type="submit" class="sr-only">' in html


def test_who_also_offers_names_without_account(admin, app):
    """«Quién» también propone los nombres de la auditoría que no son una cuenta de ahora (un intento con un usuario que
    no existe, una cuenta borrada): «sin cuenta», al final, y filtran por ese nombre tal cual. Los de una cuenta no se
    repiten (ya salen con su nombre)."""
    client, token = admin
    add_user(app, "luis", display_name="Luis Martín")
    _log(app, "login_failed", None, username="luisito", level="warning")
    _log(app, "upload", "home:/a.txt", username="luis")
    h = {"X-CSRF-Token": token, "Accept": "application/json"}
    got = client.post("/admin/settings/audit/people", json={"q": "luis"}, headers=h).get_json()["options"]
    assert [(o["label"], o["group"]) for o in got] == [("Luis Martín", "accounts"), ("luisito", "loose")]
    assert got[0]["value"].startswith("u:") and got[1]["detail"] == "sin cuenta"
    log = audit_log_part(client.get(URL + "?username=luisito").get_data(as_text=True))
    assert "como luisito" in log or "luisito" in log
    assert "a.txt" not in log



def test_zone_menu_folds_and_is_remembered(admin):
    """El menú de la zona se pliega (icono y nombre corto): se guarda en la cuenta y la página siguiente ya llega así."""
    client, token = admin
    html = client.get(URL).get_data(as_text=True)
    assert 'class="zone-layout"' in html and 'data-zone-fold="/admin/zone-nav"' in html
    assert '<use href="#i-audit"></use></svg>' in html and 'class="zone-short" aria-hidden="true">Estado</span>' in html
    h = {"X-CSRF-Token": token, "Accept": "application/json"}
    assert client.post("/admin/zone-nav", json={"folded": True}, headers=h).get_json() == {"ok": True, "folded": True}
    html = client.get("/admin/users/list").get_data(as_text=True)
    assert 'class="zone-layout is-folded"' in html and 'aria-expanded="false"' in html
    client.post("/admin/zone-nav", json={"folded": False}, headers=h)
    assert 'class="zone-layout"' in client.get(URL).get_data(as_text=True)


# --------------------------------------------------------------------------- el registro: filtros, páginas y nombres

def test_audit_page_filters(app, admin):
    client, _ = admin
    login(app.test_client(), "nadie", "x")
    html = client.get("/admin/settings/audit?action=login_failed").get_data(as_text=True)
    assert "nadie" in html
    html = audit_log_part(client.get("/admin/settings/audit?username=root").get_data(as_text=True))
    assert "nadie" not in visible(html)            # (el catálogo de textos de JavaScript dice «Nadie coincide…»)


def test_audit_page_updates_itself(app, admin):
    """La auditoría abierta se pone al día sola (static/js/live.js): vigila «audit», cuya versión cambia al guardarse
    una entrada nueva (y no al mirarla)."""
    import json
    import re

    from storageweb import changes
    client, _ = admin
    html = client.get("/admin/settings/audit").get_data(as_text=True)
    cfg = json.loads(re.search(r'<script type="application/json" id="live-config">(.*?)</script>', html).group(1))
    assert cfg["ids"] == [changes.watch_id(changes.AUDIT)]
    ask = lambda: client.get(cfg["url"], query_string={"id": cfg["ids"]}).get_json()["version"]   # noqa: E731
    # Qué partes cambian (sin volver a montar la página) y con qué se piden las filas nuevas y el resumen
    assert cfg["parts"].startswith("#audit-band, #audit-summary,") and re.search(r'<tr class="audit-row[^>]* data-key="\d+"', html)
    assert 'data-live-query="summary=1"' in client.get("/admin/settings/audit?summary=1").get_data(as_text=True)
    before = ask()
    client.get("/admin/settings/audit")                                   # mirarla no la cambia
    assert ask() == before
    login(app.test_client(), "nadie", "x")                       # un intento fallido: una entrada nueva
    assert ask() != before


def test_audit_pagination(app, admin):
    from storageweb.db.repositories import audit as audit_repo
    client, _ = admin
    update_settings(app, tables={"per_page": 100})          # «Por página» de serie (tables.per_page)
    with app.app_context():
        conn = get_db()
        for i in range(250):
            audit_repo.log(conn, "upload", f"home:/archivo-{i:03d}.txt", username="ana", ip="127.0.0.1")
    html = client.get("/admin/settings/audit?username=ana").get_data(as_text=True)
    assert "archivo-249" in html and "archivo-150" in html and "archivo-149" not in html  # 100 por página
    assert "de 250" in html and "Página 1 de 3" in html
    html = client.get("/admin/settings/audit?username=ana&page=3").get_data(as_text=True)
    assert "archivo-049" in html and "archivo-000" in html and "archivo-050" not in html
    assert "201–250 de 250" in html
    assert re.search(r'href="[^"]*username=ana[^"]*page=2', html)        # los enlaces conservan el filtro
    assert "archivo-000" in client.get("/admin/settings/audit?username=ana&page=99").get_data(as_text=True)  # la última
    assert html.count('aria-label="Páginas"') == 2, "encima y debajo de la tabla"

    # Registros por página: los elegidos, y se mantienen al pasar de página
    html = client.get("/admin/settings/audit?username=ana&per_page=25").get_data(as_text=True)
    assert "Página 1 de 10" in html and "archivo-225" in html and "archivo-224" not in html
    assert 'value="25" selected' in html and "per_page=25" in html and "page=2" in html
    # Uno que no está en la lista: el último elegido (se recuerda en la sesión), aquí 25
    assert "Página 1 de 10" in client.get("/admin/settings/audit?username=ana&per_page=7").get_data(as_text=True)
    assert "Página 1 de 10" in client.get("/admin/settings/audit?username=ana").get_data(as_text=True)
    assert "Página 1 de 1" not in client.get("/admin/settings/audit?username=ana&per_page=500").get_data(as_text=True)


def test_audit_shows_people_by_their_name_now(app, admin):
    """Quién hizo cada cosa sale con su nombre visible de ahora (core/people), la cuenta al pasar el ratón; filtrar por
    una persona va por su cuenta (?user_uid=), también lo de antes de renombrarla; el CSV lleva lo guardado y los uids."""
    import csv
    import io

    from storageweb.db.repositories import audit as audit_repo
    client, _ = admin
    add_user(app, "ana@old.example", display_name="Ana García")
    with app.app_context():
        conn = get_db()
        audit_repo.log(conn, "upload", "home:/antes.txt", username="ana@old.example")
        ana = users.get_by_username(conn, "ana@old.example")
        users.rename(conn, ana["id"], "ana@new.example")           # el UPN cambió
        audit_repo.log(conn, "upload", "home:/despues.txt", username="ana@new.example")
    html = client.get("/admin/settings/audit?action=upload").get_data(as_text=True)
    assert '<span class="person-name" title="ana@new.example">Ana García</span>' in html
    assert "ana@old.example</td>" not in html
    by_account = client.get(f"/admin/settings/audit?user_uid={ana['uid']}").get_data(as_text=True)
    assert "antes.txt" in by_account and "despues.txt" in by_account and f"user_uid={ana['uid']}" in by_account
    by_name = client.get("/admin/settings/audit?username=ana@new.example").get_data(as_text=True)   # el nombre de ahora: su cuenta
    assert "antes.txt" in by_name and "despues.txt" in by_name
    rows = list(csv.DictReader(io.StringIO(client.get(f"/admin/settings/audit/export?user_uid={ana['uid']}").get_data(as_text=True)
                                           .lstrip("﻿"))))
    assert {r["username"] for r in rows} >= {"ana@old.example", "ana@new.example"}
    assert {r["user_uid"] for r in rows if r["action"] == "upload"} == {ana["uid"]} and "target_uid" in rows[0]


def test_the_page_counts_the_whole_log_once(admin, app, monkeypatch):
    """Sin filtros, contar todas las entradas (el «de N» del registro, la retención) es una sola consulta: con
    cientos de miles de entradas, cada COUNT(*) se nota."""
    from storageweb.core import audit as audit_core
    real, calls = audit_core.count, []
    monkeypatch.setattr(audit_core, "count", lambda conn, **kw: calls.append(kw) or real(conn, **kw))
    client, _token = admin
    assert client.get("/admin/settings/audit").status_code == 200
    assert sum(1 for kw in calls if not any(kw.values())) == 1
    calls.clear()
    assert client.get("/admin/settings/audit?action=login").status_code == 200          # con filtro: esa y la total
    assert sum(1 for kw in calls if not any(kw.values())) == 1 and any(kw.get("action") == "login" for kw in calls)
