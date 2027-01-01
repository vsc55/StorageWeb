"""Seguridad → Estado de la seguridad: el tablero, la lista de comprobación (core/posture.py), las vulnerabilidades de
las bibliotecas con su comprobación automática (la tarea vulnerability_check, en Mantenimiento) y que nada de eso sale a internet
sin pedirlo."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from storageweb import clock
from storageweb.core import advisories, maintenance, posture
from storageweb.core.monitoring import exposition
from storageweb.db.repositories import ip_rules
from storageweb.web.context import get_db
from tests.helpers import add_user, stored_settings, signed_in, last_audit, update_settings, visible


def _result(total=0, worst=""):
    return {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "checked_count": 1, "behind": 0,
            "vulns_ok": True, "vulns_error": "", "vuln_total": total, "vulnerable_count": int(bool(total)),
            "worst": worst, "rows": []}


def test_the_dashboard_and_the_checklist(app, admin):
    client, _token = admin
    with app.app_context():
        ip_rules.add(get_db(), "ban", "203.0.113.7", note="pruebas", automatic=True)
        from storageweb.db.repositories import audit
        audit.log(get_db(), "login_failed", username="nadie", ip="203.0.113.7")
        audit.log(get_db(), "login_blocked", username="nadie", ip="203.0.113.7")
    page = client.get("/admin/settings/security_status").get_data(as_text=True)
    for text in ("Vulnerabilidades conocidas", "IPs bloqueadas", "Intentos fallidos (24 h)", "Sesiones abiertas",
                 "Tokens de API vigentes", "Copia de seguridad", "Lista de comprobación", "Últimos sucesos de seguridad",
                 "nadie", "203.0.113.7", "/static/js/tables.js", "/admin/settings/vulnerabilities"):
        assert text in page, text
    # Arriba, la barra con el estado de todo; la lista, por grupos (a corregir y a revisar abiertos; lo que está bien, plegado)
    assert 'class="status-bar sec-band is-' in page and 'class="sec-share"' in page
    assert '<details class="sec-group is-ok">' in page and re.search(r'<details class="sec-group is-(bad|warn)" open>', page)
    assert 'class="settings-form"' not in page                            # el tablero es solo de lectura
    vuln = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    for text in ("Cambiar la programación…", "#f-schedule-vulnerability_check", 'id="advisories"',
                 "/static/js/admin/advisories.js", "/static/js/tables.js"):
        assert text in vuln, text
    # En pestañas (Estado, Bibliotecas de serie, Ajustes) y solo sus ajustes: el plazo y el historial
    assert 'class="js-tabs adv-tabs"' in vuln and 'data-tabs-row' not in vuln and vuln.count('class="settings-form"') == 1
    assert "<legend>Ahora</legend>" in vuln and "<legend>Bibliotecas</legend>" in vuln and "data-tab-default" in vuln
    assert set(re.findall(r'data-field="([^"]+)"', vuln)) == {"vulnerabilities.min_days"}
    assert "#f-vulnerabilities-history_keep_days" in vuln                 # el historial, en Mantenimiento → Cuánto se guarda
    # root es administrador con contraseña y sin verificación en dos pasos, y la política no la exige: a corregir
    to_fix = re.search(r'<details class="sec-group is-bad" open>.*?</details>', page, re.S)
    assert to_fix and "Verificación en dos pasos de los administradores" in to_fix[0] and "root" in to_fix[0]
    # La comprobación vive aquí: Información ya no la tiene (ni una pestaña que solo enlazaba)
    info = client.get("/admin/settings/about").get_data(as_text=True)
    assert 'id="advisories-form"' not in info and "<legend>Vulnerabilidades</legend>" not in info


def test_valid_tokens_count_the_longest_a_token_may_last(app, admin):
    """Los tokens vigentes, como en *Sesiones y tokens*: también dejan de valer por ``security.api_token_max_days``."""
    from storageweb.core import apps, tokens
    from storageweb.db.repositories import users
    from storageweb.web.context import settings
    client, _token = admin
    update_settings(app, security={"api_token_max_days": 30})
    with app.app_context():
        conn = get_db()
        ana = users.get_by_id(conn, add_user(app, "ana"))
        tokens.create(conn, ana, label="nuevo", scope="read", days=30)
        _plain, old = tokens.create(conn, ana, label="viejo", scope="read", days=0)
        conn.execute("UPDATE api_tokens SET created_at = ? WHERE id = ?", (clock.iso_ago(days=31), old))
        conn.commit()
        assert apps.token_figures(apps.token_rows(conn, settings()), settings())["valid"] == 1
    page = client.get("/admin/settings/security_status").get_data(as_text=True)
    assert re.search(r'Tokens de API vigentes</span>.*?class="stat-value">(\d+)<', page, re.S)[1] == "1"


def test_posture_checks(app, make_app):
    app = make_app({"security": {"mfa_required": "admins", "ip_ban_enabled": False, "password_reject_common": False,
                                 "webdav_passwords_enabled": True}})
    add_user(app, "root", role="admin")
    with app.app_context():
        conn = get_db()
        from storageweb.web.context import settings
        cfg = settings()
        ctx = posture.Context(conn, cfg, app.config["SW"], {}, {"notices": []}, encryption_key=False)
        rows = {r["key"]: r for r in posture.collect(ctx)}
    assert rows["admins_mfa"]["state"] == "warn"          # la política se la pedirá: a revisar, no a corregir
    assert rows["guessing"]["state"] == "warn" and rows["passwords"]["state"] == "warn"
    assert rows["webdav"]["state"] == "warn" and rows["secrets"]["state"] == "bad"
    assert rows["backups"]["state"] == "warn"             # sin copias automáticas
    assert rows["libraries"]["state"] == "warn" and "Nunca se ha comprobado" in rows["libraries"]["detail"]
    ordered = [r["state"] for r in posture.collect(ctx)]
    assert ordered == sorted(ordered, key=posture.STATES.index)          # lo grave, arriba
    # Con las comunes, las filtraciones apagadas (de serie: van a internet) son para saber, no a revisar; encendidas, bien
    for breach, state in ((False, "info"), (True, "ok")):
        with app.app_context():
            cfg = {**settings(), "security": {**settings()["security"], "password_reject_common": True,
                                               "password_reject_breached": breach}}
            ctx = posture.Context(get_db(), cfg, app.config["SW"], {}, {"notices": []}, encryption_key=False)
            rows = {r["key"]: r for r in posture.collect(ctx)}
        assert rows["passwords"]["state"] == state
        assert ("no se miran" in rows["passwords"]["detail"]) is not breach
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY, _result(3, "critical"))
        ctx = posture.Context(get_db(), settings(), app.config["SW"], maintenance.state(get_db()), {"notices": []}, True)
        libraries = {r["key"]: r for r in posture.collect(ctx)}["libraries"]
    assert libraries["state"] == "bad" and "3 vulnerabilidades" in libraries["detail"]
    # Sin ninguna conocida pero de hace más de 30 días: a revisar si no se comprueba sola, al día si sí
    old = {**_result(), "at": (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")}
    for minutes, state in ((0, "warn"), (1440, "ok")):
        update_settings(app, maintenance={"schedule": {"vulnerability_check": minutes}})
        with app.app_context():
            maintenance.put_state(get_db(), advisories.RESULT_KEY, old)
            ctx = posture.Context(get_db(), settings(), app.config["SW"], maintenance.state(get_db()), {"notices": []},
                                  True)
            assert {r["key"]: r for r in posture.collect(ctx)}["libraries"]["state"] == state


def test_the_automatic_check_setting_and_task(app, admin, monkeypatch):
    client, token = admin
    # Cada cuánto, en Mantenimiento → Programación (en minutos: 720 = cada 12 horas)
    resp = client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_vulnerability_check": "720"})
    assert resp.status_code in (200, 302)
    assert stored_settings(app)["maintenance"]["schedule"]["vulnerability_check"] == 720
    bad = client.post("/admin/settings/maintenance", data={"_csrf": token, "schedule_vulnerability_check": "3"},
                      follow_redirects=True)
    assert "minutos de 5 a 43200" in bad.get_data(as_text=True)
    calls = []

    def fake_check(rows, timeout=advisories.TIMEOUT, progress=None, min_days=0):
        calls.append(len(rows))
        return _result()

    monkeypatch.setattr(advisories.job, "check", fake_check)
    from storageweb.web.context import settings
    with app.app_context():
        cfg = settings()
        assert "vulnerability_check" in maintenance.run_due(get_db(), cfg)
        assert calls and maintenance.state(get_db())[advisories.RESULT_KEY]["vulns_ok"]
        assert last_audit(app, "vulnerabilities_checked")["username"] == "system"
        assert "vulnerability_check" not in maintenance.run_due(get_db(), cfg)       # hasta dentro de 12 horas, no
        # Si alguien la tiene en marcha, la automática no empieza otra
        state = maintenance.state(get_db())
        state.pop("vulnerability_check")
        from storageweb.db.repositories import state as state_repo
        state_repo.put(get_db(), maintenance.STATE_KEY, state, "system")
        assert advisories.try_start("root")
        try:
            maintenance.run_due(get_db(), cfg)
            assert len(calls) == 1
        finally:
            advisories.run_job([], cfg["database"], "root")          # la suelta


def test_a_failed_check_keeps_the_known_vulnerabilities(app, admin, monkeypatch):
    """Sin poder preguntar a OSV, lo que se sabía sigue en la página, en el Estado de la seguridad y en las métricas,
    con su fecha; la auditoría dice que falló, sin cifras de vulnerabilidades."""
    client, _token = admin
    row = {"name": "flask", "ecosystem": "PyPI", "kind": "Python", "group": "required", "installed": "3.1.0",
           "latest": "3.1.0", "state": "current", "url": "", "error": "", "risk": 4001}
    known = {**row, "vulns": [{"id": "GHSA-aaaa-1111", "url": "https://osv.dev/vulnerability/GHSA-aaaa-1111",
                               "aliases": [], "severity": "critical", "score": 9.8, "severity_published": True,
                               "summary": "Algo grave"}]}
    good = {**_result(1, "critical"), "at": "2026-12-01T10:00:00+00:00", "rows": [known]}
    failed = {**_result(), "at": "2026-12-05T10:00:00+00:00", "vulns_ok": False, "vulns_error": "unreachable",
              "rows": [{**row, "vulns": []}]}
    from storageweb.web.context import settings
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY, good)
        monkeypatch.setattr(advisories.job, "check", lambda *args, **kwargs: failed)
        assert advisories.try_start("root")
        cfg = settings()
        summary = advisories.run_job([], cfg["database"], "root")
        assert not summary["vulns_ok"] and summary["vuln_total"] == 1 and summary["vulnerable"] == ["flask"]
        state = maintenance.state(get_db())
        ctx = posture.Context(get_db(), cfg, app.config["SW"], state, {"notices": []}, True)
        libraries = {r["key"]: r for r in posture.collect(ctx)}["libraries"]
        published = {f.name: f.samples for f in exposition._advisories(state)}
    assert published["storageweb_vulnerabilities"] == [({"severity": "critical"}, 1)]
    when = clock.parse_iso(good["at"]).timestamp()
    assert published["storageweb_vulnerabilities_last_check_timestamp_seconds"] == [({}, when)]
    assert libraries["state"] == "bad" and "2026-12-01" in libraries["detail"] and "(2026-12-05)" in libraries["detail"]
    detail = last_audit(app, "vulnerabilities_checked")["detail"]
    assert 'error="unreachable"' in detail and "vulnerable_count" not in detail and "advisory_count" not in detail
    page = visible(client.get("/admin/settings/vulnerabilities").get_data(as_text=True))
    assert "La base de vulnerabilidades no respondió · 1 vulnerabilidad conocida en 1 biblioteca" in page
    assert "las conocidas son del 1/12/26" in page
    status = visible(client.get("/admin/settings/security_status").get_data(as_text=True))
    assert "La última comprobación no pudo preguntar" not in status and "1/12/26" in status


def test_once_a_day_by_default_and_off_in_the_tests(app):
    from storageweb.web.context import settings
    task = maintenance.find_task("vulnerability_check")
    assert task.minutes == 1440 and task.configurable                 # una vez al día, y se cambia en Programación
    with app.app_context():
        assert task.hours(settings()) == 0                             # conftest: los tests no salen
        assert "vulnerability_check" not in maintenance.run_due(get_db(), settings())


def test_only_administrators(app, make_app):
    client, _ = signed_in(app, "ana", csrf_url=None)
    assert client.get("/admin/settings/security_status").status_code == 403
    assert client.get("/admin/settings/vulnerabilities").status_code == 403
    assert client.get("/admin/settings/vulnerabilities/check/status").status_code == 403


def test_one_table_by_state_with_the_band(app, admin):
    """Una sola tabla, por estados (con vulnerabilidades, listas para actualizar, esperando al plazo, al día), cada uno
    con su fila de título; las de versión nueva, marcadas para los filtros; la banda, verde cuando no hay
    vulnerabilidades; las que no pide StorageWeb, con su nota."""
    client, _token = admin
    row = {"ecosystem": "PyPI", "kind": "Python", "group": "other", "installed": "1.0", "url": "", "error": "",
           "vulns": [], "risk": 0}
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY,
                              {**_result(), "rows": [{**row, "name": "vieja", "state": "behind", "latest": "2.0"}]})
    html = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    # Sin plazo (min_days 0): lista para actualizar
    assert 'data-adv-sep="ready"' in html and 'data-adv-sep="ok"' not in html and 'data-adv-sep="vulns"' not in html
    assert 'data-group="ready" data-ready>' in html and '<strong class="adv-ready">2.0</strong>' in html
    assert "Nadie la pide" in html and ">Actualizar a</th>" in html
    # Sin vulnerabilidades pero con algo por actualizar: la banda, naranja
    assert 'class="status-bar is-warn" id="advisories-band"' in html
    assert "Ninguna vulnerabilidad conocida · 1 lista para actualizar" in html
    # Con plazo: la de hoy espera (su barra y el día en que estará lista); con una intermedia madura, lista con esa
    today, month = clock.now_iso(), clock.iso_ago(days=30)
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY, {**_result(), "min_days": 7, "rows": [
            {**row, "name": "nueva", "state": "behind", "latest": "2.0", "latest_at": today},
            {**row, "name": "madura", "state": "behind", "latest": "3.0", "latest_at": today,
             "mature": "2.5", "mature_at": month, "mature_url": "https://pypi.org/project/madura/2.5/"}]})
    html = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    ready_on = clock.utcnow() + timedelta(days=7)
    assert 'data-group="wait" data-wait>' in html and '<span class="adv-wait">2.0</span>' in html
    assert html.count('class="adv-bars"') == 2 and 'class="is-on"' not in html          # de hoy: ninguna raya llena
    assert f"lista el {ready_on.day} " in visible(html)
    assert 'data-group="ready" data-ready>' in html and '<strong class="adv-ready">2.5</strong>' in html
    assert "hace 30 días" in html and "la 3.0 espera" in html and "https://pypi.org/project/madura/2.5/" in html
    assert "publicadas hace 7 días o más" in html and "publicadas hace menos de 7 días" in html
    assert "1 lista para actualizar · 1 esperando" in html
    assert 'data-adv-filter="ready"' in html and 'data-adv-filter="wait"' in html
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY,
                              {**_result(), "rows": [{**row, "name": "al-dia", "state": "current", "latest": "1.0"}]})
    html = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    assert 'data-adv-sep="ok"' in html and 'data-adv-sep="ready"' not in html
    assert 'class="status-bar is-ok" id="advisories-band"' in html and "Todo en orden" in html
    # Con vulnerabilidades, rojo, sea cual sea la más grave (la gravedad la dice cada biblioteca)
    vuln = {**row, "name": "fallo", "state": "current", "latest": "1.0",
            "vulns": [{"id": "GHSA-x", "severity": "moderate", "url": ""}]}
    for worst in ("moderate", "critical"):
        with app.app_context():
            maintenance.put_state(get_db(), advisories.RESULT_KEY, {**_result(1, worst), "rows": [vuln]})
        html = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
        assert 'class="status-bar is-bad" id="advisories-band"' in html, worst
        # Es la última y no la arregla ninguna: no dice «al día»
        assert ">sin versión corregida todavía</span>" in html and ">al día</span>" not in html
    # La columna Origen: lo que llega con StorageWeb, un extra, las herramientas y quién pide las demás
    origins = [{**row, "name": "flask", "group": "required"}, {**row, "name": "boto3", "group": "optional", "feature": "S3"},
               {**row, "name": "pytest", "group": "tools"}, {**row, "name": "botocore", "required_by": ["boto3", "s3transfer"]},
               {**row, "name": "mermaid", "group": "javascript", "ecosystem": "npm"},
               {**row, "name": "a", "required_by": ["x", "y", "z"]}]
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY,
                              {**_result(), "rows": [{**r, "state": "current", "latest": "1.0"} for r in origins]})
    html = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    for text in (">Origen</th>", '<use href="#i-branch"></use></svg>StorageWeb</span>', "Opcional: S3",
                 "Para desarrollar StorageWeb", "La piden boto3, s3transfer", "Incluida en StorageWeb",
                 'title="x, y, z"><svg class="icon icon-sm" aria-hidden="true"><use href="#i-branch"></use></svg>La piden x, y +1'):
        assert text in html, text
    # Cada cuánto se comprueba sola, en el menú del botón (de serie, cada día; aquí, en las pruebas, desactivada)
    assert "Cambiar la programación…" in html and "#f-schedule-vulnerability_check" in html
    assert "Solo con el botón: no se comprueba sola" in html
    update_settings(app, maintenance={"schedule": {"vulnerability_check": 1440}})
    html = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    assert "Se comprueba sola: cada día" in html and "Siguiente: toca ya" in html       # nunca se hizo: toca
    # Una más nueva que no se puede instalar: «al día», con la última aparte y quién la bloquea
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY, {**_result(), "rows": [{
            **row, "name": "python-dateutil", "state": "current", "installed": "2.9.0.post0", "latest": "2.9.0.post0",
            "published_version": "4.0.0", "blocked": [{"by": "botocore", "spec": "<3.0.0,>=2.1"}]}]})
    html = client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    assert "la 4.0.0 no es compatible:" in html and "botocore pide &lt;3.0.0,&gt;=2.1" in html
    assert " data-ready" not in html and " data-wait" not in html


def test_dependencies_why_tree_and_diagram_data(app, admin):
    """Las dependencias: el Origen se abre con todos los caminos hasta ella (1), la vista Árbol (2, recordada) y los
    datos del diagrama (3) en la página."""
    client, _token = admin
    base = {"ecosystem": "PyPI", "kind": "Python", "installed": "1.0", "url": "", "error": "", "vulns": [], "risk": 0,
            "state": "current", "latest": "1.0", "feature": ""}
    rows = [{**base, "name": "Flask", "group": "required", "required_by": []},
            {**base, "name": "Jinja2", "group": "other", "required_by": ["Flask"]},
            {**base, "name": "boto3", "group": "optional", "feature": "S3", "required_by": [], "state": "behind",
             "latest": "2.0"},
            {**base, "name": "botocore", "group": "other", "required_by": ["boto3"]},
            {**base, "name": "pip", "group": "other", "required_by": []}]
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY, {**_result(), "rows": rows})
    html = client.get("/admin/settings/vulnerabilities?view=table").get_data(as_text=True)
    assert html.count('class="popover adv-why"') == 5
    assert "Por qué está instalada Jinja2" in html and "Llega con StorageWeb: la pide Flask." in html
    assert "Opcional: S3" in html and "Hay una más nueva: 2.0" in html
    assert "No la pide nada de lo instalado" in html                           # pip
    assert 'id="adv-graph"' in html and '"botocore"' in html and "data-adv-diagram" in html
    assert "data-adv-tree" not in html
    tree = client.get("/admin/settings/vulnerabilities?view=tree").get_data(as_text=True)
    assert "data-adv-tree" in tree and 'id="dep-pypi-jinja2"' in tree and "Nadie las pide" in tree
    assert "Siempre" in tree and "data-sub-ready" in tree and "data-adv-find" in tree
    assert '<span class="adv-pill is-ready">→ 2.0</span>' in tree
    # Recordada: sin ?view= sigue en el árbol
    assert "data-adv-tree" in client.get("/admin/settings/vulnerabilities").get_data(as_text=True)
    # 4 · La vista Diagrama: el sitio donde lo dibuja el navegador, con los datos; ni tabla ni árbol
    diagram = client.get("/admin/settings/vulnerabilities?view=diagram").get_data(as_text=True)
    assert "data-adv-full" in diagram and 'id="adv-graph"' in diagram and "data-adv-find" in diagram
    assert "data-adv-tree" not in diagram and "data-adv-table" not in diagram
    # 4 · La vista Diagrama: el sitio donde lo dibuja el navegador, con los datos; ni tabla ni árbol
    diagram = client.get("/admin/settings/vulnerabilities?view=diagram").get_data(as_text=True)
    assert "data-adv-full" in diagram and 'id="adv-graph"' in diagram and "data-adv-find" in diagram
    assert "data-adv-tree" not in diagram and "data-adv-table" not in diagram


def test_a_library_whose_version_was_not_told_is_not_up_to_date(app, admin):
    """Si PyPI o npm no dijo la versión más nueva (``state`` ``unknown``), la biblioteca va en su propio grupo, no en
    «Al día»: no se sabe."""
    client, _token = admin
    row = {"ecosystem": "PyPI", "kind": "Python", "group": "required", "required_by": [], "vulns": [], "published_version": "",
           "blocked": []}
    result = _result()
    result["rows"] = [{**row, "name": "flask", "installed": "3.0.0", "latest": "3.0.0", "state": "current"},
                      {**row, "name": "werkzeug", "installed": "3.0.0", "latest": "", "state": "unknown"}]
    with app.app_context():
        maintenance.put_state(get_db(), advisories.RESULT_KEY, result)
    html = client.get("/admin/settings/vulnerabilities?view=table").get_data(as_text=True)
    assert 'data-adv-sep="unknown"' in html and 'data-adv-sep="ok"' in html
    unknown, ok = html.index('data-adv-sep="unknown"'), html.index('data-adv-sep="ok"')
    assert unknown < html.index(">werkzeug<") < ok < html.index(">flask<")
    # La fila lo dice (admin/advisories.js la enseña con cualquier filtro puesto) y la banda no dice «Todo en orden»
    assert 'data-group="unknown" data-unknown>' in html
    text = visible(html)
    assert "Ninguna vulnerabilidad conocida · 1 sin saber su versión más nueva" in text and "Todo en orden" not in text
    # En el árbol, su propia marca (no «Al día»)
    tree = client.get("/admin/settings/vulnerabilities?view=tree").get_data(as_text=True)
    assert 'class="adv-dot is-unknown" title="Sin saber la versión más nueva"' in tree and "data-unknown" in tree


def test_the_page_updates_itself(admin, app):
    """Se pone al día sola (live.js) con un suceso de aviso o más o un ajuste cambiado; no con cualquier cosa."""
    from storageweb import changes
    from storageweb.core import audit
    from storageweb.web.context import get_db
    client, _token = admin
    assert 'id="live-config"' in client.get("/admin/settings/security_status").get_data(as_text=True)
    ids = [changes.watch_id(changes.SECURITY)]
    with app.app_context():
        conn = get_db()
        before = changes.version(ids)
        audit.log(conn, "download", "home:/a.txt", username="ana")
        assert changes.version(ids) == before
        audit.log(conn, "settings_updated", None, username="root", detail="section=general")
        assert changes.version(ids) != before
