"""/metrics: acceso (token, redes, solo el servidor), formato de Prometheus y contenido."""
import io
import re

import pytest

from storageweb import metrics
from storageweb.core import monitoring, quota
from storageweb.web.context import get_db, settings
from tests.helpers import S, get_csrf, login, update_settings, signed_in

TOKEN = "prometheus-token-1234567890"
OTHER = {"REMOTE_ADDR": "203.0.113.9"}
LINE = re.compile(r'^[a-zA-Z_:][a-zA-Z0-9_:]*(\{([a-zA-Z_][a-zA-Z0-9_]*="([^"\\]|\\.)*",?)*\})? '
                  r'(-?[0-9.e+-]+|NaN|[+-]Inf)$')


@pytest.fixture
def app(make_app, tmp_path):
    metrics.clear_cache()
    monitoring.clear_cache()
    quota.clear_cache()
    shared = tmp_path / "equipo"
    shared.mkdir()
    (shared / "a.bin").write_bytes(b"x" * 1000)
    yield make_app({"metrics": {"enabled": True},
                    "storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"],
                                            "quota_mb": 5}]}})
    metrics.clear_cache()
    monitoring.clear_cache()


def _set_metrics(app, **values):
    update_settings(app, metrics=values)


def test_disabled_metrics_do_not_exist(make_app):
    assert make_app().test_client().get("/metrics").status_code == 404


def test_access_by_server_networks_and_token(app):
    client = app.test_client()
    assert client.get("/metrics").status_code == 200                                 # desde el propio servidor
    assert client.get("/metrics", environ_base=OTHER).status_code == 403             # desde fuera, no
    _set_metrics(app, allowed_networks=["203.0.113.0/24"])
    assert client.get("/metrics", environ_base=OTHER).status_code == 200
    assert client.get("/metrics", environ_base={"REMOTE_ADDR": "198.51.100.1"}).status_code == 403
    _set_metrics(app, allowed_networks=[], token=TOKEN)
    assert client.get("/metrics").status_code == 403                                 # con token, también el servidor
    ok = client.get("/metrics", environ_base=OTHER, headers={"Authorization": f"Bearer {TOKEN}"})
    assert ok.status_code == 200 and ok.headers["Content-Type"].startswith("text/plain; version=0.0.4")
    bad = client.get("/metrics", environ_base=OTHER, headers={"Authorization": "Bearer otro-token-que-no-vale"})
    assert bad.status_code == 403                                                    # ni un 401 de token de API
    with app.app_context():
        offenses = get_db().execute("SELECT COUNT(*) FROM ip_offenses WHERE ip = ?", ("203.0.113.9",)).fetchone()[0]
    assert offenses == 1


def test_content_and_format(app, tmp_path):
    client, _ = signed_in(app, "ana", csrf_url=None)
    login(app.test_client(), "ana", password="mala")
    token = get_csrf(client, "/f/home/")
    client.post("/upload/home/", data={"files": [(io.BytesIO(b"y" * 2048), "a.txt")]},
                headers={"X-CSRF-Token": token, "Accept": "application/json"}, content_type="multipart/form-data")
    assert client.get("/download/home/a.txt").status_code == 200
    with app.app_context():
        monitoring.refresh(settings())                                             # lo que hace la tarea periódica
    body = client.get("/metrics").get_data(as_text=True)
    for line in body.splitlines():
        assert line.startswith("# ") or LINE.match(line), line                     # formato de Prometheus
    assert re.search(r'^storageweb_info\{version="[^"]+"\} 1$', body, re.M)
    assert 'storageweb_users{source="local",state="enabled"} 1' in body
    assert 'storageweb_events_total{action="login"} 1' in body
    assert 'storageweb_events_total{action="login_failed"} 1' in body
    assert 'storageweb_upload_bytes_total{via="web"} 2048' in body
    assert 'storageweb_download_bytes_total{via="web"} 2048' in body
    assert 'storageweb_share_used_bytes{address="equipo"} 1000' in body
    assert f'storageweb_share_quota_bytes{{address="equipo"}} {5 * 1024 * 1024}' in body
    assert re.search(r'^storageweb_http_requests_total\{code="200",endpoint="files.browse",method="GET"\} \d+$',
                     body, re.M)
    assert "# TYPE storageweb_http_request_duration_seconds summary" in body
    assert 'storageweb_alerts{tone="bad"}' in body and "storageweb_database_size_bytes" in body


def test_settings_in_the_monitoring_page(app):
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    page = admin.get("/admin/settings/monitoring").get_data(as_text=True)
    assert 'name="metrics_enabled"' in page and "/metrics" in page
    form = {"_csrf": get_csrf(admin, "/admin/settings/monitoring"), "maintenance_audit_keep_days": "0",
            "backup_interval_hours": "0", "maintenance_backup_keep_count": "7", "maintenance_offsite_keep_count": "14", "metrics_enabled": "on", "metrics_token": TOKEN,
            "metrics_allowed_networks": "10.0.0.5, 192.168.10.0/24"}
    admin.post("/admin/settings/monitoring", data=form)
    with app.app_context():
        cfg = settings()["metrics"]
    assert cfg == {"enabled": True, "token": TOKEN, "allowed_networks": ["10.0.0.5/32", "192.168.10.0/24"],
                   "reads_keep_days": 30}
    admin.post("/admin/settings/monitoring", data={**form, "metrics_token": ""})    # vacío = se conserva
    with app.app_context():
        assert settings()["metrics"]["token"] == TOKEN
    html = admin.post("/admin/settings/monitoring", data={**form, "metrics_allowed_networks": "no-es-una-red"})
    assert "no es una dirección IP ni una red" in html.get_data(as_text=True)


def test_metrics_with_task_results_stored(app):
    """El estado del mantenimiento guarda más que fechas (los resultados de cada tarea, las vulnerabilidades…):
    /metrics daba 500 en cuanto una tarea guardaba su resultado."""
    from storageweb.core import maintenance
    with app.app_context():
        maintenance._put_state(get_db(), "task_results", {"trash_check": {"figures": []}})
        maintenance._put_state(get_db(), "advisories_result", {"at": "x"})
        maintenance._put_state(get_db(), "trash_check", "2026-11-30T10:00:00Z")
    body = app.test_client().get("/metrics").get_data(as_text=True)
    assert 'storageweb_maintenance_task_last_run_timestamp_seconds{task="trash_check"}' in body
    assert "task_results" not in body and 'task="advisories_result"' not in body
    assert 'storageweb_maintenance_task_status{task="trash_check"} 0' in body       # fue bien…
    assert 'storageweb_maintenance_task_failed{task="trash_check"} 0' in body


def test_how_each_task_went_and_the_rest(app):
    """Si cada tarea fue bien, la última comprobación de vulnerabilidades, la papelera, la cola de notificaciones e
    Integridad, y el propio proceso."""
    from storageweb.core import maintenance
    with app.app_context():
        conn = get_db()
        maintenance._put_state(conn, "task_results", {
            "trash_check": {"figures": [{"key": "x", "value": 2, "label": "", "kind": "bad"}]},
            "recent_cleanup": {"figures": [], "error": "boom"}})
        maintenance._put_state(conn, "advisories_result", {
            "at": "2026-12-19T10:00:00+00:00", "vulns_ok": True, "behind": 3, "rows": [
            {"name": "a", "vulns": [{"id": "GHSA-1", "severity": "high"}, {"id": "GHSA-2", "severity": "low"}]},
            {"name": "b", "vulns": [{"id": "GHSA-1", "severity": "high"}]}]})
    body = app.test_client().get("/metrics").get_data(as_text=True)
    for line in body.splitlines():
        assert line.startswith("# ") or LINE.match(line), line
    assert 'storageweb_maintenance_task_status{task="trash_check"} 2' in body       # con problemas
    assert 'storageweb_maintenance_task_failed{task="recent_cleanup"} 1' in body    # falló
    assert 'storageweb_vulnerabilities{severity="high"} 1' in body                  # la misma, una vez
    assert 'storageweb_vulnerabilities{severity="low"} 1' in body
    assert "storageweb_dependencies_behind 3" in body
    assert "storageweb_vulnerabilities_last_check_timestamp_seconds" in body
    for name in ("storageweb_trash_bytes", "storageweb_notifications", "storageweb_integrity_open_cases"):
        assert f"# TYPE {name} gauge" in body
    assert re.search(r"^process_cpu_seconds_total [0-9.]+$", body, re.M)
    assert re.search(r"^storageweb_threads \d+$", body, re.M)
    assert re.search(r"^process_resident_memory_bytes \d+$", body, re.M)


# --------------------------------------------------------------------------- Sistema → Monitorización

def _admin(app):
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    return admin, get_csrf(admin, "/admin/settings/monitoring")


def _quiet(admin, csrf, url, **data):
    """Una acción de la página como la envía admin/forms.js (data-quiet): JSON, sin recargar."""
    return admin.post(url, data={"_csrf": csrf, **data}, headers={"Accept": "application/json"}).get_json()


def test_every_read_is_noted_without_the_token(app):
    """Cada lectura de /metrics, también las rechazadas, queda en Ahora: desde dónde, cómo entró y cuándo."""
    client = app.test_client()
    assert client.get("/metrics", headers={"User-Agent": "Prometheus/2.53"}).status_code == 200
    assert client.get("/metrics").status_code == 200
    _set_metrics(app, token=TOKEN)
    assert client.get("/metrics", environ_base=OTHER, headers={"Authorization": "Bearer otro-token-que-no-vale"}).status_code == 403
    assert client.get("/metrics", environ_base=OTHER, headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    with app.app_context():
        rows = get_db().execute("SELECT ip, access_method, reason, reads, user_agent, bytes FROM metrics_reads ORDER BY ip, access_method").fetchall()
    got = {(r["ip"], r["access_method"], r["reason"]): r["reads"] for r in rows}
    assert got == {("127.0.0.1", "local", ""): 2, ("203.0.113.9", "refused", "token_invalid"): 1,
                   ("203.0.113.9", "token", ""): 1}
    assert all(TOKEN not in (r["user_agent"] or "") for r in rows) and any(r["bytes"] > 0 for r in rows)
    admin, _csrf = _admin(app)
    page = admin.get("/admin/settings/monitoring?period=24h").get_data(as_text=True)
    assert "203.0.113.9" in page and "127.0.0.1" in page and "token equivocado" in page
    assert "Quién las lee" in page and "Lo que verá Prometheus ahora" in page


def test_not_published_now_shows_how_to_start(make_app):
    """Sin publicar, Ahora no enseña cifras a cero: qué dan, los tres pasos y el interruptor (el mismo ajuste que el de
    Acceso: admin/monitoring.js lo cambia allí y se guarda con el panel; sin JavaScript, un enlace a ese campo)."""
    app = make_app()
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    page = admin.get("/admin/settings/monitoring").get_data(as_text=True)
    assert "Sin publicar" in page and "responde 404" in page
    assert "Que Prometheus vigile este servidor" in page and "Lo que tendrás, en tres pasos" in page
    assert "Quién las lee" not in page
    assert 'data-mon-publish' in page and 'href="#f-metrics-enabled"' in page
    admin.post("/admin/settings/monitoring", data={"_csrf": get_csrf(admin, "/admin/settings/monitoring"),
                                                   "metrics_enabled": "on", "metrics_allowed_networks": ""})
    with app.app_context():
        assert settings()["metrics"]["enabled"] is True
    assert app.test_client().get("/metrics").status_code == 200                       # de momento, solo el servidor
    page = admin.get("/admin/settings/monitoring").get_data(as_text=True)
    assert "Quién las lee" in page and "Que Prometheus vigile este servidor" not in page


def test_a_new_token_is_shown_once_and_works(app):
    admin, csrf = _admin(app)
    done = _quiet(admin, csrf, "/admin/settings/monitoring/token")
    assert done["ok"] and "no se volverá a mostrar" in done["message"]
    with app.app_context():
        token = settings()["metrics"]["token"]
    assert token.startswith("swm_") and len(token) > 40
    first = admin.get("/admin/settings/monitoring").get_data(as_text=True)
    assert token in first                                                          # una vez…
    again = admin.get("/admin/settings/monitoring").get_data(as_text=True)
    assert token not in again and token[-4:] in again and "guardado hace" in again   # …y luego, solo su final
    # Lo que depende del token, al día (la página lo renueva sin recargar: #mon-ways, #mon-try, #mon-connect)
    ways = again[again.index('id="mon-ways"'):again.index('id="mon-token"')]
    assert ways.count('aria-current="true"') == 1 and ways.index("Con un token") > ways.index('aria-current="true"')
    assert "credentials_file" in again[again.index('id="mon-connect"'):]
    client = app.test_client()
    assert client.get("/metrics", environ_base=OTHER, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.get("/metrics").status_code == 403                                 # con token, también el servidor
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM audit_log WHERE action = 'metrics_token_created'").fetchone()[0] == 1
    done = _quiet(admin, csrf, "/admin/settings/monitoring/token/revoke")
    assert done["ok"]
    with app.app_context():
        assert settings()["metrics"]["token"] == ""
        assert get_db().execute("SELECT COUNT(*) FROM audit_log WHERE action = 'metrics_token_revoked'").fetchone()[0] == 1
    assert client.get("/metrics").status_code == 200


def test_try_from_an_address(app):
    admin, csrf = _admin(app)
    _set_metrics(app, allowed_networks=["10.0.0.0/24"], token=TOKEN)
    assert _quiet(admin, csrf, "/admin/settings/monitoring/test", ip="10.0.0.7")["ok"]
    no = _quiet(admin, csrf, "/admin/settings/monitoring/test", ip="192.168.1.77")
    assert not no["ok"] and "403" in no["result"] and not no["message"]            # debajo del botón, sin aviso
    page = admin.get("/admin/settings/monitoring").get_data(as_text=True)
    assert "No entraría" in page and "192.168.1.77" in page                          # una vez…
    assert "No entraría" not in admin.get("/admin/settings/monitoring").get_data(as_text=True)   # …y no más
    assert _quiet(admin, csrf, "/admin/settings/monitoring/test", ip="192.168.1.77", with_token="on")["ok"]
    assert not _quiet(admin, csrf, "/admin/settings/monitoring/test", ip="no-es-una-ip")["ok"]
    with app.app_context():                                                          # probar no lee nada
        assert get_db().execute("SELECT COUNT(*) FROM metrics_reads").fetchone()[0] == 0


def test_preview_and_files_for_prometheus(app):
    admin, _csrf = _admin(app)
    body = admin.get("/admin/settings/monitoring/preview")
    assert body.status_code == 200 and "storageweb_info" in body.get_data(as_text=True)
    rules = admin.get("/admin/settings/monitoring/file/rules")
    assert "attachment" in rules.headers["Content-Disposition"] and "StorageWebLocationDown" in rules.get_data(as_text=True)
    remote = admin.get("/admin/settings/monitoring/file/remote").get_data(as_text=True)
    assert "job_name: storageweb" in remote and "credentials_file" not in remote      # sin token, no lo envía
    _set_metrics(app, token=TOKEN)
    assert "credentials_file" in admin.get("/admin/settings/monitoring/file/local").get_data(as_text=True)
    assert TOKEN not in admin.get("/admin/settings/monitoring/file/alloy").get_data(as_text=True)
    assert admin.get("/admin/settings/monitoring/file/otro").status_code == 404
    user, _ = signed_in(app, "ana", csrf_url=None)
    assert user.get("/admin/settings/monitoring/preview").status_code in (302, 403)


def test_old_reads_go_away(app):
    from storageweb.core.monitoring import reads
    from storageweb.db.repositories import metrics_reads
    with app.app_context():
        metrics_reads.add(get_db(), "2020-01-01T00:00:00+00:00", "10.0.0.1", "token", "", 0.01, 10, "", "2020-01-01T00:10:00+00:00")
    reads.clear_cache()
    assert app.test_client().get("/metrics").status_code == 200
    with app.app_context():
        hours = [r[0] for r in get_db().execute("SELECT hour FROM metrics_reads")]
    assert hours and "2020-01-01T00:00:00+00:00" not in hours


def test_every_published_metric_is_described(app):
    """Cada métrica que se publica tiene su grupo y lo que es en la página (core/monitoring/catalog.METRICS)."""
    from storageweb import metrics as counters
    from storageweb.core.monitoring import catalog
    from storageweb.web.context import boot_config
    app.test_client().get("/metrics")
    with app.app_context():
        eff = settings()
        found = monitoring.families(get_db(), eff, {**boot_config(), "maintenance": eff["maintenance"]})
    names = {fam.name for fam in catalog._merged(found)}
    assert names - set(catalog.METRICS) == set()
    assert set(counters.COUNTERS) - {catalog.DURATION + "_sum", catalog.DURATION + "_count"} <= set(catalog.METRICS)


def test_the_same_in_json_and_xml(app):
    """?format=json|xml: lo mismo que el texto de Prometheus, para otras herramientas; el de serie no cambia."""
    import json
    from storageweb import xmlsafe
    client = app.test_client()
    text = client.get("/metrics")
    assert text.headers["Content-Type"].startswith("text/plain; version=0.0.4")
    assert client.get("/metrics?format=prometheus").headers["Content-Type"] == text.headers["Content-Type"]
    got = client.get("/metrics?format=json")
    assert got.status_code == 200 and got.headers["Content-Type"].startswith("application/json")
    families = {f["name"]: f for f in json.loads(got.get_data(as_text=True))["families"]}
    assert families["storageweb_info"]["samples"][0]["value"] == 1
    assert families["storageweb_http_request_duration_seconds"]["type"] == "summary"   # sus dos mitades, una
    assert {s["name"] for s in families["storageweb_http_request_duration_seconds"]["samples"]} == {
        "storageweb_http_request_duration_seconds_sum", "storageweb_http_request_duration_seconds_count"}
    assert families["storageweb_share_quota_bytes"]["samples"][0]["labels"] == {"address": "equipo"}
    xml = client.get("/metrics?format=XML")
    assert xml.status_code == 200 and xml.headers["Content-Type"].startswith("application/xml")
    root = xmlsafe.parse(xml.get_data())
    info = root.find("metric[@name='storageweb_info']/sample")
    assert info.get("value") == "1" and info.find("label").get("name") == "version"
    bad = client.get("/metrics?format=toml")
    assert bad.status_code == 400 and "json" in bad.get_data(as_text=True)
    with app.app_context():                                       # cada formato es una lectura más
        assert get_db().execute("SELECT SUM(reads) FROM metrics_reads WHERE access_method = 'local'").fetchone()[0] == 4
    admin, _csrf = _admin(app)
    preview = admin.get("/admin/settings/monitoring/preview?format=json")
    assert preview.headers["Content-Type"].startswith("application/json") and "storageweb_info" in preview.get_data(as_text=True)
    assert admin.get("/admin/settings/monitoring/preview?format=nada").status_code == 400


def test_rows_for_grafana_and_only_some_metrics(app):
    """?format=rows: una fila por muestra (el plugin Infinity de Grafana); ?metric=: solo esas (un resumen, entero;
    nombre* = las que empiezan así)."""
    import json
    client = app.test_client()
    rows = json.loads(client.get("/metrics?format=rows&metric=storageweb_share_*").get_data(as_text=True))
    assert {r["metric"] for r in rows} <= {"storageweb_share_used_bytes", "storageweb_share_quota_bytes",
                                            "storageweb_share_free_bytes"}
    assert {"metric": "storageweb_share_quota_bytes", "value": 5 * 1024 * 1024, "address": "equipo"} in rows
    both = json.loads(client.get("/metrics?format=rows&metric=storageweb_sessions,storageweb_http_request_duration_seconds"
                                 ).get_data(as_text=True))
    names = {r["metric"] for r in both}
    assert "storageweb_sessions" in names and "storageweb_http_request_duration_seconds_count" in names
    text = client.get("/metrics?metric=storageweb_info").get_data(as_text=True)          # también en el de serie
    assert "storageweb_info{" in text and "storageweb_sessions" not in text
    admin, _csrf = _admin(app)
    _set_metrics(app, token=TOKEN)
    grafana = admin.get("/admin/settings/monitoring/file/grafana").get_data(as_text=True)
    assert "yesoreyeram-infinity-datasource" in grafana and "httpHeaderName1: Authorization" in grafana
    assert TOKEN not in grafana and "${STORAGEWEB_METRICS_TOKEN}" in grafana
    page = admin.get("/admin/settings/monitoring").get_data(as_text=True)
    assert "Grafana, sin Prometheus" in page and "format=rows&amp;metric=storageweb_sessions" in page
    endpoints = page[page.index('id="mon-endpoints"'):page.index('id="mon-connect"')]   # la pestaña Direcciones
    for group in ("Prometheus y compatibles", "Grafana, sin Prometheus", "Programas y scripts", "Hojas de cálculo"):
        assert group in endpoints
    for fmt in ("openmetrics", "json", "xml", "yaml", "rows", "csv", "influx"):
        assert f"/metrics?format={fmt}" in endpoints
    assert "application/xml" in endpoints and "?metric=" in endpoints and "curl -H" in endpoints


def test_the_same_in_yaml_and_csv(app):
    """?format=yaml: lo mismo que JSON (PyYAML lo lee igual); ?format=csv: las filas de rows en una tabla."""
    import csv
    import io
    import json
    import yaml
    client = app.test_client()
    # (lo que no cambia entre las dos lecturas: lo usado de cada carpeta se puede medir en segundo plano entre una y otra)
    wanted = "storageweb_share_quota_bytes,storageweb_info"
    as_json = json.loads(client.get(f"/metrics?format=json&metric={wanted}").get_data(as_text=True))
    got = client.get(f"/metrics?format=yaml&metric={wanted}")
    assert got.headers["Content-Type"].startswith("application/yaml")
    assert yaml.safe_load(got.get_data(as_text=True)) == as_json
    table = client.get("/metrics?format=csv&metric=storageweb_share_quota_bytes,storageweb_info")
    assert table.headers["Content-Type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(table.get_data(as_text=True).lstrip("\ufeff"))))
    assert {"metric": "storageweb_share_quota_bytes", "value": str(5 * 1024 * 1024), "address": "equipo",
            "version": ""} in rows
    admin, _csrf = _admin(app)
    assert admin.get("/admin/settings/monitoring/preview?format=yaml").headers["Content-Type"].startswith("text/plain")


def test_openmetrics_and_influx(app):
    """?format=openmetrics: el texto estándar (contadores sin _total en su TYPE, # EOF al final); ?format=influx: el
    line protocol de InfluxDB, una línea por muestra con la misma marca de tiempo."""
    client = app.test_client()
    client.get("/metrics")                                        # para que haya peticiones contadas
    om = client.get("/metrics?format=openmetrics")
    assert om.headers["Content-Type"].startswith("application/openmetrics-text; version=1.0.0")
    body = om.get_data(as_text=True)
    assert body.endswith("# EOF\n") and body.count("# EOF") == 1
    assert "# TYPE storageweb_http_requests counter" in body and "# TYPE storageweb_http_requests_total" not in body
    assert re.search(r'^storageweb_http_requests_total\{', body, re.M)
    assert "# TYPE storageweb_http_request_duration_seconds summary" in body
    for line in body.splitlines():
        assert line.startswith("# ") or LINE.match(line), line
    influx = client.get("/metrics?format=influx").get_data(as_text=True)
    line_re = re.compile(r"^[a-z_:][a-z0-9_:]*(,[^ =,]+=(\\.|[^ ,\\])+)* value=-?[0-9.e+-]+ \d{19}$")
    lines = influx.splitlines()
    assert lines and all(line_re.match(line) for line in lines), [x for x in lines if not line_re.match(x)][:3]
    assert len({line.rsplit(" ", 1)[1] for line in lines}) == 1                     # la misma marca para todas
    assert any(line.startswith("storageweb_share_quota_bytes,address=equipo value=5242880.0 ") for line in lines)



def test_the_figures_of_now_count_the_alerts_by_tone():
    """*Ahora* → lo que verá Prometheus: los avisos del Resumen, por tono (los de ``storageweb_alerts{tone}``)."""
    from storageweb.core.monitoring import catalog
    fam = metrics.Family("storageweb_alerts", "gauge", "x", [({"tone": "bad"}, 2), ({"tone": "warn"}, 1), ({"tone": "info"}, 4)])
    [alerts] = [g for g in catalog.glance([fam]) if g["key"] == "alerts"]
    assert (alerts["bad_count"], alerts["warn_count"], alerts["tone"]) == (2, 1, "bad")
