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
test("el buscador del Resumen, abierto al pulsar su caja, se cierra con Escape y pulsando fuera", async () => {
  await page.go(`${BASE}/admin/`);
  const isOpen = "document.getElementById('admin-search').open";
  const settled = () => page.evaluate("new Promise((r) => setTimeout(r, 250))");
  const clickAt = async ({ x, y }) => {
    for (const type of ["mousePressed", "mouseReleased"]) await page.send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
  };
  const box = await page.evaluate(`(() => { const r = document.querySelector('[data-open-search] input').getBoundingClientRect();
                                            return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
  for (const close of [() => page.press("Escape"), () => clickAt({ x: 5, y: 5 })]) {
    await clickAt(box);
    await page.waitFor(isOpen);
    await settled();
    assert.equal(await page.evaluate(isOpen), true, "sigue abierto al soltar el ratón");
    await close();
    await settled();          // al cerrar, el foco vuelve a donde estaba: no puede abrirlo otra vez
    assert.equal(await page.evaluate(isOpen), false, "se cierra y no vuelve a abrirse");
  }
  noErrors(page);
});
test("con la red lenta, una página de ajustes no se ve a medio montar al llegar desde otra", async () => {
  await page.go(`${BASE}/admin/settings/integrity`);
  await page.evaluate("window.__mark = 'misma'");
  await page.send("Network.enable");
  await page.send("Network.clearBrowserCache");
  // Cada respuesta tarda más que el tope con el que la página nueva espera escondida a sus scripts (softnav.js, 2 s)
  const network = { offline: false, downloadThroughput: -1, uploadThroughput: -1 };
  await page.send("Network.emulateNetworkConditions", { ...network, latency: 2300 });
  try {
    await page.evaluate(`(() => {
      window.__half = 0;
      const look = () => {
        const box = document.querySelector('.app-main .page .js-tabs');
        if (location.pathname.endsWith('/auth') && box && !box.classList.contains('tabs-side')
            && getComputedStyle(box.closest('.page')).opacity !== '0') window.__half++;
        requestAnimationFrame(look);
      };
      look();
      document.querySelector('.zone-nav a[href="/admin/settings/auth"]').click();
    })()`);
    await page.waitFor("location.pathname === '/admin/settings/auth' && !!document.querySelector('.js-tabs.tabs-side')", 15000);
    await page.evaluate("new Promise((r) => setTimeout(r, 300))");
  } finally {
    await page.send("Network.emulateNetworkConditions", { ...network, latency: 0 });
  }
  assert.equal(await page.evaluate("window.__mark"), "misma", "sin recargar la web");
  assert.equal(await page.evaluate("window.__half"), 0, "nunca a la vista sin sus pestañas");
  assert.equal(await page.evaluate("getComputedStyle(document.querySelector('[data-save-bar]')).display"), "none");
  noErrors(page);
});
test("componentes: lo que llega sin recargar queda preparado y al cambiar de página no se acumulan", async () => {
  await page.go(`${BASE}/admin/users/list?view=list`);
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
  await page.evaluate("SW.nav.go('/admin/users/list')");
  await page.waitFor("location.pathname === '/admin/users/list' && SW.component.list().includes('#bulk-form')");
  // Los scripts de la página llegan uno tras otro: se espera a que estén todos (si se acumularan, nunca sería igual)
  await page.waitFor(`SW.component.list().length === ${before}`);
  assert.deepEqual(await page.evaluate("SW.component.pending()"), []);
  // Las páginas ya convertidas: al cargar, nada sin preparar
  for (const [path, selector] of [["/f/home/", "#file-table"], ["/trash?view=list", "#trash-bulk"],
                                  ["/trash?view=explorer", "#trash-pick"], ["/admin/settings/notifications", ".js-tabs"]]) {
    await page.go(`${BASE}${path}`);
    await page.waitFor(`SW.component.list().includes('${selector}')`);
    assert.deepEqual(await page.evaluate("SW.component.pending()"), [], `todo preparado en ${path}`);
  }
  // Paneles: el panel de otra persona llega sin recargar; sus pestañas y su lista quedan preparadas
  await page.go(`${BASE}/admin/users/panel`);
  await page.waitFor("!!document.querySelector('.panel-list a.panel-item:not(.is-selected)')");
  await page.evaluate(`(() => {
    window.__oldPage = document.querySelector('.page');
    document.querySelector('.panel-list a.panel-item:not(.is-selected)').click();
  })()`);
  await page.waitFor("!document.contains(window.__oldPage) && !!document.querySelector('.page .panel-detail')");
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
  await page.go(`${BASE}/admin/users/list?q=ana`);               // la lista filtrada: solo ana
  const href = await page.evaluate("document.querySelector('td.actions .row-buttons a.btn-icon')?.getAttribute('href')");
  assert.ok(href, "la ficha de ana");
  await page.go(`${BASE}${href}`);
  // Los favoritos están en su pestaña de la ficha
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Favoritos').click()");
  const input = "document.querySelector('#sec-favorites input[name=path]')";
  await page.evaluate(`${input}.parentNode.querySelector('.path-browse').click()`);
  await page.waitFor("[...document.querySelectorAll('dialog.sw-modal[open] .path-picker-item')].some((b) => b.textContent.trim() === 'Muchos')");
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] .path-picker-item')].find((b) => b.textContent.trim() === 'Muchos').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .path-picker-where').textContent === '/Muchos'");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  assert.equal(await page.evaluate(`${input}.value`), "Muchos");
  // Autocompletado: escribir de verdad (el selector no atiende a los eventos que pone él mismo)
  await page.evaluate(`(() => { const i = ${input}; i.value = ''; i.focus(); })()`);
  await page.send("Input.insertText", { text: "no" });
  await page.waitFor(`[...${input}.list.options].some((o) => o.value === 'notas.md')`);
  noErrors(page);
});
test("ajustes y operaciones sin recargar la web entera: bloquear y desbloquear una IP, cambiar de página", async () => {
  await page.go(`${BASE}/admin/settings/blocking`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Direcciones')).click()");
  // Columnas y Recargar, en la última cabecera de la tabla
  await page.waitFor("document.querySelectorAll('table[data-table=blk-ip-bans] thead button').length >= 2");
  await page.evaluate("window.__misma = 1");
  await page.evaluate(`(() => { const f = document.querySelector('form.blk-ip-form input[name=kind][value=ban]').form;
    f.querySelector('input[name=network]').value = '198.51.100.77';
    f.querySelector('button[type=submit]').click(); })()`);
  const row = "[...document.querySelectorAll('#blk-ip-rules tbody tr')].find((r) => r.textContent.includes('198.51.100.77'))";
  await page.waitFor(`!!(${row}) && !!document.querySelector('.toast')`);
  assert.equal(await page.evaluate("window.__misma"), 1, "bloquear: sin recargar");
  await page.evaluate(`${row}.querySelector("td.actions form:last-of-type button").click()`);
  // Desbloquear pide el motivo (como arriba): una respuesta rápida y desbloquea
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] [data-note-chip]')");
  await page.evaluate("(() => { const d = document.querySelector('dialog.sw-modal[open]'); d.querySelector('[data-note-chip]').click(); d.querySelector('button[value=ok]').click(); })()");
  await page.waitFor(`!(${row})`);
  // El menú de la zona: otra página de ajustes, igual
  await page.evaluate("[...document.querySelectorAll('.zone-link')].find((a) => /Contraseñas/.test(a.textContent)).click()");
  await page.waitFor("location.pathname === '/admin/settings/passwords' && /Contraseñas/.test(document.querySelector('h1').textContent)");
  assert.equal(await page.evaluate("window.__misma"), 1, "cambiar de página: sin recargar");
  assert.ok(await page.evaluate("!!document.querySelector('.zone-link.is-current[href=\"/admin/settings/passwords\"]')"), "el menú marca la nueva");
  // A Auditoría (la misma zona, otra plantilla), igual
  await page.evaluate("[...document.querySelectorAll('.zone-link')].find((a) => a.getAttribute('href') === '/admin/settings/audit').click()");
  await page.waitFor("location.pathname === '/admin/settings/audit' && !!document.querySelector('#audit-table, table.files')");
  assert.equal(await page.evaluate("window.__misma"), 1, "a Auditoría: sin recargar");
  noErrors(page);
});
test("barra lateral: entre todas las secciones sin recargar la web", async () => {
  await page.go(`${BASE}/admin/users/list`);              // Personas en Lista (la vista se recuerda; Paneles se carga entera)
  await page.go(`${BASE}/admin/settings/general`);
  const rail = (href) => `document.querySelector('.rail a.rail-item[href="${href}"]')`;
  await page.evaluate("window.__misma = 1");
  // «Archivos» (/files) lleva a la última carpeta vista (o a la personal): una dirección que empieza por /f/
  for (const [href, path] of [["/files", "/f/"], ["/trash", "/trash"], ["/admin/users/", "/admin/users/list"],
                              ["/admin/settings/security_status", "/admin/settings/security_status"]]) {
    await page.evaluate(`${rail(href)}.click()`);
    await page.waitFor(`location.pathname.indexOf('${path}') === 0 && ${rail(href)}.classList.contains('is-current')`);
    assert.equal(await page.evaluate("window.__misma"), 1, `${href}: sin recargar`);
  }
  // Inicio y el Resumen, igual
  for (const [href, path] of [["/home", "/home"], ["/admin/", "/admin/"]]) {
    await page.evaluate(`${rail(href)}.click()`);
    await page.waitFor(`location.pathname === '${path}' && ${rail(href)}.classList.contains('is-current')`);
    assert.equal(await page.evaluate("window.__misma"), 1, `${href}: sin recargar`);
  }
  noErrors(page);
});
test("tablas: ordenar al pulsar la cabecera (en el servidor si van por páginas) y elegir columnas, que se recuerdan", async () => {
  // Usuarios va por páginas: ordena el servidor (?sort=&order=)
  await page.go(`${BASE}/admin/users/list`);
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
  await page.go(`${BASE}/admin/users/list`);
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
  await page.go(`${BASE}/admin/settings/about`);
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
                              ["space", "Compartido fuera"], ["security", "Estado de la seguridad"],
                              ["zones", "Lo que más se hace"]]) {
    await page.go(`${BASE}/admin/`);
    await page.evaluate(`document.querySelector('.ov-tabs a[href$="view=${view}"]').click()`);
    await page.waitFor(`location.search.includes('view=${view}') && document.body.textContent.includes(${JSON.stringify(text)})`);
    assert.equal(await page.evaluate("document.querySelector('.ov-tab.is-active').getAttribute('aria-current')"), "page");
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
test("tablas data-reorder: el orden guardado, las filas que llegan después y «Restablecer el orden»", async () => {
  await page.go(`${BASE}/admin`);
  // Una tabla de cinco columnas (la última, la de Columnas, no se mueve) con Persona y Archivo cambiadas de sitio
  await page.evaluate("SW.store('sw.table.cols:t-orden:order', JSON.stringify([1, 0, 2, 3, 4]))");
  await page.evaluate(`(() => {
    const div = document.createElement('div');
    div.innerHTML = '<table class="files" data-table="t-orden" data-reorder data-resize><thead><tr><th>Persona</th><th>Archivo</th><th>Carpeta</th><th>Tipo</th><th>Estado</th></tr></thead>'
      + '<tbody><tr><td>p1</td><td>a1</td><td>c1</td><td>t1</td><td>e1</td></tr><tr><td colspan="5">vacía</td></tr></tbody></table>';
    div.id = 't-orden-box';
    document.querySelector('.page').appendChild(div);
  })()`);
  await page.waitFor("document.querySelector('table[data-table=t-orden]').dataset.tableReady === '1'");
  const heads = "[...document.querySelector('table[data-table=t-orden]').tHead.rows[0].cells].map((th) => th.dataset.colId + ':' + th.textContent.trim().slice(0, 7).trim())";
  const cells = "[...document.querySelector('table[data-table=t-orden] tbody').rows[0].cells].map((c) => c.textContent)";
  assert.deepEqual(await page.evaluate(heads), ["1:Archivo", "0:Persona", "2:Carpeta", "3:Tipo", "4:Estado"]);
  assert.deepEqual(await page.evaluate(cells), ["a1", "p1", "c1", "t1", "e1"]);
  assert.equal(await page.evaluate("document.querySelector('table[data-table=t-orden] tbody').rows[1].cells.length"), 1, "la fila de una celda, igual");
  assert.deepEqual(await page.evaluate("[...document.querySelector('table[data-table=t-orden]').tHead.rows[0].cells].map((th) => th.draggable)"),
                   [true, true, true, true, false], "la última no se arrastra");
  // Filas nuevas (recargar, otra página), en el orden de la plantilla: se colocan como las de ahora
  await page.evaluate(`(() => {
    const table = document.querySelector('table[data-table=t-orden]');
    const body = document.createElement('tbody');
    body.innerHTML = '<tr><td>p2</td><td>a2</td><td>c2</td><td>t2</td><td>e2</td></tr>';
    SW.swap(table.tBodies[0], body);
  })()`);
  assert.deepEqual(await page.evaluate(cells), ["a2", "p2", "c2", "t2", "e2"]);
  // Restablecer: el de la plantilla, olvidado
  await page.evaluate("[...document.querySelectorAll('table[data-table=t-orden] .table-columns-body .btn')].find((b) => /orden/.test(b.textContent)).click()");
  assert.deepEqual(await page.evaluate(cells), ["p2", "a2", "c2", "t2", "e2"]);
  assert.equal(await page.evaluate("SW.store('sw.table.cols:t-orden:order')"), null);
  await page.evaluate("document.getElementById('t-orden-box').remove()");
  noErrors(page);
});
test("tablas: las filas de detalle se abren con su botón (o todas a la vez) y van siempre detrás de la suya al ordenar", async () => {
  await page.go(`${BASE}/admin`);
  await page.evaluate(`(() => {
    const div = document.createElement('div');
    div.id = 't-detalle-box';
    const cells = (a, b) => '<td>' + a + '</td><td>' + b + '</td><td>x</td><td>y</td><td>z</td>';
    div.innerHTML = '<table class="files" data-table="t-detalle"><thead><tr><th>Nombre</th><th>Número</th><th>C</th><th>D</th><th>E</th></tr></thead><tbody>'
      + '<tr>' + cells('<button type="button" data-detail-toggle aria-expanded="false">b</button>', 2) + '</tr>'
      + '<tr data-detail hidden>' + cells('de b', 9) + '</tr><tr data-detail hidden><td colspan="5">más de b</td></tr>'
      + '<tr>' + cells('<button type="button" data-detail-toggle aria-expanded="false">a</button>', 1) + '</tr>'
      + '<tr data-detail hidden><td colspan="5">de a</td></tr>'
      + '</tbody></table>';
    document.querySelector('.page').appendChild(div);
  })()`);
  await page.waitFor("document.querySelector('table[data-table=t-detalle]').dataset.tableReady === '1'");
  const order = "[...document.querySelector('table[data-table=t-detalle] tbody').rows].map((r) => r.cells[0].textContent.trim())";
  const hidden = "[...document.querySelectorAll('table[data-table=t-detalle] tr[data-detail]')].map((r) => r.hidden)";
  await page.evaluate("document.querySelector('table[data-table=t-detalle] th .sort-btn').click()");
  assert.deepEqual(await page.evaluate(order), ["a", "de a", "b", "de b", "más de b"]);
  // La segunda fila (b) tiene dos: se abren las dos
  await page.evaluate("document.querySelectorAll('table[data-table=t-detalle] [data-detail-toggle]')[1].click()");
  assert.deepEqual(await page.evaluate(hidden), [true, false, false]);
  assert.equal(await page.evaluate("document.querySelectorAll('table[data-table=t-detalle] [data-detail-toggle]')[1].getAttribute('aria-expanded')"), "true");
  // Todas: con alguna cerrada, las abre; luego las cierra
  const all = "document.querySelector('table[data-table=t-detalle] .table-details')";
  assert.equal(await page.evaluate(`${all}.title`), "Desplegar todo");
  await page.evaluate(`${all}.click()`);
  assert.deepEqual(await page.evaluate(hidden), [false, false, false]);
  assert.equal(await page.evaluate(`${all}.title`), "Plegar todo");
  await page.evaluate(`${all}.click()`);
  assert.deepEqual(await page.evaluate(hidden), [true, true, true]);
  await page.evaluate("document.getElementById('t-detalle-box').remove()");
  noErrors(page);
});
test("tablas data-resize: los anchos guardados de una tabla en una pestaña cerrada se ponen al abrirla", async () => {
  await page.go(`${BASE}/admin`);
  await page.evaluate("SW.store('sw.table.cols:t-anchos:widths', JSON.stringify({ 1: 260 }))");
  await page.evaluate(`(() => {
    const div = document.createElement('div');
    div.id = 't-anchos-box';
    div.hidden = true;                                  // como una pestaña cerrada: mide 0
    div.innerHTML = '<table class="files" data-table="t-anchos" data-resize><thead><tr><th>Uno</th><th>Dos</th><th>Tres</th></tr></thead>'
      + '<tbody><tr><td>a</td><td>b</td><td>c</td></tr></tbody></table>';
    document.querySelector('.page').appendChild(div);
  })()`);
  await page.waitFor("document.querySelector('table[data-table=t-anchos]').dataset.tableReady === '1'");
  await page.evaluate("document.getElementById('t-anchos-box').hidden = false");
  await page.waitFor("Math.round(document.querySelector('table[data-table=t-anchos] th:nth-child(2)').getBoundingClientRect().width) === 260");
  await page.evaluate("SW.store('sw.table.cols:t-anchos:widths', null); document.getElementById('t-anchos-box').remove()");
  noErrors(page);
});
test("tablas data-resize con th[data-fill]: caben sin desplazarse, la elástica cede y las acciones se quedan a la vista", async () => {
  await page.go(`${BASE}/admin`);
  await page.evaluate("SW.store('sw.table.cols:t-cabe:widths', null)");
  await page.evaluate(`(() => {
    const div = document.createElement('div');
    div.id = 't-cabe-box';
    div.innerHTML = '<div class="table-scroll"><table class="files" data-table="t-cabe" data-resize><thead><tr>'
      + '<th>Persona</th><th data-fill>Archivo</th><th>Carpeta muy larga de verdad</th><th>Tipo de enlace</th><th>Estado</th><th>Creado</th>'
      + '<th><span class="sr-only">Acciones</span></th></tr></thead><tbody><tr><td>Ana García</td>'
      + '<td>un-nombre-de-archivo-larguisimo-que-no-cabe-de-ninguna-manera-en-la-columna.txt</td>'
      + '<td>compartido:/Proyectos/Clientes/2026/Diciembre</td><td>Ver y descargar · con contraseña</td><td>Activo</td>'
      + '<td>20/12/26, 17:54</td><td><button class="link-btn">Revocar</button></td></tr></tbody></table></div>';
    div.querySelector('.table-scroll').style.width = '620px';   // estrecha (con style= en el HTML, la CSP lo rechaza)
    document.querySelector('.page').appendChild(div);
  })()`);
  await page.waitFor("document.querySelector('table[data-table=t-cabe]').classList.contains('is-sized')");
  const box = await page.evaluate(`(() => {
    const scroll = document.querySelector('#t-cabe-box .table-scroll');
    const table = scroll.querySelector('table');
    const end = table.tHead.rows[0].cells[6];
    return { overflow: scroll.scrollWidth - scroll.clientWidth, sticky: getComputedStyle(end).position,
             debug: JSON.stringify({ sw: scroll.scrollWidth, cw: scroll.clientWidth, tw: table.offsetWidth, min: table.style.minWidth,
                                     ths: [...table.tHead.rows[0].cells].map((th) => th.style.width + '/' + Math.round(th.getBoundingClientRect().width)) }),
             grips: [...table.tHead.rows[0].cells].map((th) => !!th.querySelector('.col-resize')) };
  })()`);
  assert.equal(box.overflow, 0, "sin barra horizontal: " + box.debug);
  assert.equal(box.sticky, "sticky", "las acciones, pegadas a la derecha");
  assert.deepEqual(box.grips, [true, false, true, true, true, true, false], "ni la elástica ni las acciones tienen borde");
  // Más estrecha de lo que cabe: se desplaza, pero las acciones siguen pegadas al borde derecho (no se salen)
  await page.evaluate("document.querySelector('#t-cabe-box .table-scroll').style.width = '360px'");
  await page.waitFor(`(() => {
    const scroll = document.querySelector('#t-cabe-box .table-scroll');
    const cell = scroll.querySelector('tbody tr').lastElementChild;
    return scroll.scrollWidth > scroll.clientWidth && Math.abs(cell.getBoundingClientRect().right - scroll.getBoundingClientRect().right) <= 2;
  })()`);
  await page.evaluate("document.getElementById('t-cabe-box').remove()");
  noErrors(page);
});
test("tablas is-sticky-head: la cabecera se queda arriba al bajar; en una caja estrecha, desplazamiento a lo ancho", async () => {
  await page.go(`${BASE}/admin`);
  await page.evaluate("SW.store('sw.table.cols:t-fija:widths', null)");
  await page.evaluate(`(() => {
    const div = document.createElement('div');
    div.id = 't-fija-box';
    let rows = '';
    for (let i = 0; i < 80; i++) rows += '<tr><td>Ana</td><td>archivo-' + i + '.txt</td><td>home:/Docs</td><td>Activo</td><td><button class="link-btn">Revocar</button></td></tr>';
    div.innerHTML = '<div class="table-fit"><table class="files is-sticky-head" data-table="t-fija" data-resize><thead><tr>'
      + '<th>Persona</th><th data-fill>Archivo</th><th>Carpeta</th><th>Estado</th><th><span class="sr-only">Acciones</span></th></tr></thead>'
      + '<tbody>' + rows + '</tbody></table></div>';
    document.querySelector('.page').appendChild(div);
  })()`);
  await page.waitFor("document.querySelector('table[data-table=t-fija]').classList.contains('is-sized')");
  await page.evaluate("document.querySelector('table[data-table=t-fija]').tBodies[0].rows[40].scrollIntoView({block: 'center'})");
  const at = await page.evaluate(`(() => {
    const table = document.querySelector('table[data-table=t-fija]');
    const head = table.tHead.rows[0].cells[1].getBoundingClientRect();
    return { table: table.getBoundingClientRect().top, head: head.top, row: table.tBodies[0].rows[40].getBoundingClientRect().top,
             wide: table.parentElement.classList.contains('is-wide') };
  })()`);
  assert.equal(at.wide, false, "cabe: sin caja que se desplace a lo ancho");
  assert.ok(at.table < -100, "la página ha bajado más allá del principio de la tabla: " + JSON.stringify(at));
  assert.ok(at.head >= -1 && at.head < at.row, "la cabecera, arriba a la vista: " + JSON.stringify(at));
  // Más estrecha de lo que cabe: la caja se desplaza a lo ancho
  await page.evaluate("document.querySelector('#t-fija-box .table-fit').style.width = '260px'");
  await page.waitFor(`(() => {
    const box = document.querySelector('#t-fija-box .table-fit');
    return box.classList.contains('is-wide') && box.scrollWidth > box.clientWidth;
  })()`);
  await page.evaluate("document.getElementById('t-fija-box').remove()");
  noErrors(page);
});
test("tablas: un texto que no cabe ([data-clip]) se corta con «…», que lo enseña entero; uno que cabe, sin botón", async () => {
  await page.go(`${BASE}/admin`);
  await page.evaluate(`(() => {
    const div = document.createElement('div');
    div.id = 't-clip-box';
    div.innerHTML = '<p><strong data-clip>corto</strong></p><p><strong data-clip>un-nombre-de-archivo-larguisimo-que-no-cabe-de-ninguna-manera.txt</strong></p>';
    div.style.width = '200px';
    document.querySelector('.page').appendChild(div);
  })()`);
  await page.waitFor("document.querySelectorAll('#t-clip-box .clip-more').length === 2");
  const state = "[...document.querySelectorAll('#t-clip-box [data-clip]')].map((c) => [c.querySelector('.clip-more').hidden, c.classList.contains('is-open'), Math.round(c.getBoundingClientRect().height)])";
  const before = await page.evaluate(state);
  assert.equal(before[0][0], true, "el que cabe, sin «…»");
  assert.equal(before[1][0], false, "el que no cabe, con «…»");
  await page.evaluate("document.querySelectorAll('#t-clip-box .clip-more')[1].click()");
  const after = await page.evaluate(state);
  assert.equal(after[1][1], true, "abierto");
  assert.ok(after[1][2] > before[1][2], "entero, en varias líneas: " + JSON.stringify([before, after]));
  assert.equal(await page.evaluate("document.querySelectorAll('#t-clip-box .clip-more')[1].getAttribute('aria-label')"), "Ver menos");
  await page.evaluate("document.getElementById('t-clip-box').remove()");
  noErrors(page);
});
test("resumen: se pone al día solo, sin volver a montar la página, y posponer un aviso no la recarga", async () => {
  await page.go(`${BASE}/admin/?view=zones`);
  await page.waitFor("!!document.querySelector('#ov-recent .ov-event')");
  await page.evaluate("document.querySelector('.app-main').swMark = document.getElementById('ov-zones').swMark = 'misma'");
  await page.evaluate("window.__recent = document.getElementById('ov-recent').textContent");
  await page.evaluate(`fetch('/profile/tokens', { method: 'POST', credentials: 'same-origin', redirect: 'manual',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ _csrf: SW.csrf, label: 'desde-el-resumen', scope: 'read', days: '30' }) }).then(() => { SW.live.ask(); })`);
  await page.waitFor("((now) => now !== window.__recent && /token de API/.test(now))(document.getElementById('ov-recent').textContent)");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark + document.getElementById('ov-zones').swMark"), "mismamisma");
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false, "sin aviso");

  await page.go(`${BASE}/admin/?view=pending`);
  await page.waitFor("!!document.querySelector('.ov-snooze')");
  const key = await page.evaluate("document.querySelector('.ov-item:has(.ov-snooze)').dataset.key");
  await page.evaluate("document.querySelector('.app-main').swMark = 'misma'");
  await page.evaluate("document.querySelector('.ov-snooze button').click()");
  await page.waitFor(`!!document.querySelector('.ov-snoozed[data-key="${key}"]') && !document.querySelector('.ov-item[data-key="${key}"]')`);
  await page.evaluate(`document.querySelector('.ov-snoozed[data-key="${key}"] button').click()`);
  await page.waitFor(`!document.querySelector('.ov-snoozed[data-key="${key}"]') && !!document.querySelector('.ov-item[data-key="${key}"]')`);
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "misma", "la página no se recarga");
  noErrors(page);
});
test("resumen: Tendencias y Espacio cambian de vista y de cifra sin recargar, y se recuerda", async () => {
  await page.go(`${BASE}/admin/?view=trends&layout=one&measure=uploads`);
  await page.evaluate("document.querySelector('.app-main').swMark = 'misma'");
  await page.evaluate("document.querySelector('.ov-figure[href*=\"measure=downloads\"]').click()");
  await page.waitFor("!!document.querySelector('.ov-figure.is-active[href*=\"measure=downloads\"]') && document.querySelectorAll('.ov-chart-plot .chart-col').length === 7");
  await page.evaluate("document.querySelector('#ov-view .is-views a[href*=\"layout=each\"]').click()");
  await page.waitFor("!!document.getElementById('tr-failed') && !document.getElementById('tr-chart')");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "misma", "la página no se recarga");
  await page.go(`${BASE}/admin/?view=space&layout=list`);
  await page.evaluate("document.querySelector('#ov-view .is-views a[href*=\"layout=usage\"]').click()");
  await page.waitFor("!!document.getElementById('space-parts')");
  await page.go(`${BASE}/admin/?view=trends`);
  assert.equal(await page.evaluate("!!document.getElementById('tr-failed')"), true, "cada una recuerda la suya");
  noErrors(page);
});
