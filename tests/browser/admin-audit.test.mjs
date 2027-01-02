// Tests en un navegador de verdad: Seguridad → Auditoría: el registro, sus filtros, Ahora y el SIEM. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
test("auditoría: pulsar una línea abre un modal con sus datos", async () => {
  await page.go(`${BASE}/admin/settings/audit?action=login`);
  const row = "document.querySelector('tr.audit-row')";
  const entry = JSON.parse(await page.evaluate(`${row}.dataset.entry`));
  assert.equal(entry.action, "login");
  await page.evaluate(`${row}.click()`);
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .audit-fields')");
  const text = await page.evaluate("document.querySelector('dialog.sw-modal[open]').textContent");
  assert.match(text, /login/);
  assert.match(text, new RegExp(entry.user));
  // Cada código de su detalle, con su nombre; el código, al pasar el ratón
  const method = await page.evaluate(`(() => { const dt = document.querySelector('dialog.sw-modal[open] .audit-pairs dt[title=method]');
    return [dt.textContent, dt.nextSibling.textContent, dt.nextSibling.title]; })()`);
  assert.deepEqual(method, ["Método", "Local", "local"]);
  assert.ok(await page.evaluate("!!document.querySelector('dialog.sw-modal[open] a[href*=\"action=login\"]')"));
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  // Con el teclado: Enter sobre la fila
  await page.evaluate(`${row}.focus()`);
  await page.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
  await page.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .audit-fields')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  noErrors(page);
});
test("auditoría: recargar cambia solo las filas de la tabla (la página no se vuelve a montar)", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('#audit-tools [data-reload=rows]')");
  // Lo que no debe cambiar: la página (una marca en ella) y lo escrito en el filtro sin enviar
  await page.evaluate(`(() => {
    document.querySelector('.app-main').swMark = 'antes';
    document.querySelector('input[name=username]').value = 'a medias';
    window.__oldBody = document.querySelector('table[data-table=audit] tbody');
  })()`);
  await page.evaluate("document.querySelector('#audit-tools [data-reload=rows]').click()");
  await page.waitFor("document.querySelector('table[data-table=audit] tbody') !== window.__oldBody && !document.querySelector('#audit-tools [data-reload].is-busy')");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "antes", "la página es la misma");
  assert.equal(await page.evaluate("document.querySelector('input[name=username]').value"), "a medias", "el filtro se queda");
  assert.ok(await page.evaluate("!!document.querySelector('#audit-tools .table-columns')"), "Columnas sigue en su sitio");
  // Las filas nuevas abren su modal (escuchas delegadas)
  await page.evaluate("document.querySelector('tr.audit-row').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .audit-fields')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  noErrors(page);
});
test("auditoría: el borde de una cabecera se arrastra (lo que gana sale de Detalle) y el doble clic la ajusta", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.evaluate("SW.store('sw.table.cols:audit:widths', null)");
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('table[data-table=audit] th .col-resize')");
  // Acción e IP, en columnas propias ocultas de serie (Columnas las enseña)
  assert.deepEqual(await page.evaluate("[...document.querySelector('table[data-table=audit]').tHead.rows[0].cells].slice(4, 6).map((th) => getComputedStyle(th).display)"),
                   ["none", "none"], "Acción e IP, ocultas de serie");
  const widths = "[...document.querySelector('table[data-table=audit]').tHead.rows[0].cells].filter((th) => th.offsetWidth).map((th) => Math.round(th.getBoundingClientRect().width))";
  const before = await page.evaluate(widths);
  // A la vista (fuera de ella, el ratón no llega)
  await page.evaluate("document.querySelector('table[data-table=audit] thead').scrollIntoView({ block: 'center', inline: 'start', behavior: 'instant' })");
  await page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))");
  const grip = await page.evaluate(`(() => {
    const r = document.querySelector('table[data-table=audit] th .col-resize').getBoundingClientRect();
    return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
  })()`);
  const url = await page.evaluate("location.href");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: grip.x, y: grip.y });
  await page.send("Input.dispatchMouseEvent", { type: "mousePressed", x: grip.x, y: grip.y, button: "left", clickCount: 1 });
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: grip.x + 60, y: grip.y, button: "left" });
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: grip.x + 80, y: grip.y, button: "left" });
  await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: grip.x + 80, y: grip.y, button: "left", clickCount: 1 });
  const after = await page.evaluate(widths);
  assert.ok(Math.abs(after[0] - before[0] - 80) <= 2, `Cuándo, 80 px más ancha: ${before} → ${after}`);
  assert.ok(Math.abs(before.at(-1) - after.at(-1) - 80) <= 2, `Detalle, 80 px menos: ${before} → ${after}`);
  for (const i of [1, 2, 3]) assert.ok(Math.abs(after[i] - before[i]) <= 1, `las de en medio, igual: ${before} → ${after}`);
  assert.equal(await page.evaluate("location.href"), url, "el borde no ordena");
  assert.ok(await page.evaluate("!!SW.store('sw.table.cols:audit:widths')"), "recordado");
  // Doble clic: el ancho justo para lo más largo (sin nowrap que lo recorte: como al principio, a 1-2 px)
  await page.send("Input.dispatchMouseEvent", { type: "mousePressed", x: grip.x + 80, y: grip.y, button: "left", clickCount: 2 });
  await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: grip.x + 80, y: grip.y, button: "left", clickCount: 2 });
  await page.waitFor(`Math.abs(${widths}[0] - ${before[0]}) <= 3`);
  await page.evaluate("SW.store('sw.table.cols:audit:widths', null)");
  noErrors(page);
});
test("auditoría: los filtros se aplican solos (buscar con una pausa, «Qué» al cerrarlo, «Quién» al elegir)", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('form[data-audit-filters]')");
  // Buscar: al dejar de escribir; la página nueva deja el foco en el campo
  await page.evaluate(`(() => { const q = document.querySelector('input[name=q]'); q.focus(); q.value = 'login';
                                 q.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("new URLSearchParams(location.search).get('q') === 'login' && document.activeElement && document.activeElement.name === 'q'");
  // El otro campo que se busca al escribir, la IP, igual; y ninguno llena el historial
  const entries = await page.evaluate("history.length");
  for (const text of ["127.0.0.1", ""]) {
    await page.evaluate(`(() => { const ip = document.querySelector('#audit-log input[name=ip]'); ip.focus(); ip.value = '${text}';
                                   ip.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await page.waitFor(`new URLSearchParams(location.search).get('ip') === '${text}' && document.activeElement.name === 'ip'`);
  }
  assert.equal(await page.evaluate("history.length"), entries, "buscar al escribir no añade entradas al historial");
  // «Qué»: marcar no recarga; al cerrar el desplegable, sí
  await page.evaluate("document.querySelector('[data-audit-topics]').open = true");
  await page.evaluate("document.querySelector('[data-audit-topics] input[value=login]').click()");
  await page.evaluate("new Promise((r) => setTimeout(r, 300))");
  assert.equal(await page.evaluate("new URLSearchParams(location.search).get('topic')"), null, "marcar no aplica todavía");
  await page.evaluate("document.querySelector('[data-audit-topics]').open = false");
  await page.waitFor("new URLSearchParams(location.search).get('topic') === 'login'");
  // «Quién»: escribir busca personas; elegir una aplica el filtro por su cuenta
  await page.evaluate(`(() => { const w = document.querySelector('input[data-audit-who]'); w.focus(); w.value = 'st';
                                 w.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("!!document.querySelector('.combo-menu:not([hidden]) .combo-opt')");
  await page.evaluate("document.querySelector('.combo-menu:not([hidden]) .combo-opt[id]').click()");
  await page.waitFor("new URLSearchParams(location.search).get('username') === 'system'");
  // Sin moverse: lo que filtra cambia solo el registro (data-soft-parts), la página sigue donde estaba
  await page.evaluate("window.scrollTo(0, 120)");
  const y = await page.evaluate("Math.round(window.scrollY)");
  await page.evaluate("[...document.querySelectorAll('#audit-log nav.segmented a')].find((a) => a.textContent.trim() === 'Advertencia +').click()");
  await page.waitFor("new URLSearchParams(location.search).get('min_level') === 'warning'");
  assert.ok(Math.abs(await page.evaluate("Math.round(window.scrollY)") - y) <= 2, "la página no se mueve al filtrar");
  noErrors(page);
});
test("auditoría: recargar (o ponerse al día) con #audit-log en la dirección no mueve la página", async () => {
  await page.go(`${BASE}/admin/settings/audit?min_level=#audit-log`);
  await page.waitFor("!!document.querySelector('table[data-table=audit] tbody tr')");
  // Al final de la página, como quien lee las últimas filas
  await page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)");
  const before = await page.evaluate("Math.round(window.scrollY)");
  assert.ok(before > 0, "la página se desplaza");
  await page.evaluate("window.__mark = 'antes'; SW.nav.reload()");
  await page.waitFor("!document.documentElement.classList.contains('is-navigating') && !SW.nav.keepingScroll");
  await page.evaluate("new Promise((r) => setTimeout(r, 300))");
  const after = await page.evaluate("Math.round(window.scrollY)");
  assert.ok(Math.abs(after - before) <= 2, `se queda donde estaba: ${before} → ${after}`);
  noErrors(page);
});
test("auditoría: el detalle va en una línea y ⌄ lo despliega solo en esa fila, sin abrir el modal", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('.audit-detail-line')");
  // Uno que no cabe: más largo, y la tabla con otro ancho para que se vuelva a medir (ResizeObserver)
  await page.evaluate(`(() => {
    const line = document.querySelector('.audit-detail-line');
    line.firstElementChild.textContent = 'clave=' + 'muy-largo '.repeat(80);
    line.closest('tr').id = 'long-row';
    document.querySelector('table[data-table=audit]').style.width = '99%';
  })()`);
  await page.waitFor("document.querySelector('#long-row .audit-detail-line').classList.contains('has-more')");
  assert.ok(await page.evaluate("document.querySelector('#long-row td.audit-cell').offsetHeight < 60"), "en una línea");
  await page.evaluate("document.querySelector('#long-row .audit-more').click()");
  await page.waitFor("document.querySelector('#long-row .audit-cell').classList.contains('is-open')");
  assert.ok(await page.evaluate("document.querySelector('#long-row td.audit-cell').offsetHeight > 60"), "desplegado");
  assert.equal(await page.evaluate("!!document.querySelector('dialog.sw-modal[open]')"), false, "sin abrir el modal");
  assert.equal(await page.evaluate("document.querySelector('#long-row .audit-more').getAttribute('aria-expanded')"), "true");
  await page.evaluate("document.querySelector('#long-row .audit-more').click()");
  await page.waitFor("!document.querySelector('#long-row .audit-cell').classList.contains('is-open')");
  noErrors(page);
});
test("auditoría: Ahora se trae al abrir su pestaña y el formato del SIEM cambia el ejemplo", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('.js-tabs .tabs .tab')");
  await page.evaluate("window.__same = true");
  assert.ok(await page.evaluate("!!document.querySelector('#audit-summary[data-tab-load]')"), "sin abrirla, no se calcula");
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === 'Ahora').click()");
  await page.waitFor("!!document.querySelector('#audit-summary .audit-grid') && !document.querySelector('[data-tab-load]')");
  assert.equal(await page.evaluate("window.__same"), true, "sin recargar la página");
  // Ajustes → Niveles: subir «Se guarda» a Advertencia tacha Información en «Lo ve cada persona» y en el «Desde» del SIEM
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === 'Ajustes').click()");
  const stored = await page.evaluate("document.querySelector('input[name=audit_min_level]:checked').value");
  await page.evaluate("document.querySelector('input[name=audit_min_level][value=warning]').click()");
  const struck = (name) => `document.querySelector('input[name=${name}][value=info]').closest('.segment').classList.contains('is-unstored')`;
  await page.waitFor(`${struck("audit_own_activity_level")} && ${struck("audit_forward_min_level")}`);
  assert.equal(await page.evaluate("document.querySelectorAll('[data-level-bar=audit_min_level] i.is-active').length"), 3, "la barra, desde Aviso");
  await page.evaluate(`document.querySelector('input[name=audit_min_level][value=${stored}]').click()`);
  await page.waitFor(`!${struck("audit_own_activity_level")}`);
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === 'SIEM').click()");
  const before = await page.evaluate("document.querySelector('input[name=audit_syslog_format]:checked').value");
  await page.evaluate("document.querySelector('input[name=audit_syslog_format][value=json]').click()");
  await page.waitFor("document.querySelector('[data-siem-sample]:not([hidden])').textContent.includes('\"action\"')");
  await page.evaluate("document.querySelector('input[name=audit_syslog_format][value=cef]').click()");
  await page.waitFor("document.querySelector('[data-siem-sample]:not([hidden])').textContent.includes('CEF:0')");
  // Lo cambiado (fuera del formulario, con form=) despierta la barra de guardar; luego, lo de antes otra vez (sin
  // Descartar: en la tanda entera hay borradores de otras páginas y pediría confirmar descartarlos todos; por lo
  // mismo, la barra puede seguir fuera)
  await page.waitFor("!document.querySelector('#audit-form .save-bar').classList.contains('is-idle')");
  // Marcado «sin guardar» una vez, el grupo de botones (no cada botón, ni el elegido antes: JSON ya no)
  assert.deepEqual(await page.evaluate("[...document.querySelectorAll('.is-dirty')].map((el) => el.className)"),
                   ["segmented is-radio is-dirty"], "una marca, en el grupo");
  assert.ok(await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === 'SIEM').classList.contains('has-dirty')"),
            "la pestaña lo señala");
  await page.evaluate(`document.querySelector('input[name=audit_syslog_format][value=${before}]').click()`);
  await page.waitFor("!document.querySelector('.is-dirty')");
  await page.waitFor("!document.querySelector('[data-siem-sample]:not([hidden])').textContent.includes('CEF:0')");
  await page.evaluate("sessionStorage.clear()");
  noErrors(page);
});

// Una entrada nueva por detrás (un token de API) y la pregunta de live.js, ya
const newEntry = (label) => page.evaluate(`fetch('/profile/tokens', { method: 'POST', credentials: 'same-origin', redirect: 'manual',
  headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  body: new URLSearchParams({ _csrf: SW.csrf, label: '${label}', scope: 'read', days: '30' }) }).then(() => { SW.live.ask(); })`);
const openTab = (label) => page.evaluate(`[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === '${label}').click()`);

test("auditoría: al ponerse al día, en Ahora cambian solo las cifras y las listas con algo nuevo", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('.js-tabs .tabs .tab')");
  await openTab("Ahora");
  await page.waitFor("!!document.querySelector('#audit-summary .audit-grid')");
  // Cada pieza de ahora, marcada: las que siguen son las mismas; y «Cargando…» no vuelve a salir en ningún momento
  await page.evaluate(`(() => {
    document.querySelector('.app-main').swMark = document.getElementById('audit-summary').swMark = 'misma';
    document.querySelectorAll('#audit-summary .stat-tile, #audit-summary .card, #audit-summary .chart-card, #audit-summary .chart-col')
      .forEach((e) => { e.swMark = 'misma'; });
    window.__gone = 0;
    new MutationObserver(() => { if (!document.querySelector('#audit-summary .audit-grid')) window.__gone++; })
      .observe(document.body, { childList: true, subtree: true });
    window.__total = document.querySelector('#audit-summary .stat-value').textContent;
  })()`);
  await newEntry("al-dia-ahora");
  await page.waitFor("document.querySelector('#audit-summary .stat-value').textContent !== window.__total");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "misma", "la página no se vuelve a montar");
  assert.equal(await page.evaluate("document.getElementById('audit-summary').swMark"), "misma", "la pestaña, tampoco");
  assert.equal(await page.evaluate("window.__gone"), 0, "sin pasar por «Cargando…»");
  assert.ok(await page.evaluate("[...document.querySelectorAll('#audit-summary .card, #audit-summary .stat-tile')].every((e) => e.swMark === 'misma')"),
    "las tarjetas son las mismas: cambia lo de dentro");
  const kept = await page.evaluate("[...document.querySelectorAll('#audit-summary .chart-col')].filter((e) => e.swMark).length");
  assert.ok(kept >= 1, `las columnas sin cambios siguen (${kept})`);
  // Con Registro a la vista, el resumen no se calcula: se pide al volver a abrir su pestaña
  await openTab("Registro");
  await newEntry("al-dia-registro");
  await page.waitFor("/al-dia-registro/.test(document.querySelector('table[data-table=audit] tbody').innerHTML)");
  assert.ok(await page.evaluate("!!document.querySelector('#audit-summary[data-tab-load] .audit-grid')"), "lo de antes, hasta abrirla");
  await openTab("Ahora");
  await page.waitFor("!document.querySelector('#audit-summary[data-tab-load]')");
  assert.deepEqual(await page.evaluate("SW.component.pending()"), []);
  noErrors(page);
});
test("auditoría: al ponerse al día, en el registro entran las filas nuevas y lo demás se queda", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('table[data-table=audit] tbody tr')");
  await openTab("Registro");
  // Una fila desplegada, y un filtro a medio escribir (sin la pausa que lo aplica: se escribe sin avisar)
  await page.evaluate(`(() => {
    const row = document.querySelector('table[data-table=audit] tbody tr');
    row.swMark = 'misma'; row.querySelector('.audit-cell').classList.add('is-open');
    window.__first = row;
    const q = document.querySelector('.audit-search input[name=q]');
    q.focus(); q.value = 'a medias';
  })()`);
  await newEntry("fila-nueva");
  await page.waitFor("[...document.querySelectorAll('table[data-table=audit] tbody tr.is-new')].some((r) => /fila-nueva/.test(r.dataset.entry))");     // iluminada
  assert.ok(await page.evaluate("window.__first.isConnected && window.__first.querySelector('.audit-cell').classList.contains('is-open')"),
    "la de antes es la misma, y sigue desplegada");
  assert.equal(await page.evaluate("document.querySelector('.audit-search input[name=q]').value"), "a medias");
  assert.ok(await page.evaluate("document.activeElement === document.querySelector('.audit-search input[name=q]')"), "y el foco");
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false, "sin aviso");
  await page.evaluate("document.querySelector('.audit-search input[name=q]').value = ''");
  // En otro orden las filas no se mueven: avisa, y «Actualizar» las pone al día sin volver a montar la página
  await page.go(`${BASE}/admin/settings/audit?sort=at&order=asc&q=orden-`);
  await page.waitFor("!!document.querySelector('[data-live-hold]')");
  await page.evaluate("document.querySelector('.app-main').swMark = 'misma'");
  await newEntry("orden-nuevo");
  await page.waitFor("!!document.querySelector('.live-notice')");
  assert.ok(!(await page.evaluate("/orden-nuevo/.test(document.querySelector('table[data-table=audit] tbody').innerHTML)")), "sin tocar");
  await page.evaluate("document.querySelector('.live-notice .btn').click()");
  await page.waitFor("/orden-nuevo/.test(document.querySelector('table[data-table=audit] tbody').innerHTML)");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "misma");
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false);
  noErrors(page);
});
