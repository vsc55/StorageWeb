// Tests en un navegador de verdad: la navegación de la administración: el buscador Ctrl+K, los componentes que llegan sin recargar, Examinar, la barra lateral, las tablas (ordenar y columnas), el Resumen y las confirmaciones. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
test("Ctrl+K abre el buscador de la administración y encuentra ajustes", async () => {
  await page.go(`${BASE}/admin/`);
  await page.press("k", { ctrl: true });
  await page.waitFor("document.getElementById('admin-search').open");
  await page.evaluate(`(() => { const i = document.querySelector('#admin-search input');
                               i.value = 'cuota'; i.dispatchEvent(new Event('input')); })()`);
  await page.waitFor("document.querySelectorAll('#admin-search-results a').length > 0");
  noErrors(page);
});
test("componentes: lo que llega sin recargar queda preparado y al cambiar de página no se acumulan", async () => {
  await page.go(`${BASE}/admin/users?view=list`);
  await page.waitFor("SW.component.list().includes('#bulk-form')");
  assert.deepEqual(await page.evaluate("SW.component.pending()"), [], "todo preparado al cargar");
  const before = await page.evaluate("SW.component.list().length");
  // Solo las filas, como el botón de recargar: las nuevas quedan preparadas y la selección múltiple las cuenta
  await page.evaluate(`(() => {
    window.__usersBody = document.querySelector('table[data-table=users] tbody');
    SW.nav.rows(document.querySelector('table[data-table=users]'), location.href);
  })()`);
  await page.waitFor("!document.contains(window.__usersBody)");
  assert.deepEqual(await page.evaluate("SW.component.pending()"), [], "las filas nuevas, preparadas");
  await page.evaluate("document.querySelector('.bulk-check').click()");
  await page.waitFor("document.getElementById('bulk-form').classList.contains('has-selection')");
  assert.match(await page.evaluate("document.getElementById('bulk-count').textContent"), /1/);
  await page.evaluate("document.querySelector('.bulk-check').click()");
  // Otra página y vuelta, sin recargar: los componentes de una página se van con ella (no se acumulan)
  await page.evaluate("SW.nav.go('/admin/settings/audit')");
  await page.waitFor("location.pathname === '/admin/settings/audit' && SW.component.list().includes('table[data-table=audit]')");
  assert.ok(await page.evaluate("!SW.component.list().includes('#bulk-form')"), "la barra de usuarios ya no está");
  await page.evaluate("SW.nav.go('/admin/users')");
  await page.waitFor("location.pathname === '/admin/users' && SW.component.list().includes('#bulk-form')");
  // Los scripts de la página llegan uno tras otro: se espera a que estén todos (si se acumularan, nunca sería igual)
  await page.waitFor(`SW.component.list().length === ${before}`);
  assert.deepEqual(await page.evaluate("SW.component.pending()"), []);
  // Las páginas ya convertidas: al cargar, nada sin preparar
  for (const [path, selector] of [["/f/home/", "#file-table"], ["/trash?view=list", "#trash-search"],
                                  ["/trash?view=explorer", "#trash-pick"], ["/admin/settings/notifications", ".js-tabs"]]) {
    await page.go(`${BASE}${path}`);
    await page.waitFor(`SW.component.list().includes('${selector}')`);
    assert.deepEqual(await page.evaluate("SW.component.pending()"), [], `todo preparado en ${path}`);
  }
  // Paneles: el panel de otra persona llega sin recargar; sus pestañas y su lista quedan preparadas
  await page.go(`${BASE}/admin/users/panel`);
  await page.waitFor("!!document.querySelector('.md-list a.md-item:not(.active)')");
  await page.evaluate(`(() => {
    window.__oldPage = document.querySelector('.page');
    document.querySelector('.md-list a.md-item:not(.active)').click();
  })()`);
  await page.waitFor("!document.contains(window.__oldPage) && !!document.querySelector('.page .md-detail')");
  assert.deepEqual(await page.evaluate("SW.component.pending()"), [], "el panel nuevo, preparado");
  // Llegar sin recargar a páginas con lo suyo (el buscador del Resumen, el editor, el Inicio): preparado igual
  for (const path of ["/admin", "/home", "/admin/settings/maintenance", "/admin/settings/vulnerabilities"]) {
    await page.evaluate(`SW.nav.go('${path}')`);
    await page.waitFor(`location.pathname.startsWith('${path}') && !document.documentElement.classList.contains('is-navigating')`);
    assert.deepEqual(await page.evaluate("SW.component.pending()"), [], `todo preparado al llegar sin recargar a ${path}`);
  }
  await page.evaluate("SW.nav.go('/admin')");
  await page.waitFor("location.pathname.startsWith('/admin') && !!document.querySelector('[data-open-search] input')");
  await page.evaluate("document.querySelector('[data-open-search]').requestSubmit()");     // Enter en la caja
  await page.waitFor("document.getElementById('admin-search').open");
  await page.evaluate("document.getElementById('admin-search').close()");
  noErrors(page);
});
test("rutas: Examinar abre las carpetas para elegir y al escribir se autocompleta", async () => {
  await page.go(`${BASE}/admin/users?q=ana`);               // la lista filtrada: solo ana
  const href = await page.evaluate("document.querySelector('.user-actions a.btn-icon')?.getAttribute('href')");
  assert.ok(href, "la ficha de ana");
  await page.go(`${BASE}${href}`);
  // Los favoritos están en su pestaña de la ficha
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Favoritos').click()");
  const input = "document.querySelector('#sec-favorites input[name=path]')";
  await page.evaluate(`${input}.parentNode.querySelector('.path-browse').click()`);
  await page.waitFor("[...document.querySelectorAll('dialog.sw-modal[open] .picker-item')].some((b) => b.textContent.trim() === 'Muchos')");
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] .picker-item')].find((b) => b.textContent.trim() === 'Muchos').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .picker-where').textContent === '/Muchos'");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] .picker .btn-primary').click()");
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  assert.equal(await page.evaluate(`${input}.value`), "Muchos");
  // Autocompletado: escribir de verdad (el selector no atiende a los eventos que pone él mismo)
  await page.evaluate(`(() => { const i = ${input}; i.value = ''; i.focus(); })()`);
  await page.send("Input.insertText", { text: "no" });
  await page.waitFor(`[...${input}.list.options].some((o) => o.value === 'notas.md')`);
  noErrors(page);
});
test("ajustes y operaciones sin recargar la web entera: bloquear y desbloquear una IP, cambiar de página", async () => {
  await page.go(`${BASE}/admin/settings/security`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Direcciones')).click()");
  // Columnas y Recargar, en la última cabecera de la tabla
  await page.waitFor("document.querySelectorAll('table[data-table=ip-bans] thead button').length >= 2");
  await page.evaluate("window.__misma = 1");
  await page.evaluate(`(() => { const f = document.querySelector('form.ip-form input[name=kind][value=ban]').form;
    f.querySelector('input[name=network]').value = '198.51.100.77';
    f.querySelector('button[type=submit]').click(); })()`);
  const row = "[...document.querySelectorAll('#ip-rules tbody tr')].find((r) => r.textContent.includes('198.51.100.77'))";
  await page.waitFor(`!!(${row}) && !!document.querySelector('.toast')`);
  assert.equal(await page.evaluate("window.__misma"), 1, "bloquear: sin recargar");
  await page.evaluate(`${row}.querySelector("td.actions form:last-of-type button").click()`);
  // Desbloquear pide el motivo (como arriba): una respuesta rápida y desbloquea
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] [data-reason-chip]')");
  await page.evaluate("(() => { const d = document.querySelector('dialog.sw-modal[open]'); d.querySelector('[data-reason-chip]').click(); d.querySelector('button[value=ok]').click(); })()");
  await page.waitFor(`!(${row})`);
  // El menú de la zona: otra página de ajustes, igual
  await page.evaluate("[...document.querySelectorAll('.zone-link')].find((a) => /Contraseñas/.test(a.textContent)).click()");
  await page.waitFor("location.pathname === '/admin/settings/passwords' && /Contraseñas/.test(document.querySelector('h1').textContent)");
  assert.equal(await page.evaluate("window.__misma"), 1, "cambiar de página: sin recargar");
  assert.ok(await page.evaluate("!!document.querySelector('.zone-link.active[href=\"/admin/settings/passwords\"]')"), "el menú marca la nueva");
  // A Auditoría (la misma zona, otra plantilla), igual
  await page.evaluate("[...document.querySelectorAll('.zone-link')].find((a) => a.getAttribute('href') === '/admin/settings/audit').click()");
  await page.waitFor("location.pathname === '/admin/settings/audit' && !!document.querySelector('#audit-table, table.files')");
  assert.equal(await page.evaluate("window.__misma"), 1, "a Auditoría: sin recargar");
  noErrors(page);
});
test("barra lateral: entre todas las secciones sin recargar la web", async () => {
  await page.go(`${BASE}/admin/users`);              // Personas en Lista (la vista se recuerda; Paneles se carga entera)
  await page.go(`${BASE}/admin/settings/general`);
  const rail = (href) => `document.querySelector('.rail a.rail-item[href="${href}"]')`;
  await page.evaluate("window.__misma = 1");
  // «Archivos» (/files) lleva a la última carpeta vista (o a la personal): una dirección que empieza por /f/
  for (const [href, path] of [["/files", "/f/"], ["/trash", "/trash"], ["/admin/users/", "/admin/users"],
                              ["/admin/settings/security_status", "/admin/settings/security_status"]]) {
    await page.evaluate(`${rail(href)}.click()`);
    await page.waitFor(`location.pathname.indexOf('${path}') === 0 && ${rail(href)}.classList.contains('active')`);
    assert.equal(await page.evaluate("window.__misma"), 1, `${href}: sin recargar`);
  }
  // Inicio y el Resumen, igual
  for (const [href, path] of [["/home", "/home"], ["/admin/", "/admin/"]]) {
    await page.evaluate(`${rail(href)}.click()`);
    await page.waitFor(`location.pathname === '${path}' && ${rail(href)}.classList.contains('active')`);
    assert.equal(await page.evaluate("window.__misma"), 1, `${href}: sin recargar`);
  }
  noErrors(page);
});
test("tablas: ordenar al pulsar la cabecera (en el servidor si van por páginas) y elegir columnas, que se recuerdan", async () => {
  // Usuarios va por páginas: ordena el servidor (?sort=&order=)
  await page.go(`${BASE}/admin/users`);
  const names = () => page.evaluate("[...document.querySelectorAll('table.users-table tbody td.name strong')].map((s) => s.textContent.trim())");
  const before = await names();
  assert.equal(await page.evaluate("document.querySelector('th[data-sort-server=user]').getAttribute('aria-sort')"), "ascending");
  // En el servidor y sin recargar la web entera (softnav.js): la tabla nueva, la misma página
  await page.evaluate("window.__misma = 1; document.querySelector('th[data-sort-server=user] .sort-btn').click()");
  await page.waitFor("/sort=user&order=desc/.test(location.search) && document.querySelector('table.users-table').dataset.sortOrder === 'desc'");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  assert.deepEqual(await names(), [...before].reverse());
  // Columnas: quitar «Origen», que se recuerda al volver; «Ver todas las columnas» la devuelve
  const sourceHidden = "getComputedStyle(document.querySelector('table.users-table thead th:nth-child(3)')).display === 'none'";
  // El botón va en la última cabecera (sin línea encima) y su lista se abre junto a él, no en otra parte de la página
  assert.ok(await page.evaluate("!!document.querySelector('table.users-table thead th:last-child .table-columns.in-head')"), "en la cabecera");
  await page.evaluate("document.querySelector('.table-columns summary').click()");
  await page.waitFor("document.querySelector('.table-columns[open]')");
  const near = await page.evaluate("(() => { const b = document.querySelector('.table-columns[open] .table-columns-body').getBoundingClientRect(); const s = document.querySelector('.table-columns[open] summary').getBoundingClientRect(); return JSON.stringify({ dx: Math.round(b.right - s.right), dy: Math.round(b.top - s.bottom) }); })()");
  assert.ok(Math.abs(JSON.parse(near).dx) <= 2 && JSON.parse(near).dy >= 0 && JSON.parse(near).dy <= 12, "la lista junto al botón: " + near);
  await page.evaluate("[...document.querySelectorAll('.table-columns-body label')].find((l) => /Origen/.test(l.textContent)).querySelector('input').click()");
  await page.waitFor(sourceHidden);
  assert.ok(await page.evaluate("getComputedStyle(document.querySelector('table.users-table tbody tr td:nth-child(3)')).display === 'none'"));
  await page.go(`${BASE}/admin/users`);
  await page.waitFor(sourceHidden);
  await page.evaluate("document.querySelector('.table-columns summary').click()");
  await page.evaluate("document.querySelector('.table-columns-body .btn').click()");
  await page.waitFor(`!(${sourceHidden})`);
  // Auditoría: el botón Columnas va en la línea de la paginación de arriba, no en una línea aparte
  await page.go(`${BASE}/admin/settings/audit`);
  assert.ok(await page.evaluate("!!document.querySelector('.pager-top #audit-tools .table-columns')"), "Columnas junto a la paginación");
  // Otra página de la tabla: solo cambian las filas y la paginación (la página es la misma); atrás, igual. De 10 en
  // 10 (lo más pequeño de «Por página»), para que haya más de una página
  await page.go(`${BASE}/admin/settings/audit?per_page=10`);
  await page.evaluate(`(() => {
    document.querySelector('.app-main').swMark = 'auditoria';
    window.__first = document.querySelector('tr.audit-row').dataset.entry;
    document.querySelector('.pager-top a[rel=next]').click();
  })()`);
  await page.waitFor("new URLSearchParams(location.search).get('page') === '2' && document.querySelector('tr.audit-row').dataset.entry !== window.__first");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "auditoria", "la página no se vuelve a montar");
  assert.match(await page.evaluate("document.getElementById('pager-top-pages').textContent"), /2/);
  await page.evaluate("history.back()");
  await page.waitFor("!new URLSearchParams(location.search).get('page') && document.querySelector('tr.audit-row').dataset.entry === window.__first");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "auditoria", "atrás, tampoco");
  // En el navegador: una tabla sin páginas (Sistema → Información) se ordena y se le da la vuelta
  await page.go(`${BASE}/admin/settings/system`);
  const result = await page.evaluate(`(() => {
    const table = [...document.querySelectorAll('table.files')].find((t) => t.tBodies[0] && t.tBodies[0].rows.length > 3 && t.querySelector('.sort-btn'));
    const th = table.querySelector('th .sort-btn').closest('th');
    const column = () => [...table.tBodies[0].rows].map((r) => r.cells[th.cellIndex].textContent.trim());
    th.querySelector('.sort-btn').click();
    const up = column();
    th.querySelector('.sort-btn').click();
    return { up, down: column(), aria: th.getAttribute('aria-sort') };
  })()`);
  assert.equal(result.aria, "descending");
  assert.notDeepEqual(result.up, result.down);
  noErrors(page);
});
test("Resumen: las cinco vistas se abren desde su selector, con las barras pintadas y sin errores", async () => {
  for (const [view, text] of [["pending", "Pospuestos"], ["trends", "Archivos subidos por día"],
                              ["space", "Cuotas, de más llena a menos"], ["security", "Quién intenta entrar"],
                              ["zones", "Lo que más se hace"]]) {
    await page.go(`${BASE}/admin/`);
    await page.evaluate(`document.querySelector('.ov-tabs a[href$="view=${view}"]').click()`);
    await page.waitFor(`location.search.includes('view=${view}') && document.body.textContent.includes(${JSON.stringify(text)})`);
    assert.equal(await page.evaluate("document.querySelector('.ov-tab.active').getAttribute('aria-current')"), "page");
    // las barras: la anchura la pone common.js (data-percent), nunca un style="" de la plantilla
    assert.ok(await page.evaluate("[...document.querySelectorAll('.overview [data-percent]')].every((s) => s.style.width !== '')"));
    noErrors(page);
  }
});
test("una confirmación con data-confirm-points: la pregunta de título y lo que pasará en una lista", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  await page.evaluate("document.getElementById('m365-unlink-form').requestSubmit()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] .sw-modal-points')");
  assert.equal(await page.evaluate("document.querySelector('dialog.sw-modal[open] .sw-modal-title').textContent"), "¿Desvincular la aplicación?");
  assert.equal(await page.evaluate("document.querySelectorAll('dialog.sw-modal[open] .sw-modal-points li').length"), 3);
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=cancel]').click()");
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  noErrors(page);
});
