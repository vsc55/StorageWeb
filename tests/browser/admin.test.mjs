// Tests en un navegador de verdad: la administración (buscador Ctrl+K y la barra de guardar de los ajustes). Lo
// lanza tests/integration/test_browser.py contra un servidor real (STORAGEWEB_TEST_URL).
import assert from "node:assert/strict";
import { after, before, test } from "node:test";

import { noErrors, openBrowser } from "./common.mjs";

const BASE = process.env.STORAGEWEB_TEST_URL;
const PASSWORD = process.env.STORAGEWEB_TEST_PASSWORD;
// La clave del Entra ID del servidor de prueba: oidc-<su uid> (tests/sso_helpers.ENTRA_KEY; el uid, P("entraid"))
const ENTRA = "oidc-98f9234c-db8d-56f2-8be4-35ff3ee1ce9c";
let page;

before(async () => {
  page = await openBrowser();
  await page.login(BASE, "root", PASSWORD);
});
after(async () => { await page?.close(); });

test("Ctrl+K abre el buscador de la administración y encuentra ajustes", async () => {
  await page.go(`${BASE}/admin/`);
  await page.press("k", { ctrl: true });
  await page.waitFor("document.getElementById('admin-search').open");
  await page.evaluate(`(() => { const i = document.querySelector('#admin-search input');
                               i.value = 'cuota'; i.dispatchEvent(new Event('input')); })()`);
  await page.waitFor("document.querySelectorAll('#admin-search-results a').length > 0");
  noErrors(page);
});

test("cambiar un ajuste marca el campo y despierta la barra de guardar", async () => {
  await page.go(`${BASE}/admin/settings/appearance`);
  assert.ok(await page.evaluate("document.querySelector('[data-save-bar]').classList.contains('is-idle')"));
  await page.evaluate(`(() => { const i = document.querySelector('input[name=page_size]');
                               i.value = '300'; i.dispatchEvent(new Event('input', {bubbles: true}));
                               i.dispatchEvent(new Event('change', {bubbles: true})); })()`);
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  assert.ok(await page.evaluate("!!document.querySelector('.is-dirty')"));
  noErrors(page);
});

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
    document.querySelector('input[name=user]').value = 'a medias';
    window.__oldBody = document.querySelector('table[data-table=audit] tbody');
  })()`);
  await page.evaluate("document.querySelector('#audit-tools [data-reload=rows]').click()");
  await page.waitFor("document.querySelector('table[data-table=audit] tbody') !== window.__oldBody && !document.querySelector('#audit-tools [data-reload].is-busy')");
  assert.equal(await page.evaluate("document.querySelector('.app-main').swMark"), "antes", "la página es la misma");
  assert.equal(await page.evaluate("document.querySelector('input[name=user]').value"), "a medias", "el filtro se queda");
  assert.ok(await page.evaluate("!!document.querySelector('#audit-tools .table-columns')"), "Columnas sigue en su sitio");
  // Las filas nuevas abren su modal (escuchas delegadas)
  await page.evaluate("document.querySelector('tr.audit-row').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .audit-fields')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  noErrors(page);
});

test("auditoría: el borde de una cabecera se arrastra (lo que gana sale de Detalle) y el doble clic la ajusta", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.evaluate("SW.store('sw-cols:audit:widths', null)");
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
  assert.ok(await page.evaluate("!!SW.store('sw-cols:audit:widths')"), "recordado");
  // Doble clic: el ancho justo para lo más largo (sin nowrap que lo recorte: como al principio, a 1-2 px)
  await page.send("Input.dispatchMouseEvent", { type: "mousePressed", x: grip.x + 80, y: grip.y, button: "left", clickCount: 2 });
  await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: grip.x + 80, y: grip.y, button: "left", clickCount: 2 });
  await page.waitFor(`Math.abs(${widths}[0] - ${before[0]}) <= 3`);
  await page.evaluate("SW.store('sw-cols:audit:widths', null)");
  noErrors(page);
});

test("auditoría: los filtros se aplican solos (buscar con una pausa, «Qué» al cerrarlo, «Quién» al elegir)", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('form[data-audit-filters]')");
  // Buscar: al dejar de escribir; la página nueva deja el foco en el campo
  await page.evaluate(`(() => { const q = document.querySelector('input[name=q]'); q.focus(); q.value = 'login';
                                 q.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("new URLSearchParams(location.search).get('q') === 'login' && document.activeElement && document.activeElement.name === 'q'");
  // «Qué»: marcar no recarga; al cerrar el desplegable, sí
  await page.evaluate("document.querySelector('[data-audit-topics]').open = true");
  await page.evaluate("document.querySelector('[data-audit-topics] input[value=signin]').click()");
  await page.evaluate("new Promise((r) => setTimeout(r, 300))");
  assert.equal(await page.evaluate("new URLSearchParams(location.search).get('t')"), null, "marcar no aplica todavía");
  await page.evaluate("document.querySelector('[data-audit-topics]').open = false");
  await page.waitFor("new URLSearchParams(location.search).get('t') === 'signin'");
  // «Quién»: escribir busca personas; elegir una aplica el filtro por su cuenta
  await page.evaluate(`(() => { const w = document.querySelector('input[data-audit-who]'); w.focus(); w.value = 'st';
                                 w.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("!!document.querySelector('.combo-menu:not([hidden]) .combo-opt')");
  await page.evaluate("document.querySelector('.combo-menu:not([hidden]) .combo-opt[id]').click()");
  await page.waitFor("new URLSearchParams(location.search).get('user') === 'system'");
  // Sin moverse: lo que filtra cambia solo el registro (data-soft-parts), la página sigue donde estaba
  await page.evaluate("window.scrollTo(0, 120)");
  const y = await page.evaluate("Math.round(window.scrollY)");
  await page.evaluate("[...document.querySelectorAll('#audit-log nav.segmented a')].find((a) => a.textContent.trim() === 'Aviso +').click()");
  await page.waitFor("new URLSearchParams(location.search).get('level') === 'warning'");
  assert.ok(Math.abs(await page.evaluate("Math.round(window.scrollY)") - y) <= 2, "la página no se mueve al filtrar");
  await page.evaluate("sessionStorage.removeItem('sw-audit-focus')");
  noErrors(page);
});

test("auditoría: recargar (o ponerse al día) con #audit-log en la dirección no mueve la página", async () => {
  await page.go(`${BASE}/admin/settings/audit?level=#audit-log`);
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

test("auditoría: el Resumen se trae al abrir su pestaña y el formato del SIEM cambia el ejemplo", async () => {
  await page.go(`${BASE}/admin/settings/audit`);
  await page.waitFor("!!document.querySelector('.js-tabs .tabs .tab')");
  await page.evaluate("window.__same = true");
  assert.ok(await page.evaluate("!!document.querySelector('#audit-summary[data-tab-load]')"), "sin abrirla, no se calcula");
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === 'Resumen').click()");
  await page.waitFor("!!document.querySelector('#audit-summary .audit-grid') && !document.querySelector('[data-tab-load]')");
  assert.equal(await page.evaluate("window.__same"), true, "sin recargar la página");
  // Ajustes → Niveles: subir «Se guarda» a Aviso tacha Información en «Lo ve cada persona» y en el «Desde» del SIEM
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.dataset.label === 'Ajustes').click()");
  const stored = await page.evaluate("document.querySelector('input[name=audit_min_level]:checked').value");
  await page.evaluate("document.querySelector('input[name=audit_min_level][value=warning]').click()");
  const struck = (name) => `document.querySelector('input[name=${name}][value=info]').closest('.segment').classList.contains('is-unstored')`;
  await page.waitFor(`${struck("audit_own_activity_level")} && ${struck("audit_forward_min_level")}`);
  assert.equal(await page.evaluate("document.querySelectorAll('[data-level-bar=audit_min_level] i.on').length"), 3, "la barra, desde Aviso");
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

test("ficha de usuario: la barra de guardar sale al cambiar algo y se va al descartar", async () => {
  await page.go(`${BASE}/admin/users`);
  const href = await page.evaluate("document.querySelector('.user-actions a.btn-icon')?.getAttribute('href')");
  assert.ok(href, "hay un enlace a una ficha");
  await page.go(`${BASE}${href}`);
  const bar = "document.querySelector('[data-record-save=\"user-form\"]')";
  assert.ok(await page.evaluate(`${bar}.classList.contains('is-idle')`), "sin cambios, sin barra");
  await page.evaluate(`(() => { const s = document.querySelector('select[name=role][form=user-form]');
    s.value = s.value === 'admin' ? 'user' : 'admin'; s.dispatchEvent(new Event('change', {bubbles: true})); })()`);
  await page.waitFor(`!${bar}.classList.contains('is-idle')`);
  await page.evaluate(`${bar}.querySelector('button[type=reset]').click()`);
  await page.waitFor(`${bar}.classList.contains('is-idle')`);
  await page.evaluate(`(() => { const i = document.querySelector('input[name=display_name]');
    i.value = 'Nombre desde el navegador'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor(`!${bar}.classList.contains('is-idle')`);
  await page.evaluate("window.__misma = 1");
  await page.evaluate(`${bar}.querySelector('button[type=submit]').click()`);
  await page.waitFor(`!!document.querySelector('.toast') && ${bar}.classList.contains('is-idle')`);
  assert.equal(await page.evaluate("document.querySelector('input[name=display_name]').value"), "Nombre desde el navegador");
  assert.equal(await page.evaluate("window.__misma"), 1, "guardar: sin recargar la web");
  noErrors(page);
});

test("vista previa: las extensiones son etiquetas; añadir una avisa y Descartar la quita", async () => {
  // Sin borradores de los tests de antes: con ellos, Descartar pregunta primero (descarta los de todas las páginas)
  await page.go(`${BASE}/admin/settings/preview`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/preview`);
  await page.waitFor("document.querySelectorAll('.tags .tag').length > 5");
  const hasZzz = "[...document.querySelectorAll('.tags .tag')].some((t) => t.firstChild.textContent === 'zzz')";
  await page.evaluate(`(() => { const i = document.querySelector('.tags-input'); i.value = 'zzz';
                               i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); })()`);
  await page.waitFor(hasZzz);
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  // Descartar (forms.js) vuelve el campo a lo de antes y las etiquetas se repintan (swRenderTags de tag-list.js)
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`!(${hasZzz})`);
  await page.waitFor("document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  noErrors(page);
});

test("mapeo de roles de Entra ID: la × de una fila se deshace con Descartar", async () => {
  // (Sin «Restablecer» por campo: el Entra ID es un elemento de la lista de proveedores OAuth2 / OIDC, un solo ajuste)
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/auth`);
  // Las filas que se ven (texto=rol), sin las ocultas por quitarlas
  const rows = `[...document.querySelectorAll('#mapping-table-${ENTRA} tr')].filter((r) => !r.hidden)
                  .map((r) => r.querySelector('input').value + '=' + r.querySelector('select').value).join('|')`;
  const saved = await page.evaluate(rows);
  assert.equal(saved, "storageweb.admin=admin|lectores=user");     // sin una fila vacía al final: «Añadir mapeo»
  const idle = "document.querySelector('[data-save-bar]').classList.contains('is-idle')";
  const discard = "document.querySelector('[data-save-bar] button[type=reset]').click()";
  // La × de una fila: la quita; Descartar devuelve las de antes
  await page.evaluate(`document.querySelector('#mapping-table-${ENTRA} .js-remove-row').click()`);
  await page.waitFor(`!(${rows}).includes('storageweb.admin')`);
  await page.waitFor(`!${idle}`);
  await page.evaluate(discard);
  await page.waitFor(`(${rows}) === ${JSON.stringify(saved)}`);
  await page.waitFor(idle);
  noErrors(page);
});

test("Inicio de sesión: guardar no recarga la web aunque dentro haya un campo de archivo de otro formulario", async () => {
  // Como «Subir los metadatos» de un proveedor SAML: un <input type=file form="…"> dentro del formulario de ajustes
  // pero de otro formulario. softnav solo deja al navegador los envíos con un archivo suyo (form.elements)
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate(`(() => {
    const form = document.querySelector('#mapping-table-${ENTRA}').closest('form');
    const file = document.createElement('input');
    file.type = 'file'; file.setAttribute('form', 'otro-formulario'); file.hidden = true;
    form.appendChild(file);
    window.__misma = 1;
    form.requestSubmit();
  })()`);
  await page.waitFor("!!document.querySelector('.toast')");
  assert.equal(await page.evaluate("window.__misma"), 1, "guardar: sin recargar la web");
  noErrors(page);
});

test("Formas de entrar: pestañas agrupadas y el interruptor de cada fila es el de su pestaña (Descartar lo devuelve)", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/auth`);
  // El grupo «Formas de entrar» en las pestañas, con «Todas» y las de cada forma debajo
  assert.ok(await page.evaluate("[...document.querySelectorAll('.js-tabs > .tabs > .tabs-group')].some((g) => g.textContent === 'Formas de entrar')"));
  await page.evaluate("[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent === 'Todas').click()");
  const mirror = "document.querySelector('.signin-methods input[data-mirror=\"local_enabled\"]')";
  const real = "document.querySelector('input[name=\"local_enabled\"]')";
  const idle = "document.querySelector('[data-save-bar]').classList.contains('is-idle')";
  await page.waitFor(`${mirror} && ${mirror}.offsetParent !== null`);
  assert.equal(await page.evaluate(`${mirror}.checked === ${real}.checked`), true);
  const was = await page.evaluate(`${real}.checked`);
  await page.evaluate(`${mirror}.click()`);
  await page.waitFor(`${real}.checked === ${!was} && !${idle}`);
  // Descartar: el de la pestaña vuelve, y el de la fila con él
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`${real}.checked === ${was} && ${mirror}.checked === ${was} && ${idle}`);
  // El orden: Alt+↓ en el asa de «Local» la baja en su grupo y escribe el orden en el campo oculto; Descartar lo
  // devuelve y las filas vuelven a su sitio
  const order = "[...document.querySelectorAll('.signin-methods tbody tr[data-key]')].map((r) => r.dataset.key).join(',')";
  const field = "document.querySelector('input[name=\"login_order\"]').value";
  const before = await page.evaluate(order);
  assert.equal(await page.evaluate(field), "");
  await page.evaluate(`(() => { const g = document.querySelector('.signin-methods tr[data-key="local"] [data-grip]'); g.focus();
    g.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', altKey: true, bubbles: true, cancelable: true })); })()`);
  await page.waitFor(`(${order}) !== ${JSON.stringify(before)} && (${field}) === (${order}) && !${idle}`);
  assert.equal(await page.evaluate("document.activeElement.closest('tr').dataset.key"), "local");   // el foco, con ella
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`(${order}) === ${JSON.stringify(before)} && (${field}) === '' && ${idle}`);
  noErrors(page);
});

test("LDAP / AD: la plantilla pone sus ejemplos y su cifrado; «Probar conexión» sin datos avisa sin recargar", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate(`[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'LDAP / AD').click()`);
  await page.evaluate("document.querySelector('input[name=preset][value=openldap]').click()");
  await page.waitFor("document.querySelector('[data-ldap-security]').value === 'starttls'"
    + " && document.querySelector('[data-ldap-server]').placeholder === 'ldap.example.com'");
  await page.evaluate("document.querySelector('input[name=preset][value=ad]').click()");
  await page.waitFor("document.querySelector('[data-ldap-security]').value === 'ldaps'"
    + " && document.querySelector('[data-ldap-base]').placeholder === 'DC=contoso,DC=local'");
  await page.evaluate("window.__misma = 1; document.querySelector('[data-ldap-check]').click()");
  await page.waitFor("!!document.querySelector('.toast')");          // «Escribe antes el servidor y el DN base»
  assert.equal(await page.evaluate("window.__misma"), 1);
  noErrors(page);
});

test("el lápiz junto al nombre de un proveedor abre Avanzado con su nombre listo para escribir", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate(`[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.includes('Entra ID')).click()`);
  await page.evaluate(`document.querySelector('[data-rename-field="${ENTRA}_label"]').click()`);
  await page.waitFor(`document.activeElement?.name === "${ENTRA}_label"`);
  noErrors(page);
});

test("Probar SSO: el botón «Probar» de un proveedor abre Probar → SSO con él elegido", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  // Su pestaña (la de su proveedor) y, en su cabecera, «Probar»
  await page.evaluate(`[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.includes('Entra ID')).click()`);
  await page.evaluate(`document.querySelector('[data-test-sso="${ENTRA}"]').click()`);
  await page.waitFor("document.querySelector('.js-tabs > .tabs .tab.active')?.textContent.trim() === 'Probar'"
    + " && document.querySelector('.signin-tests > .tabs .tab.active')?.dataset.label === 'Un proveedor (SSO)'"
    + ` && document.querySelector('[data-test-sso-select]').value === '${ENTRA}'`);
  noErrors(page);
});

test("Probar una cuenta: el enlace de cada forma la abre con ella; el resultado, sin recargar, y el de antes debajo", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  // El enlace de la cabecera de Local (provider_head): abre la pestaña con «Local» elegido
  await page.evaluate("[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.startsWith('Local')).click()");
  await page.evaluate("document.querySelector('[data-test-method=\"local\"]').click()");
  // La pestaña «Probar» y, dentro, «Cuenta» (la otra es «SSO»)
  await page.waitFor("document.querySelector('.js-tabs > .tabs .tab.active')?.textContent.trim() === 'Probar'"
    + " && document.querySelector('.signin-tests > .tabs .tab.active')?.dataset.label === 'Una cuenta'"
    + " && document.querySelector('[data-test-method-select]').value === 'local'");
  const test = (user, password) => page.evaluate(`(() => {
    document.querySelector('[data-test-user]').value = ${JSON.stringify(user)};
    document.querySelector('[data-test-password]').value = ${JSON.stringify(password)};
    document.querySelector('[data-test-run]').click(); })()`);
  const url = await page.evaluate("location.pathname");
  await test("root", PASSWORD);
  await page.waitFor("document.querySelector('[data-test-now] .signin-test-result.is-ok')");
  assert.ok(await page.evaluate("document.querySelector('[data-test-now]').textContent.includes('root entraría')"));
  assert.equal(await page.evaluate("document.querySelector('[data-test-password]').value"), "");   // no se queda
  // Otra: la nueva arriba, la de antes debajo con su título
  await test("nadie-con-este-nombre", "x");
  await page.waitFor("document.querySelector('[data-test-now] .signin-test-result.is-bad')"
    + " && document.querySelector('[data-test-before] .signin-test-result.is-ok')"
    + " && !document.querySelector('[data-test-before-title]').hidden");
  assert.equal(await page.evaluate("location.pathname"), url);                               // sin recargar
  // La de antes baja plegada (solo su franja); pulsarla la despliega
  const before = "document.querySelector('[data-test-before] .signin-test-result')";
  assert.ok(await page.evaluate(`${before}.classList.contains('is-folded')`));
  await page.evaluate(`${before}.querySelector('[data-result-fold]').click()`);
  await page.waitFor(`!${before}.classList.contains('is-folded')`);
  // Sus pestañas: Grupos enseña su panel y esconde el Resumen
  await page.evaluate(`${before}.querySelector('[data-result-tab="1"]').click()`);
  await page.waitFor(`!${before}.querySelector('[data-result-panel="1"]').hidden`
    + ` && ${before}.querySelector('[data-result-panel="0"]').hidden`);
  noErrors(page);
});

test("Entra ID: grupos y App Roles en una sola tabla, con «Puede entrar» y «Rol», que rellena los dos ajustes", async () => {
  const SIS = "11111111-1111-1111-1111-111111111111";
  await page.go(`${BASE}/admin/settings/auth`);
  // La pestaña lateral «Entra ID» y, dentro, «Usuarios y roles» (el foco no llega a un campo oculto)
  await page.evaluate(`(() => {
    [...document.querySelectorAll('.tabs .tab')].find((b) => b.textContent.trim().startsWith('Entra ID')).click();
    [...document.querySelectorAll('.entra-page .tabs .tab')].find((b) => /Usuarios/.test(b.textContent)).click();
  })()`);
  const finder = `[data-group-roles=group-picker-config-${ENTRA}] .gp-adder input`;
  const type = (text) => page.evaluate(`(() => { const i = document.querySelector('${finder}');
    i.focus(); i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  const enter = () => page.evaluate(`document.querySelector('${finder}').dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))`);
  const menu = `[...document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRA}] .gp-adder .combo-menu:not([hidden]) .combo-opt')].map((o) => o.textContent).join('|')`;
  // Cada fila: nombre=puede entrar/rol (los campos de verdad: los grupos permitidos y el mapeo)
  const rows = `[...document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRA}] .gp-table tbody tr[data-key]')].map((r) => r.querySelector('b').textContent + '='
                  + (r.querySelector('input[type=checkbox]').checked ? 'entra' : '-') + '/' + r.querySelector('select').value).join('|')`;
  const source = `document.querySelector('input[name=${ENTRA}_allowed_groups]').value`;
  const mapping = `[...document.querySelectorAll('#mapping-table-${ENTRA} tr')].filter((r) => !r.hidden)
                     .map((r) => r.querySelector('input').value + '=' + r.querySelector('select').value).join('|')`;
  const idle = "document.querySelector('[data-save-bar]').classList.contains('is-idle')";
  const discard = "document.querySelector('[data-save-bar] button[type=reset]').click()";
  const set = (key, what, value) => page.evaluate(`(() => {
    const el = document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-table tr[data-key="${key.toLowerCase()}"] ${what}');
    if (el.type === 'checkbox') el.checked = ${JSON.stringify(value)}; else el.value = ${JSON.stringify(value)};
    el.dispatchEvent(new Event('change', { bubbles: true })); })()`);

  const modeOf = `document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-mode .segment.active').getAttribute('data-mode')`;
  const column = `getComputedStyle(document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-table thead th:nth-child(3)')).display !== 'none'`;
  const warned = `!document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-unfinished').hidden`;
  // Lo guardado: el mapeo, sin grupos permitidos: «Quién puede entrar» = cualquiera, y la columna no se ve
  await page.waitFor(`(${rows}) === 'storageweb.admin=-/admin|lectores=-/user'`);
  assert.equal(await page.evaluate(modeOf), "any");
  assert.equal(await page.evaluate(column), false);
  assert.match(await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-note-line').textContent`), /Entra cualquier usuario/);
  // Sin escribir, los App Roles: los de StorageWeb y los que tiene la aplicación
  await type("");
  await page.waitFor(`(${menu}).includes('Auditores') && (${menu}).includes('StorageWeb.None')`);
  // Un grupo por su nombre: entrando cualquiera, no lo cambia; queda «sin efecto» hasta que tenga un rol
  await type("Sis");
  await page.waitFor(`(${menu}).includes('Sistemas')`);
  assert.ok((await page.evaluate(menu)).includes("Grupo de seguridad"));
  await enter();
  await page.waitFor(`(${rows}).endsWith('|Sistemas=-/')`);
  assert.ok(await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-table tr[data-key="${SIS}"]').classList.contains('is-pending')`));
  assert.equal(await page.evaluate(source), "");
  await page.evaluate(`document.querySelector('${finder}').blur()`);
  // «Solo los marcados» sin ninguno marcado: aparece la columna, avisa y no deja guardar (vacío sería «cualquiera»)
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-mode .segment[data-mode=only]').click()`);
  await page.waitFor(`${column} && ${warned}`);
  await page.evaluate("window.__stay = true; document.querySelector('[data-save-bar] button[type=submit]').click()");
  await page.waitFor("document.querySelector('.toast-error')");
  assert.ok(await page.evaluate("window.__stay === true && document.activeElement.getAttribute('data-mode') === 'only'"));
  // «Puede entrar»: va a los grupos permitidos (su Object ID), el aviso se va y la nota lo dice
  await set(SIS, "input[type=checkbox]", true);
  await page.waitFor(`${source} === '${SIS}' && !(${warned})`);
  await page.waitFor(`!${idle}`);
  assert.match(await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-note-line').textContent`), /Solo entran/);
  // Volver a «cualquiera» vacía la lista; y otra vez a «solo los marcados» recupera los que había
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-mode .segment[data-mode=any]').click()`);
  await page.waitFor(`${source} === '' && !(${column})`);
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-mode .segment[data-mode=only]').click()`);
  await page.waitFor(`${source} === '${SIS}'`);
  // «Rol»: una fila nueva en el mapeo; «sin rol propio» la quita
  await set(SIS, "select", "admin");
  await page.waitFor(`(${mapping}) === 'storageweb.admin=admin|lectores=user|${SIS}=admin'`);
  await set("lectores", "select", "");
  await page.waitFor(`(${mapping}) === 'storageweb.admin=admin|${SIS}=admin'`);
  // La fila no salta de sitio al cambiarla, y las cambiadas se marcan
  assert.equal(await page.evaluate(rows), "storageweb.admin=-/admin|lectores=-/|Sistemas=entra/admin");
  assert.equal(await page.evaluate(`[...document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRA}] .gp-table tr.is-changed')].length`), 2);
  // Lo que ya está sale marcado en el buscador y no se elige otra vez (primero, que el desplegable tenga el grupo:
  // la búsqueda llega 250 ms después de escribir; si falla, el error dice qué había)
  await type("Sis");
  const menuState = `JSON.stringify({ menu: ${menu}, hidden: document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-adder .combo-menu').hidden,
    done: document.querySelectorAll('[data-group-roles=group-picker-config-${ENTRA}] .gp-adder .combo-opt.is-done').length, value: document.querySelector('${finder}').value,
    focus: document.activeElement === document.querySelector('${finder}') })`;
  try {
    await page.waitFor(`(${menu}).includes('Sistemas')`, 10000);
    await page.waitFor(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-adder .combo-menu:not([hidden]) .combo-opt.is-done')`, 10000);
  } catch (error) {
    throw new Error(`${error.message}\n  desplegable: ${await page.evaluate(menuState)}`);
  }
  // La ventana pierde el foco (Alt+Tab; en el CI de macOS, sin avisar): el campo lo conserva y el desplegable no se
  // cierra. Solo se cierra si el foco se va a otro sitio de la página (abajo, blur())
  await page.evaluate(`document.querySelector('${finder}').dispatchEvent(new FocusEvent('blur'))`);
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.ok(await page.evaluate(`!document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-adder .combo-menu').hidden`), "sigue abierto");
  await page.evaluate(`document.querySelector('${finder}').blur()`);
  // La × quita la fila de los dos ajustes
  await page.evaluate(`document.querySelector('[data-group-roles=group-picker-config-${ENTRA}] .gp-table tr[data-key="${SIS}"] [data-col=remove]').click()`);
  await page.waitFor(`${source} === '' && (${mapping}) === 'storageweb.admin=admin'`);
  // Descartar: todo como estaba
  await page.evaluate(discard);
  await page.waitFor(`(${rows}) === 'storageweb.admin=-/admin|lectores=-/user'`);
  await page.waitFor(`${source} === '' && (${mapping}) === 'storageweb.admin=admin|lectores=user'`);
  await page.waitFor(idle);
  noErrors(page);
});

test("tablas y listas: «Por página» de serie sigue a las opciones (quitar la elegida pasa a la anterior) y sin opciones no se guarda", async () => {
  await page.go(`${BASE}/admin/settings/appearance`);
  await page.evaluate("localStorage.clear()");
  await page.go(`${BASE}/admin/settings/appearance`);
  const list = "document.querySelector('textarea[name=tables_page_sizes]').nextElementSibling";
  const select = "document.querySelector('select[name=tables_per_page]')";
  const options = `[...${select}.options].map((o) => o.value).join(',')`;
  const remove = (n) => page.evaluate(`[...${list}.querySelectorAll('.tag')].find((t) => t.firstChild.textContent === '${n}').querySelector('.tag-remove').click()`);
  const add = (n) => page.evaluate(`(() => { const i = ${list}.querySelector('.tags-input'); i.value = '${n}';
                                             i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); })()`);
  assert.equal(await page.evaluate(options), "10,25,50,100,250,500");
  assert.equal(await page.evaluate(`${select}.value`), "25");
  await remove("25");                                                   // la elegida: pasa a la anterior
  assert.equal(await page.evaluate(`${select}.value`), "10");
  assert.equal(await page.evaluate(options), "10,50,100,250,500");
  await remove("10");                                                   // sin anterior: la siguiente
  assert.equal(await page.evaluate(`${select}.value`), "50");
  await add("30");                                                      // aparece en su sitio (en orden)
  assert.equal(await page.evaluate(options), "30,50,100,250,500");
  assert.equal(await page.evaluate(`${select}.value`), "50");
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  for (const n of ["30", "50", "100", "250", "500"]) await remove(n);
  assert.equal(await page.evaluate(`${select}.options.length`), 0);
  // Sin opciones: Guardar no envía y el campo dice por qué
  await page.evaluate("window.__misma = 1; document.querySelector('[data-save-bar] button[type=submit]').click()");
  assert.equal(await page.evaluate("window.__misma"), 1, "no se envió");
  assert.ok(await page.evaluate(`${list}.querySelector('.tags-input').validationMessage.length > 0`), "dice por qué");
  // Descartar lo deja como estaba (y el desplegable con él, sin la marca de «sin guardar»)
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`${select}.options.length === 6`);
  assert.equal(await page.evaluate(`${select}.value`), "25");
  await page.waitFor("!document.querySelector('.is-dirty')");
  // Quitar la elegida y volver a ponerla: el desplegable recupera la de antes (no se quedó «sin guardar»)
  await remove("25");
  assert.equal(await page.evaluate(`${select}.value`), "10");
  await add("25");
  assert.equal(await page.evaluate(`${select}.value`), "25");
  await page.waitFor("document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  // Pero si se elige otra a mano, ya no se recupera
  await remove("25");
  await page.evaluate(`(() => { const s = ${select}; s.value = '50'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  await add("25");
  assert.equal(await page.evaluate(`${select}.value`), "50");
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`${select}.value === '25'`);
  // La barra de guardar, en la columna de los ajustes (no debajo de las pestañas)
  await remove("10");
  const lefts = await page.evaluate("JSON.stringify([document.querySelector('[data-save-bar]').getBoundingClientRect().left, document.querySelector('.tab-panel:not([hidden])').getBoundingClientRect().left])");
  const [barLeft, panelLeft] = JSON.parse(lefts);
  assert.ok(Math.abs(barLeft - panelLeft) <= 2, "la barra empieza donde los ajustes: " + lefts);
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  noErrors(page);
});

test("mantenimiento: «Ejecutar ahora» abre su ventana: lo que va haciendo, segundo plano, volver a abrirla y el informe", async () => {
  await page.go(`${BASE}/admin/settings/maintenance`);
  await page.evaluate("document.querySelector('#task-trash_check form button').click()");
  const modal = "document.querySelector('dialog.job-modal[open]')";
  const card = "document.querySelector('.job-dock .job-card')";
  const button = (text) => `[...${modal}.querySelectorAll('button')].find((b) => b.textContent === '${text}')`;
  await page.waitFor(`!!${modal} && ${modal}.querySelector('.jm-title').textContent === 'Comprobar la papelera'`);
  await page.waitFor(`!!${modal} && !!${modal}.querySelector('.jm-steps li.is-now') && ` +
    `${modal}.querySelector('.jm-steps li.is-now').textContent.startsWith('paso')`);
  assert.match(await page.evaluate(`${modal}.querySelector('.jm-pct').textContent`), /^\d+ %$/);
  assert.ok(await page.evaluate(`!${button("Cancelar")}.hidden`), "esta tarea se puede cancelar");
  // Seguir en segundo plano: una línea abajo a la izquierda; en otra página sigue ahí y vuelve a abrir la ventana
  await page.evaluate(`${button("Seguir en segundo plano")}.click()`);
  await page.waitFor(`!${modal} && !!${card} && !${card}.hidden`);
  await page.go(`${BASE}/admin/settings/backups`);
  await page.waitFor(`!!${card}`);
  await page.go(`${BASE}/admin/settings/maintenance`);
  await page.waitFor(`!!${card}`);
  await page.evaluate("document.querySelector('#task-cleanup').swMark = 1");   // la tabla no se vuelve a pintar entera
  await page.evaluate(`${card}.querySelector('.job-card-open').click()`);
  await page.waitFor(`!!${modal}`);
  // Al acabar: el titular, lo revisado y el informe con cada cifra; la tabla se pone al día
  await page.waitFor(`!!${modal} && !${modal}.classList.contains('is-running')`, 15000);
  // Las cifras de solo información, una por fila (no en un párrafo debajo del titular)
  assert.match(await page.evaluate(`${modal}.querySelector('.jm-info').textContent`), /Elementos revisados\s*\d+\s*Papeleras\s*\d+/);
  assert.match(await page.evaluate(`${modal}.querySelector('.jm-figures').textContent`), /Huérfanos recuperados/);
  assert.match(await page.evaluate(`${modal}.querySelector('.jm-time').textContent`), /^Tardó \d+ s$/);
  // Solo cambia la fila de la tarea (la última vez y lo que encontró): el resto de la tabla sigue igual
  await page.waitFor("!!document.querySelector('#task-trash_check .mv-figures') && " +
    "document.querySelector('#task-trash_check .mv-figures').textContent.includes('Huérfanos recuperados')");
  assert.equal(await page.evaluate("document.querySelector('#task-cleanup').swMark"), 1, "la tabla no se repintó");
  assert.ok(await page.evaluate("!document.documentElement.classList.contains('is-navigating')"));
  await page.evaluate(`${button("Cerrar")}.click()`);
  await page.waitFor(`!${modal}`);
  assert.ok(await page.evaluate("!document.querySelector('.job-dock .job-card')"), "cerrada, no vuelve");
  noErrors(page);
});

test("mantenimiento: cambiar de vista o de tarea en Paneles cambia solo la lista, sin volver a montar la página", async () => {
  await page.go(`${BASE}/admin/settings/maintenance?view=compact`);
  await page.evaluate("window.__misma = 1; document.querySelector('.js-tabs').swMark = 1");
  const segment = (key) => `document.querySelector('.maintenance-views a[href*="view=${key}"]')`;
  await page.evaluate(`${segment("panels")}.click()`);
  await page.waitFor("document.querySelector('.maintenance-tasks-view').dataset.view === 'panels' && location.search.includes('view=panels')");
  await page.evaluate("[...document.querySelectorAll('.mv-plist a')].find((a) => a.href.includes('task=ipban_prune')).click()");
  await page.waitFor("!!document.querySelector('.mv-pdetail h4') && document.querySelector('.mv-pdetail h4').textContent === 'Bloqueos de IP caducados'");
  assert.ok(await page.evaluate(`${segment("panels")}.classList.contains('active')`), "la barra marca la vista elegida");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.equal(await page.evaluate("document.querySelector('.js-tabs').swMark"), 1, "las pestañas no se volvieron a montar");
  // Al pasar por una fila de la lista: otro fondo, sin subrayar el texto (aquí y en la de Programación)
  const rowLook = (sel) => page.evaluate(`(() => { const el = document.querySelector(${JSON.stringify(sel)});
    const a = el.matches('a') ? el : el.querySelector('a');
    return getComputedStyle(el).backgroundColor + '|' + getComputedStyle(a).textDecorationLine; })()`);
  const idle = "#task-cleanup.mv-pitem";
  await page.hover(".maintenance-views a.segment");
  const before = await rowLook(idle);
  await page.hover(idle);
  await page.waitFor(`getComputedStyle(document.querySelector('${idle}')).backgroundColor !== '${before.split("|")[0]}'`);
  assert.match(await rowLook(idle), /\|none$/, "sin subrayado");
  // «Cambiar» cada cuánto: la pestaña Programación, con el foco en el desplegable de esa tarea
  await page.evaluate("document.querySelector('.mv-pdetail a[href=\"#f-schedule-ipban_prune\"]').click()");
  await page.waitFor("document.activeElement && document.activeElement.name === 'schedule_ipban_prune'");
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Tareas programadas').click()");
  await page.evaluate(`${segment("compact")}.click()`);
  await page.waitFor("document.querySelector('.maintenance-tasks-view').dataset.view === 'compact'");
  noErrors(page);
});

test("mantenimiento: cambiar de diseño en Programación cambia solo su tarjeta y el formulario sigue contando bien", async () => {
  await page.go(`${BASE}/admin/settings/maintenance?sview=table`);
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Programación').click()");
  const tabs = await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].map((b) => b.textContent).join('|')");
  assert.equal(tabs, "Tareas programadas|Programación|En segundo plano|Base de datos");
  await page.evaluate("window.__misma = 1");
  const sview = (key) => `document.querySelector('.sched-views a[href*="sview=${key}"]')`;
  await page.evaluate(`${sview("groups")}.click()`);
  await page.waitFor("document.querySelector('.sched-view').dataset.sview === 'groups' && location.search.includes('sview=groups')");
  assert.equal(await page.evaluate("location.hash"), "", "sin el ancla de la pestaña en la dirección (F5 respeta la elegida)");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.ok(await page.evaluate("!document.querySelector('form .is-dirty')"), "los controles nuevos no cuentan como cambios");
  // Cambiar uno de los nuevos sí cuenta; Descartar lo deja como estaba
  await page.evaluate(`(() => { const s = document.querySelector('select[name="schedule_cleanup"]');
    s.value = '1440'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  await page.waitFor("!!document.querySelector('select[name=\"schedule_cleanup\"].is-dirty')");
  await page.evaluate("document.querySelector('select[name=\"schedule_cleanup\"]').form.reset()");
  await page.waitFor("!document.querySelector('form .is-dirty')");
  // Paneles (la primera tarea, elegida de entrada): con el ratón, «Otra…» y luego otro botón: el elegido sin guardar
  // no tapa a los demás
  await page.evaluate(`${sview("panels")}.click()`);
  await page.waitFor("document.querySelector('.sched-view').dataset.sview === 'panels' && !!document.querySelector('#f-schedule-cleanup .sched-seg')");
  const btn = (value) => `#f-schedule-cleanup .sched-mode-every label:has(input[value="${value}"]) span`;
  const picked = "document.querySelector('#f-schedule-cleanup .sched-mode-every input[type=radio]:checked').value";
  await page.click(btn("custom"));
  await page.waitFor(`${picked} === 'custom' && !!document.querySelector('#f-schedule-cleanup .sched-seg:has(label.is-dirty)')`);
  await page.click(btn("360"));
  await page.waitFor(`${picked} === '360'`);
  await page.click(btn("10"));
  await page.waitFor(`${picked} === '10'`);
  // «Cada cierto tiempo» o «A una hora»: lo de cada modo, solo con él; los días de la semana, solo «Unos días…»
  const shown = (sel) => `getComputedStyle(document.querySelector('#f-schedule-cleanup ${sel}')).display !== 'none'`;
  const mode = (value) => `#f-schedule-cleanup .sched-mode-pick label:has(input[value="${value}"]) span`;
  assert.ok(await page.evaluate(shown(".sched-mode-every")) && !(await page.evaluate(shown(".sched-mode-at"))));
  await page.click(mode("at"));
  await page.waitFor(`${shown(".sched-mode-at")} && !(${shown(".sched-mode-every")}) && !(${shown(".sched-cal-wd")})`);
  await page.evaluate(`(() => { const s = document.querySelector('#f-schedule-cleanup .sched-cal-kind');
    s.value = 'weekly'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  await page.waitFor(shown(".sched-cal-wd"));
  await page.click("#f-schedule-cleanup .sched-day:has(input[value='3']) span");          // el miércoles, con el ratón
  await page.waitFor("document.querySelector('#f-schedule-cleanup .sched-day input[value=\"3\"]').checked");
  await page.click(mode("every"));
  await page.waitFor(`${shown(".sched-mode-every")} && !(${shown(".sched-mode-at")}) && ${picked} === '10'`);
  // Lo no guardado queda como borrador al ir a otra página y volver; F5 enseña lo guardado (y lo descarta)
  await page.go(`${BASE}/admin/settings/backups`);
  await page.go(`${BASE}/admin/settings/maintenance?sview=panels&stask=cleanup`);
  await page.waitFor(`${picked} === '10' && !!document.querySelector('#f-schedule-cleanup label.is-dirty')`);
  await page.markPrevious();
  await page.send("Page.reload");
  await page.newDocument();
  await page.waitFor(`${picked} === '60' && !document.querySelector('form .is-dirty')`);
  assert.ok(await page.evaluate("!Object.keys(JSON.parse(localStorage.getItem('sw-drafts:' + SW.csrf) || '{}')).length"),
    "el borrador de la página, descartado");
  await page.evaluate("window.__misma = 1");                 // desde aquí, otra vez sin recargar
  await page.evaluate(`${sview("panels")}.click()`);
  await page.waitFor("document.querySelector('.sched-view').dataset.sview === 'panels'");
  const pitem = ".sched-pitem:not(.is-on)";
  await page.hover(".sched-views a.segment");
  const idleBg = await page.evaluate(`getComputedStyle(document.querySelector('${pitem}')).backgroundColor`);
  await page.hover(pitem);
  await page.waitFor(`getComputedStyle(document.querySelector('${pitem}')).backgroundColor !== '${idleBg}'`);
  assert.equal(await page.evaluate(`getComputedStyle(document.querySelector('${pitem}')).textDecorationLine`), "none");
  await page.evaluate(`${sview("table")}.click()`);
  await page.waitFor("document.querySelector('.sched-view').dataset.sview === 'table'");
  assert.equal(await page.evaluate("window.__misma"), 1);
  // «Apagada ahora: hay que activar algo en Monitorización»: lleva a su campo, a la vista
  await page.evaluate("document.querySelector('#f-schedule-monitoring a[href*=\"#f-metrics-enabled\"]').click()");
  await page.waitFor("location.pathname === '/admin/settings/monitoring' && (() => { const f = document.getElementById('f-metrics-enabled'); return !!f && f.parentElement.offsetParent !== null; })()");
  // Se enseña ya montada: la carga entera, con «sw-ready» (js/ready.js); sin recargar, sin «sw-mounting» al acabar
  assert.ok(await page.evaluate("document.documentElement.classList.contains('sw-ready')"));
  await page.waitFor("!document.querySelector('.app-main.sw-mounting') && getComputedStyle(document.querySelector('.app-main')).opacity === '1'");
  // Y al revés, desde la tarjeta de Entra ID (navegación sin recargar): «Revisar las cuentas» abre Programación con la
  // tarea a la vista, aunque la pestaña recordada de Mantenimiento sea otra
  await page.go(`${BASE}/admin/settings/maintenance`);
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Tareas programadas').click()");
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("document.querySelector('a[href*=\"#f-schedule-directory_sync\"]').click()");
  // (las pestañas, ya montadas por forms.js: antes se ven todas y la fila también estaría a la vista)
  await page.waitFor("location.pathname === '/admin/settings/maintenance' && location.hash === '#f-schedule-directory_sync'"
    + " && document.querySelector('.js-tabs .tabs .tab.active')?.textContent === 'Programación'"
    + " && (() => { const r = document.getElementById('f-schedule-directory_sync'); return !!r && r.offsetParent !== null; })()");
  // Elegir otra pestaña quita el ancla de la dirección: F5 se queda en la elegida
  await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Tareas programadas').click()");
  assert.equal(await page.evaluate("location.hash"), "");
  await page.go(await page.evaluate("location.href"));
  assert.equal(await page.evaluate("document.querySelector('.js-tabs .tabs .tab.active').textContent"), "Tareas programadas");
  noErrors(page);
});

test("mantenimiento: elegir varias tareas y ejecutarlas juntas, con una línea por tarea en el resultado", async () => {
  await page.go(`${BASE}/admin/settings/maintenance`);
  const run = "document.getElementById('maintenance-run-selected')";
  assert.ok(await page.evaluate(`${run}.disabled`), "sin elegir ninguna no se puede");
  for (const name of ["cleanup", "ipban_prune"]) await page.evaluate(`document.querySelector('#task-${name} .maintenance-check').click()`);
  assert.match(await page.evaluate(`${run}.textContent`), /Ejecutar las elegidas \(2\)/);
  assert.ok(await page.evaluate("document.getElementById('maintenance-all').indeterminate"));
  await page.evaluate(`${run}.click()`);
  const modal = "document.querySelector('dialog.job-modal[open]')";
  await page.waitFor(`!!${modal} && ${modal}.querySelector('.jm-title').textContent === '2 tareas de mantenimiento'`);
  await page.waitFor(`!!${modal} && !${modal}.classList.contains('is-running')`, 15000);
  assert.match(await page.evaluate(`${modal}.querySelector('.jm-banner').textContent`), /2 tareas ejecutadas/);
  assert.equal(await page.evaluate(`${modal}.querySelectorAll('.jm-tasks dt').length`), 2);
  await page.evaluate(`[...${modal}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  await page.waitFor(`!${modal}`);
  // Sus filas, al día y sin marcar: el botón vuelve a no poder pulsarse
  await page.waitFor(`${run}.disabled && !document.querySelector('#task-cleanup .maintenance-check').checked`);
  // El historial de una tarea, en su ventana: la ejecución de ahora, la primera
  await page.evaluate("document.querySelector('#task-cleanup a.task-history').click()");
  const history = "document.querySelector('dialog.history-modal[open]')";
  await page.waitFor(`!!${history}`);
  assert.match(await page.evaluate(`${history}.querySelector('.jm-title').textContent`), /Historial de «Cerrar las sesiones caducadas»/);
  assert.match(await page.evaluate(`${history}.querySelector('tbody tr').textContent`), /Todo en orden/);
  await page.evaluate(`[...${history}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  await page.waitFor(`!${history}`);
  noErrors(page);
});

test("información: versión, servidor, base de datos, carpetas y componentes, sin errores", async () => {
  await page.go(`${BASE}/admin/settings/system`);
  const text = await page.evaluate("document.body.textContent");
  for (const want of ["Esta instalación", "Hora del servidor", "Esquema", "Carpetas", "Componentes"]) {
    assert.ok(text.includes(want), want);
  }
  noErrors(page);
});

test("vulnerabilidades: barra de progreso, segundo plano, la banda, la tabla por estados y las dependencias", async () => {
  await page.go(`${BASE}/admin/settings/vulnerabilities`);
  const start = "document.getElementById('advisories-start')";
  await page.evaluate(`${start}.click()`);
  await page.waitFor("document.querySelector('dialog.adv-check-modal[open] .adv-check-seg')");
  // A quién pregunta: PyPI y npm en la primera fase
  await page.waitFor("document.querySelector('.adv-check-src.is-now')");
  assert.ok(await page.evaluate("document.querySelector('.adv-check-src.is-now').textContent.includes('pypi.org')"));
  assert.ok(await page.evaluate(`${start}.disabled`), "no se puede pulsar otra vez mientras dura");
  assert.ok(await page.evaluate("document.querySelector('.adv-band').classList.contains('is-running')"), "la banda, comprobando");
  // «Seguir en segundo plano» cierra el modal; la comprobación sigue y «Ver el progreso» la trae al frente
  await page.evaluate("document.querySelector('dialog.adv-check-modal [data-adv-background]').click()");
  await page.waitFor("!document.querySelector('dialog.adv-check-modal')");
  assert.ok(await page.evaluate("!document.getElementById('advisories-show').hidden"));
  await page.evaluate("document.getElementById('advisories-show').click()");
  await page.waitFor("document.querySelector('dialog.adv-check-modal[open] .adv-check-seg')");
  // Al acabar sin nada de seguridad (aquí, todo al día) el modal se cierra solo, con un aviso, y la página se pone al
  // día: la banda en verde y los filtros enganchados (con vulnerabilidades se quedaría abierto con el resultado)
  await page.waitFor("!document.querySelector('dialog.adv-check-modal')", 15000);
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Todo en orden'))");
  await page.waitFor("document.querySelector('.adv-filters[data-ready]') && document.readyState === 'complete'", 15000);
  assert.ok(await page.evaluate(`!${start}.disabled && !${start}.hidden`));
  assert.ok(await page.evaluate("document.querySelector('.adv-band').classList.contains('is-ok')"), "todo en orden");
  // La flecha del botón abre el menú con cada cuánto se comprueba sola y el enlace a la Programación
  await page.evaluate("document.querySelector('.adv-more-btn').click()");
  assert.ok(await page.evaluate("document.querySelector('details.adv-more').open && !!document.querySelector('.adv-menu a[href*=schedule-dependency_check]')"));
  await page.evaluate("document.querySelector('.adv-more-btn').click()");
  // De serie, «Listas para actualizar», «Esperando» y «Con vulnerabilidades» encendidas a la vez (aquí, ninguna: el
  // aviso de vacío); «Todas» enseña las dos y apaga las otras; volver a encender una la filtra
  const rowsShown = "[...document.querySelectorAll('[data-adv-all] tbody tr.adv-row')].filter((r) => !r.hidden).length";
  const mode = (m) => `document.querySelector('[data-adv-filter="${m}"]')`;
  assert.equal(await page.evaluate(`${mode("ready")}.getAttribute('aria-pressed')`), "true", "de serie");
  assert.equal(await page.evaluate(`${mode("wait")}.getAttribute('aria-pressed')`), "true", "de serie");
  assert.equal(await page.evaluate(`${mode("vulns")}.getAttribute('aria-pressed')`), "true", "las dos");
  assert.equal(await page.evaluate(rowsShown), 0);
  assert.ok(await page.evaluate("!document.querySelector('[data-adv-none]').hidden"), "dice que ninguna");
  assert.ok(await page.evaluate("document.querySelector('.adv-table-box').hidden"), "sin tabla vacía");
  await page.evaluate(`${mode("all")}.click()`);
  assert.equal(await page.evaluate(rowsShown), 2);
  assert.ok(await page.evaluate("!document.querySelector('.adv-table-box').hidden"), "vuelve con filas");
  // Una sola tabla, con la fila de título de cada estado que tiene filas (aquí, solo «Al día»)
  assert.equal(await page.evaluate("[...document.querySelectorAll('tr.adv-sep')].filter((r) => !r.hidden).map((r) => r.dataset.advSep).join(',')"), "ok");
  assert.equal(await page.evaluate(`${mode("ready")}.getAttribute('aria-pressed')`), "false");
  assert.equal(await page.evaluate("localStorage.getItem('sw.advisories.view')"), "all");
  // «Recargar» de la tabla cambia solo sus filas (la página no se vuelve a montar) y se filtran igual
  await page.evaluate(`(() => {
    document.querySelector('#advisories').swOld = 1;
    window.__advBody = document.querySelector('#advisories [data-reload]').swTable.tBodies[0];
    document.querySelector('#advisories [data-reload]').click();
  })()`);
  await page.waitFor("window.__advBody && !document.contains(window.__advBody) && !document.querySelector('#advisories [data-reload].is-busy')");
  assert.equal(await page.evaluate("document.querySelector('#advisories').swOld"), 1, "la misma página");
  assert.equal(await page.evaluate(rowsShown), 2);
  await page.evaluate(`${mode("vulns")}.click()`);
  assert.equal(await page.evaluate(rowsShown), 0);
  assert.equal(await page.evaluate(`${mode("all")}.getAttribute('aria-pressed')`), "false");
  assert.ok(await page.evaluate("document.querySelector('tr.adv-sep').hidden"), "sin filas, sin título");
  await page.evaluate(`${mode("all")}.click()`);
  // 1 · El Origen de alfa se abre: flota (no lo corta el desplazamiento de la tabla) con el camino StorageWeb → zeta → alfa
  const why = "[...document.querySelectorAll('details.adv-why')].find((d) => d.closest('tr').cells[0].textContent.trim() === 'alfa')";
  await page.evaluate(`${why}.querySelector('summary').click()`);
  await page.waitFor(`${why}.open && ${why}.querySelector('.adv-why-body.is-floating')`);
  assert.equal(await page.evaluate(`[...${why}.querySelectorAll('.adv-path .adv-step')].map((s) => s.textContent.trim()).join('>')`),
    "StorageWeb>zeta>alfa 1.9.0");
  assert.ok(await page.evaluate(`${why}.closest('tr').classList.contains('is-why')`), "la fila, resaltada");
  // 3 · «Ver el diagrama»: alfa en el centro, zeta a su izquierda; pulsar zeta lo centra en ella
  await page.evaluate(`${why}.querySelector('[data-adv-diagram]').click()`);
  await page.waitFor("document.querySelector('dialog.adv-graph-modal[open] .adv-gnode.is-me')");
  assert.ok(await page.evaluate("!document.querySelector('details.adv-why[open]')"), "el globo se cierra");
  assert.equal(await page.evaluate("document.querySelector('.adv-graph-modal .adv-gnode.is-me').textContent.trim().startsWith('alfa')"), true);
  await page.evaluate("[...document.querySelectorAll('.adv-graph-modal button.adv-gnode')].find((b) => b.textContent.includes('zeta')).click()");
  await page.waitFor("document.querySelector('.adv-graph-modal .adv-graph-title').textContent.includes('zeta')");
  assert.ok(await page.evaluate("[...document.querySelectorAll('.adv-graph-modal .adv-gnode')].some((b) => b.textContent.includes('StorageWeb'))"));
  await page.evaluate("document.querySelector('dialog.adv-graph-modal .adv-graph-close').click()");
  await page.waitFor("!document.querySelector('dialog.adv-graph-modal')");
  // Cargada de una vez (no sin recargar) con un filtro puesto: sus piezas se preparan al cargar el script («newer», lo
  // que se guardaba antes, vale por «ready,wait»)
  await page.evaluate("localStorage.setItem('sw.advisories.view', 'newer')");
  await page.go(`${BASE}/admin/settings/vulnerabilities?view=diagram`);
  await page.waitFor("document.querySelector('[data-adv-full][data-adv-ready]') && document.querySelector('[data-adv-full]').classList.contains('is-empty') && !document.querySelector('[data-adv-none]').hidden");
  await page.evaluate("localStorage.setItem('sw.advisories.view', 'all')");
  // 2 · El árbol: StorageWeb → Siempre → zeta → alfa; el buscador deja lo que se llama así y lo que lleva a ello
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=tree\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-tree]') && document.querySelector('.adv-filters[data-ready]')");
  assert.ok(await page.evaluate("!!document.querySelector('#dep-pypi-zeta #dep-pypi-alfa')"), "alfa cuelga de zeta");
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'alf';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.ok(await page.evaluate("!document.getElementById('dep-pypi-alfa').hidden && !document.getElementById('dep-pypi-zeta').hidden"));
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'nada-asi';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.ok(await page.evaluate("document.querySelector('.adv-tree-box').hidden && !document.querySelector('[data-adv-none]').hidden"));
  // 4 · El diagrama completo: StorageWeb → zeta → alfa; el buscador marca la buscada; pulsarla abre su diagrama
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=diagram\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-full] .adv-gnode[data-name=alfa]')");
  assert.ok(await page.evaluate("!!document.querySelector('[data-adv-full] path[data-from=\"@storageweb\"][data-to=pypi-zeta]') && !!document.querySelector('[data-adv-full] path[data-from=pypi-zeta][data-to=pypi-alfa]')"));
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'alf';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.ok(await page.evaluate("document.querySelector('.adv-gnode[data-name=alfa]').classList.contains('is-found') && document.querySelector('.adv-gnode[data-name=zeta]').classList.contains('is-dim')"));
  // Se mueve: arrastrar una caja la cambia de sitio y su flecha la sigue; ese clic no abre su diagrama
  assert.ok(await page.evaluate(`(() => {
    const n = document.querySelector('.adv-gnode[data-name=zeta]'), w = n.closest('.adv-graph-canvas');
    const r = n.getBoundingClientRect(), left = n.style.left;
    const path = w.querySelector('path[data-to=pypi-zeta]'), d = path.getAttribute('d');
    n.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, clientX: r.x + 5, clientY: r.y + 5, pointerId: 1 }));
    w.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.x + 65, clientY: r.y + 45, pointerId: 1 }));
    w.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerId: 1 }));
    n.click();
    return n.style.left !== left && path.getAttribute('d') !== d && !document.querySelector('dialog.adv-graph-modal');
  })()`), "se arrastra");
  // Plegar: lo que cuelga de zeta (alfa) se va y el botón dice cuántas; «Desplegar todo» lo trae; «Plegar todo», fuera
  await page.evaluate("document.querySelector('[data-adv-fold=pypi-zeta]').click()");
  await page.waitFor("!document.querySelector('.adv-gnode[data-name=alfa]') && document.querySelector('[data-adv-fold=pypi-zeta]').textContent === '+1'");
  assert.ok(await page.evaluate("!document.querySelector('dialog.adv-graph-modal')"), "plegar no abre el diagrama");
  await page.evaluate("document.querySelector('[data-adv-fold-all=expand]').click()");
  await page.waitFor("!!document.querySelector('.adv-gnode[data-name=alfa]')");
  await page.evaluate("document.querySelector('[data-adv-fold-all=collapse]').click()");
  await page.waitFor("!document.querySelector('.adv-gnode[data-name=alfa]')");
  await page.evaluate("document.querySelector('[data-adv-fold-all=expand]').click()");
  await page.waitFor("!!document.querySelector('.adv-gnode[data-name=alfa]')");
  // De arriba abajo: zeta, debajo de StorageWeb (y no a su derecha: cada fila, centrada); y de vuelta, de izquierda a
  // derecha
  await page.evaluate("document.querySelector('[data-adv-dir=v]').click()");
  await page.waitFor(`(() => { const a = document.querySelector('.adv-gnode[data-key="@storageweb"]'), b = document.querySelector('.adv-gnode[data-name=zeta]');
    return a && b && parseFloat(b.style.top) > parseFloat(a.style.top)
      && parseFloat(b.style.left) < parseFloat(a.style.left) + parseFloat(a.style.width); })()`);
  await page.evaluate("document.querySelector('[data-adv-dir=h]').click()");
  await page.waitFor("parseFloat(document.querySelector('.adv-gnode[data-name=zeta]').style.left) > 0");
  // «Mostrar»: una ficha apagada se recuerda (aquí no hay de desarrollar: no cambia nada)
  await page.evaluate("document.querySelector('[data-adv-show=\"@tools\"]').click()");
  assert.equal(await page.evaluate("localStorage.getItem('sw.advisories.diagram.hide')"), "@tools");
  await page.evaluate("document.querySelector('[data-adv-show=\"@storageweb\"]').click(); document.querySelector('[data-adv-show=\"@nobody\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-full]').classList.contains('is-empty-show') && document.querySelector('.adv-full-empty').offsetParent && document.querySelector('.adv-show-menu summary').offsetParent");
  assert.ok(await page.evaluate("document.querySelector('[data-adv-none]').hidden"), "no es cosa de los filtros");
  await page.evaluate("document.querySelector('[data-adv-show=\"@storageweb\"]').click(); document.querySelector('[data-adv-show=\"@nobody\"]').click()");
  await page.waitFor("!document.querySelector('[data-adv-full]').classList.contains('is-empty')");
  await page.evaluate("document.querySelector('[data-adv-show=\"@tools\"]').click()");
  // Lo movido se recuerda (por orientación) y «Recolocar» lo olvida; «Ampliar» lo pone en toda la ventana y Esc lo
  // devuelve
  assert.ok(await page.evaluate("(localStorage.getItem('sw.advisories.diagram.pos.h') || '').includes('zeta')"), "posición guardada");
  await page.evaluate("document.querySelector('[data-adv-reset-pos]').click()");
  assert.equal(await page.evaluate("localStorage.getItem('sw.advisories.diagram.pos.h')"), null);
  // Zoom: alejar lo pone por debajo de 100 % (y se recuerda); «Recolocar» no lo cambia (usa lo que se ve con él);
  // el número lo devuelve al 100 %
  await page.evaluate("document.querySelector('[data-adv-zoom=out]').click()");
  await page.waitFor("parseFloat(document.querySelector('.adv-full-canvas').style.zoom) < 1");
  const zoomed = await page.evaluate("document.querySelector('.adv-full-canvas').style.zoom");
  await page.evaluate("document.querySelector('[data-adv-reset-pos]').click()");
  assert.equal(await page.evaluate("document.querySelector('.adv-full-canvas').style.zoom"), zoomed, "Recolocar no cambia el zoom");
  await page.waitFor("parseFloat(document.querySelector('.adv-full-canvas').style.zoom) < 1");
  assert.ok(await page.evaluate("parseFloat(localStorage.getItem('sw.advisories.diagram.zoom')) < 1"), "zoom recordado");
  await page.evaluate("document.querySelector('[data-adv-zoom=reset]').click()");
  await page.waitFor("parseFloat(document.querySelector('.adv-full-canvas').style.zoom) === 1 && localStorage.getItem('sw.advisories.diagram.zoom') === null");
  await page.evaluate("document.querySelector('[data-adv-max]').click()");
  await page.waitFor("document.querySelector('[data-adv-full]').classList.contains('is-max') && getComputedStyle(document.querySelector('[data-adv-full]')).position === 'fixed'");
  await page.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))");
  await page.waitFor("!document.querySelector('[data-adv-full]').classList.contains('is-max')");
  await page.evaluate(`(() => { const f = document.querySelector('[data-adv-find]'); f.value = 'alf';
                               f.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  // Con un filtro (no «Todas»), solo lo que lo tiene y su camino: aquí, nada (el aviso de vacío); «Todas», de nuevo todo
  await page.evaluate(`${mode("ready")}.click()`);
  await page.waitFor("document.querySelector('[data-adv-full]').classList.contains('is-empty') && !document.querySelector('[data-adv-none]').hidden");
  await page.evaluate(`${mode("all")}.click()`);
  await page.waitFor("!document.querySelector('[data-adv-full]').classList.contains('is-empty') && !!document.querySelector('.adv-gnode[data-name=alfa].is-found')");
  await page.evaluate("document.querySelector('.adv-gnode[data-name=alfa]').click()");
  await page.waitFor("document.querySelector('dialog.adv-graph-modal[open] .adv-gnode.is-me')");
  await page.evaluate("document.querySelector('dialog.adv-graph-modal .adv-graph-close').click()");
  await page.waitFor("!document.querySelector('dialog.adv-graph-modal')");
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=table\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-table]')");
  // Otra comprobación, que ahora trae una vulnerabilidad en alfa: el modal se queda abierto con el resultado y «Ver
  // las que tienen vulnerabilidades» lleva a la tabla con solo esas (tras cambiar de vista sin recargar, el script de
  // la página se vuelve a preparar: antes de eso, el botón enviaría el formulario sin JavaScript)
  await page.waitFor("document.querySelector('.adv-filters[data-ready]')");
  await page.evaluate(`${start}.click()`);
  await page.waitFor("document.querySelector('dialog.adv-check-modal[open] .adv-check-result')", 20000);
  assert.ok(await page.evaluate("document.querySelector('.adv-check-result').textContent.includes('1 vulnerabilidad conocida')"));
  assert.ok(await page.evaluate("document.querySelector('.adv-check-facts').textContent.includes('alfa')"));
  await page.evaluate("[...document.querySelectorAll('dialog.adv-check-modal .adv-check-foot button')].pop().click()");
  await page.waitFor("!document.querySelector('dialog.adv-check-modal') && document.querySelector('[data-adv-table]') && document.querySelector('.adv-filters[data-ready]') && document.querySelector('[data-adv-filter=all]').getAttribute('aria-pressed') === 'false' && document.querySelector('[data-adv-filter=vulns]').getAttribute('aria-pressed') === 'true'");
  await page.waitFor(`${rowsShown} === 1`);
  // La vista Diagrama cargada de una vez con una vulnerable: se dibuja (el orden del script) y la marca, con su aviso
  await page.go(`${BASE}/admin/settings/vulnerabilities?view=diagram`);
  await page.waitFor("document.querySelector('.adv-gnode[data-name=alfa].is-state-bad')");
  assert.ok(await page.evaluate("document.querySelector('.adv-gnode[data-name=alfa]').title.includes('GHSA-prue-ba00-0001')"));
  await page.evaluate("document.querySelector('.adv-gnode[data-name=alfa]').click()");
  await page.waitFor("document.querySelector('dialog.adv-graph-modal[open] .adv-graph-vulns:not([hidden])')");
  assert.ok(await page.evaluate("document.querySelector('.adv-graph-vulns').textContent.includes('GHSA-prue-ba00-0001')"));
  assert.equal(await page.evaluate("document.querySelector('.adv-graph-vulns .adv-cve a').href"),
    "https://www.cve.org/CVERecord?id=CVE-2026-00001", "su CVE, directo a su ficha");
  await page.evaluate("document.querySelector('dialog.adv-graph-modal .adv-graph-close').click()");
  await page.waitFor("!document.querySelector('dialog.adv-graph-modal')");
  await page.evaluate("localStorage.setItem('sw.advisories.view', 'all')");
  await page.evaluate("document.querySelector('.adv-views a[href*=\"view=table\"]').click()");
  await page.waitFor("document.querySelector('[data-adv-table]')");
  noErrors(page);
});

test("importar de Entra ID: la lista se forma mientras se escribe, sin pulsar Buscar", async () => {
  await page.go(`${BASE}/admin/users/import`);
  await page.evaluate(`(() => { const i = document.querySelector('#import-search input[name=q]');
                               i.value = 'ju'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("[...document.querySelectorAll('#import-results tbody tr')].some((r) => r.textContent.includes('Juan Pérez'))");
  assert.ok(await page.evaluate("!document.querySelector('#import-results').textContent.includes('Pedro')"));
  assert.doesNotMatch(await page.evaluate("location.search"), /q=/, "lo buscado nunca en la URL (va por POST)");
  // La tabla que llega después también se ordena
  assert.ok(await page.evaluate("!!document.querySelector('#import-results th[data-sort] .sort-btn')"));
  await page.evaluate(`(() => { const i = document.querySelector('#import-search input[name=q]');
                               i.value = 'pe'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("document.querySelector('#import-results').textContent.includes('Pedro Ruiz')");
  noErrors(page);
});

test("importar de Entra ID: varias a la vez entre búsquedas, «Mostrar todos» va cargando y avisa de quién no podrá entrar", async () => {
  await page.go(`${BASE}/admin/users/import`);
  const type = (text) => page.evaluate(`(() => { const i = document.querySelector('#import-search input[name=q]');
                                                i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  const pick = (name) => page.evaluate(`(() => { const b = [...document.querySelectorAll('input.import-pick')]
                                                  .find((x) => x.dataset.name === ${JSON.stringify(name)});
                                                b.click(); })()`);
  await type("ju");
  await page.waitFor("document.querySelector('input.import-pick')");
  await pick("Juan Pérez");
  await type("pe");
  await page.waitFor("[...document.querySelectorAll('input.import-pick')].some((b) => b.dataset.name === 'Pedro Ruiz')");
  await pick("Pedro Ruiz");
  assert.match(await page.evaluate("document.getElementById('import-count').textContent"), /^2 /);
  // Juan, que no está a la vista, viaja en un campo oculto del formulario
  assert.equal(await page.evaluate("document.querySelectorAll('#import-kept input[name=ids]').length"), 1);
  // Mostrar todos: la primera página y, al bajar, la siguiente; la selección se conserva
  await page.evaluate("document.getElementById('import-all').click()");
  await page.waitFor("document.querySelector('#import-results tbody tr')");
  await page.evaluate("document.getElementById('import-more')?.scrollIntoView()");
  await page.waitFor("document.querySelectorAll('#import-results tbody tr').length === 2");
  assert.equal(await page.evaluate("document.querySelectorAll('input.import-pick:checked').length"), 2);
  // Juan no está asignado a la aplicación (Pedro sí): el aviso
  assert.ok(await page.evaluate("[...document.querySelectorAll('#import-results tbody tr')].find((r) => r.textContent.includes('Juan')).textContent.includes('no podrá entrar')"));
  await page.evaluate("document.getElementById('import-selected').click()");
  await page.waitFor("/2 personas importadas/.test(document.body.textContent)");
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

test("contraseñas: el probador dice regla por regla si se aceptaría", async () => {
  await page.go(`${BASE}/admin/settings/passwords`);
  const form = "document.querySelector('.password-test-form')";
  // Antes de escribir: «Las reglas de ahora», todas a la vista y esperando (en gris; las apagadas también)
  assert.ok(await page.evaluate("document.querySelectorAll('.pw-rules li.is-wait').length >= 3 && !!document.querySelector('.pw-rules li.is-off')"));
  assert.ok(await page.evaluate("document.querySelector('.password-test-result').hidden"));
  await page.evaluate(`(() => { const f = ${form}; f.querySelector('[name=test_password]').value = 'qwertyuiop'; f.querySelector('.js-try').click(); })()`);
  await page.waitFor("!document.querySelector('.password-test-result').hidden");
  assert.match(await page.evaluate("document.querySelector('.password-test-summary').textContent"), /Se rechazaría/);
  assert.ok(await page.evaluate("!!document.querySelector('.password-checks li.is-bad')"), "la regla que falla");
  await page.evaluate(`(() => { const f = ${form}; f.querySelector('[name=test_password]').value = 'caballo-grapa-bateria'; f.querySelector('.js-try').click(); })()`);
  await page.waitFor("document.querySelector('.password-test-summary').textContent === 'Se aceptaría.'");
  assert.ok(await page.evaluate("!document.querySelector('.password-checks li.is-bad')"));
  // Cuatro pestañas a la izquierda, la de las filtraciones (apagadas de serie) con su punto gris; lo escrito en el probador
  // no es un cambio sin guardar (sus campos no son del formulario de los ajustes)
  assert.deepEqual(await page.evaluate("[...document.querySelectorAll('.js-tabs.tabs-side button.tab')].map((b) => b.firstChild.textContent.trim())"),
                   ["Reglas", "Rechazadas", "Filtraciones", "Probar"]);
  assert.ok(await page.evaluate("document.querySelector('#pw-band').classList.contains('is-ok')"));   // las filtraciones apagadas: para saber
  await page.evaluate(`${form}.querySelector('[name=test_password]').focus()`);
  await page.send("Input.insertText", { text: "-mas" });
  await page.waitFor("document.querySelector('.password-test-summary').textContent !== ''");
  assert.equal(await page.evaluate("document.querySelector('[data-save-status]').textContent.trim()"), "Guarda para aplicar los cambios.");
  // Ver la contraseña
  await page.evaluate("document.querySelector('.js-show-password').click()");
  assert.equal(await page.evaluate(`${form}.querySelector('[name=test_password]').classList.contains('is-masked')`), false);
  assert.equal(await page.evaluate("document.querySelector('.js-show-password').getAttribute('aria-pressed')"), "true");
  // Nunca un campo de contraseña ni un formulario: el navegador no ofrece guardarla
  assert.equal(await page.evaluate("document.querySelectorAll('#password-test input[type=password], #password-test form').length"), 0);
  // Las reglas de la página, aunque no estén guardadas: marcar «una mayúscula» y probar otra vez
  await page.evaluate("document.querySelector('form.settings-form input[name=password_require][value=upper]').click()");
  await page.evaluate(`${form}.querySelector('.js-try').click()`);
  await page.waitFor("document.querySelector('.password-test-summary').textContent.startsWith('Se rechazaría')");
  assert.match(await page.evaluate("document.querySelector('.password-checks li.is-bad').textContent"), /mayúscula/);
  // Esa regla, «sin guardar»; su enlace abre su pestaña (Reglas) con el campo
  await page.waitFor("!document.querySelector('.pw-rules li[data-field=password_require] .pw-unsaved').hidden");
  assert.ok(await page.evaluate("document.querySelector('.pw-rules li[data-field=password_min_length] .pw-unsaved').hidden"));
  await page.evaluate("document.querySelector('.pw-rules li[data-field=password_require] a').click()");
  await page.waitFor("document.getElementById('f-security-password_require').closest('.tab-panel').getClientRects().length > 0");
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Probar')).click()");
  // Sin la regla del nombre de usuario, el campo del usuario no sale
  await page.evaluate("document.querySelector('form.settings-form input[name=password_reject_username]').click()");
  assert.equal(await page.evaluate("getComputedStyle(document.querySelector('.js-test-username')).display"), "none");
  noErrors(page);
});

test("contraseñas: «Cambiar la programación…» del desplegable de Vulnerabilidades e Integridad va sin recargar", async () => {
  for (const [name, anchor] of [["vulnerabilities", "f-schedule-dependency_check"], ["integrity", "task-integrity_check"]]) {
    await page.go(`${BASE}/admin/settings/${name}`);
    await page.evaluate("window.__samePage = true");
    await page.evaluate(`(() => { const a = document.querySelector('.btn-split-menu a[href$="#${anchor}"]'); a.closest('details').open = true; a.click(); })()`);
    await page.waitFor("location.pathname.endsWith('/admin/settings/maintenance')");
    assert.equal(await page.evaluate("window.__samePage"), true, `${name}: la página no se recargó`);
  }
  noErrors(page);
});

test("apariencia: las zonas de soltar el logo y las fotos (data-dropzone de admin/forms/dropzone.js) esconden su botón Subir", async () => {
  await page.go(`${BASE}/admin/settings/appearance`);
  for (const form of ["logo-upload", "login-image-upload", "share-image-upload"]) {
    assert.ok(await page.evaluate(`document.querySelector('[data-dropzone-submit][form=${form}]').hidden`), form);
  }
  noErrors(page);
});

test("contraseñas: la lista de comunes sin recargar: subir una y volver a la predeterminada (con su pregunta)", async () => {
  await page.go(`${BASE}/admin/settings/passwords`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Rechazadas')).click()");
  await page.evaluate("window.__samePage = true");
  // Subir: elegir el fichero en la franja (data-dropzone, de un formulario oculto con form=) lo envía solo; su botón
  // (el de sin JavaScript) no se ve
  assert.ok(await page.evaluate("document.querySelector('#common-list button[form=pw-list-upload]').hidden"));
  await page.evaluate(`(() => {
    const input = document.querySelector('#common-list [data-dropzone] input[type=file]');
    const dt = new DataTransfer();
    dt.items.add(new File(['Mi-Clave-De-Empresa1\\n'], 'lista.txt', { type: 'text/plain' }));
    input.files = dt.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('1 contraseñas'))");
  await page.waitFor("document.querySelector('#common-list').textContent.includes('Actualizada el')");
  // Volver a la predeterminada: un botón de fuera (form_button) que pregunta antes, y tampoco recarga
  await page.evaluate("document.querySelector('#common-list button[formaction$=\"/list/reset\"]').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Se vuelve a usar la lista predeterminada'))");
  await page.waitFor("document.querySelector('#common-list').textContent.includes('La que viene con StorageWeb')");
  // Las direcciones, una por fila (el fichero y el servidor), con copiar y quitar
  const rows = "[...document.querySelectorAll('.tags.is-rows .tag.is-row')]";
  assert.ok(await page.evaluate(`${rows}.length >= 1 && ${rows}.every((r) => r.querySelector('.tag-copy') && r.querySelector('.tag-remove:not(.tag-copy)'))`));
  assert.match(await page.evaluate(`${rows}[0].title`), /^https:\/\//);
  // Descargar ahora: la tarea, con el modal de siempre (aquí sin internet: acaba diciendo que no se pudo descargar)
  await page.evaluate("document.querySelector('#common-list button[form=pw-list-download]').click()");
  const modal = "document.querySelector('dialog.job-modal[open]')";
  await page.waitFor(`!!${modal} && ${modal}.querySelector('.jm-title').textContent.includes('Lista de contraseñas comunes')`);
  await page.waitFor(`!${modal}.classList.contains('is-running')`, 15000);
  await page.evaluate(`[...${modal}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  assert.equal(await page.evaluate("window.__samePage"), true, "la página no se recargó");
  // «Cambiar la programación…»: a Mantenimiento sin recargar, con la tarea a la vista (su pestaña abierta)
  await page.evaluate("document.querySelector('#common-list a[href$=\"#f-schedule-password_list\"]').click()");
  await page.waitFor("location.pathname.endsWith('/admin/settings/maintenance')");
  await page.waitFor("(() => { const f = document.getElementById('f-schedule-password_list'); return !!f && !!f.closest('.tab-panel:not([hidden])') && f.getClientRects().length > 0; })()");
  assert.equal(await page.evaluate("window.__samePage"), true, "la página no se recargó");
  noErrors(page);
});

test("roles, vista Paneles: elegir, pestañas, guardar, la estrella y borrar sin recargar la página", async () => {
  // Tres roles, creados como lo haría el formulario de Nuevo rol
  await page.go(`${BASE}/admin/access/roles/list`);
  await page.evaluate(`(async () => {
    const csrf = document.querySelector('input[name=_csrf]').value;
    for (const label of ['Alfa', 'Beta', 'Gamma']) {
      const body = new URLSearchParams({ _csrf: csrf, label, permissions: 'download' });
      await fetch('/admin/access/roles/new', { method: 'POST', body });
    }
  })()`);
  await page.go(`${BASE}/admin/access/roles/panel?r=alfa`);
  await page.evaluate("window.__sinRecargar = true");
  const kept = "window.__sinRecargar === true";
  // Elegir otro en la lista
  await page.evaluate("[...document.querySelectorAll('.md-list .md-item')].find((a) => a.textContent.includes('Gamma')).click()");
  await page.waitFor("document.querySelector('.md-detail .md-title').textContent.trim() === 'Gamma'");
  assert.ok(await page.evaluate(kept), "elegir no recarga");
  assert.match(await page.evaluate("location.search"), /r=gamma/);
  // Pestaña Permisos y guardar
  await page.evaluate("[...document.querySelectorAll('.md-detail .tabs a')].find((a) => a.textContent.startsWith('Permisos')).click()");
  await page.waitFor("!!document.querySelector('#role-tab-form input[value=upload]')");
  await page.evaluate("document.querySelector('#role-tab-form input[value=upload]').click(); document.querySelector('button[form=role-tab-form]').click()");
  await page.waitFor("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Cambios guardados'))");
  assert.ok(await page.evaluate("document.querySelector('#role-tab-form input[value=upload]').checked"));
  assert.ok(await page.evaluate(kept), "guardar no recarga");
  // La estrella: Gamma pasa a ser el de las cuentas nuevas
  await page.evaluate("document.querySelector('.md-detail .role-title button.role-star').click()");
  await page.waitFor("!!document.querySelector('.md-detail .role-title .role-star.is-on')");
  assert.ok(await page.evaluate(kept), "la estrella no recarga");
  // Borrar Beta: el modal propio y fuera de la lista, sin recargar
  await page.evaluate("[...document.querySelectorAll('.md-list .md-item')].find((a) => a.textContent.includes('Beta')).click()");
  await page.waitFor("document.querySelector('.md-detail .md-title').textContent.trim() === 'Beta'");
  await page.evaluate("[...document.querySelectorAll('.md-detail button.btn-danger')].find((b) => b.textContent.includes('Borrar')).click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("![...document.querySelectorAll('.md-list .md-item')].some((a) => a.textContent.includes('Beta'))");
  assert.ok(await page.evaluate(kept), "borrar no recarga");
  // Atrás vuelve a la ficha anterior, también sin recargar
  await page.evaluate("history.back()");
  await page.waitFor("location.search.includes('r=beta') || location.search.includes('r=gamma')");
  assert.ok(await page.evaluate(kept));
  noErrors(page);
});

test("usuarios y grupos, vista Paneles: elegir y cambiar de pestaña sin recargar; lo que usa JavaScript sigue funcionando", async () => {
  await page.go(`${BASE}/admin/users/panel`);
  await page.evaluate("window.__sinRecargar = true");
  const kept = "window.__sinRecargar === true";
  // Elegir a ana: su ficha, con el selector de carpetas («Examinar») y la barra de uso puestos por el JavaScript
  // (por el nombre de usuario exacto: «Juan Pérez», importado antes, también contiene «an»)
  await page.evaluate("[...document.querySelectorAll('.md-list .md-item')].find((a) => a.querySelector('.md-item-text .muted').textContent.trim() === 'ana').click()");
  await page.waitFor("document.querySelector('.md-detail .user-account code')?.textContent.trim() === 'ana'");
  assert.ok(await page.evaluate(kept), "elegir una persona no recarga");
  assert.ok(await page.evaluate("!!document.querySelector('.md-detail input[name=home_path]').closest('.path-field').querySelector('.path-browse')"),
            "Examinar en el campo de la carpeta personal");
  // Pestaña Grupos y vuelta a Perfil; guardar el perfil
  await page.evaluate("[...document.querySelectorAll('.md-detail .tabs a')].find((a) => a.textContent.startsWith('Grupos')).click()");
  await page.waitFor("location.search.includes('tab=groups')");
  await page.evaluate("[...document.querySelectorAll('.md-detail .tabs a')].find((a) => a.textContent.startsWith('Perfil')).click()");
  await page.waitFor("!!document.querySelector('.md-detail input[name=display_name]')");
  await page.evaluate("document.querySelector('.md-detail input[name=display_name]').value = 'Ana Pruebas'; [...document.querySelectorAll('.md-detail button')].find((b) => b.textContent.includes('Guardar')).click()");
  await page.waitFor("document.querySelector('.md-detail .md-title').textContent.trim() === 'Ana Pruebas'");
  assert.ok(await page.evaluate(kept), "guardar el perfil no recarga");
  assert.ok(await page.evaluate("!!document.querySelector('.md-detail .path-browse')"), "Examinar sigue tras guardar");

  // Grupos: dos, creados como en Nuevo grupo
  await page.evaluate(`(async () => {
    const csrf = document.querySelector('input[name=_csrf]').value;
    for (const name of ['ventas', 'compras']) {
      await fetch('/admin/groups/new', { method: 'POST', body: new URLSearchParams({ _csrf: csrf, label: name }) });
    }
  })()`);
  // Nuevo grupo: «Añadir miembro» busca personas y la elegida pasa a la lista («Quitar»), sin crear nada aún; un clic
  // en el buscador (que se queda con el foco) vuelve a abrirlo para añadir otra
  await page.go(`${BASE}/admin/groups/new`);
  // Crear sin nombre: no se envía y el campo queda marcado («Obligatorio.» debajo) hasta que se escribe
  await page.evaluate("window.__noEnviado = true; document.querySelector('form.card button[type=submit]').click()");
  await page.waitFor("!!document.querySelector('label.is-missing input[name=label]')");
  assert.equal(await page.evaluate("document.querySelector('label.is-missing .field-missing').textContent"), "Obligatorio.");
  assert.ok(await page.evaluate("window.__noEnviado === true"), "sin nombre no se envía");
  await page.evaluate("const l = document.querySelector('input[name=label]'); l.value = 'Obra'; l.dispatchEvent(new Event('input', { bubbles: true }))");
  await page.waitFor("!document.querySelector('label.is-missing')");
  await page.evaluate("const i = document.querySelector('#new-group-member'); i.focus(); i.value = 'luis'; i.dispatchEvent(new Event('input', { bubbles: true }))");
  await page.waitFor("!!document.querySelector('.combo-opt:not(.is-done)')");
  await page.evaluate("document.querySelector('.combo-opt:not(.is-done)').dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); document.querySelector('.combo-opt:not(.is-done)').click()");
  await page.waitFor("document.querySelectorAll('.picked-member input[name=members]').length === 1");
  assert.equal(await page.evaluate("document.querySelector('#new-group-member').value"), "", "el buscador queda vacío");
  assert.ok(await page.evaluate("!document.querySelector('#new-group-member').name"), "lo escrito no se envía");
  assert.ok(await page.evaluate("document.querySelector('.combo-menu').hidden"), "elegir cierra el desplegable");
  await page.evaluate("document.querySelector('#new-group-member').click()");
  await page.waitFor("!document.querySelector('.combo-menu').hidden && !!document.querySelector('.combo-opt')");
  await page.evaluate("document.querySelector('.picked-member [data-unpick]').click()");
  await page.waitFor("!document.querySelector('.picked-member')");

  await page.go(`${BASE}/admin/groups/panel`);
  await page.evaluate("window.__sinRecargar = true");
  await page.evaluate("[...document.querySelectorAll('.md-list .md-item')].find((a) => a.textContent.includes('ventas')).click()");
  await page.waitFor("document.querySelector('.md-detail').textContent.includes('ventas') && location.search.includes('g=')");
  assert.ok(await page.evaluate(kept), "elegir un grupo no recarga");
  noErrors(page);
});

test("cambiar la contraseña de otra cuenta en un modal: el error sale dentro y al acertar se cierra con un aviso", async () => {
  const LUIS = "document.querySelector('a[data-password-modal][aria-label$=\" luis\"]')";
  const field = (name) => `document.querySelector('dialog.password-modal input[name=${name}]')`;
  await page.go(`${BASE}/admin/users`);
  await page.evaluate("window.sinRecargar = true");
  await page.evaluate(`${LUIS}.click()`);
  await page.waitFor("document.querySelector('dialog.password-modal[open]')");
  assert.match(await page.evaluate("document.querySelector('dialog.password-modal .sw-modal-title').textContent"), /luis/);
  // El medidor también en el modal (llega después: SW.onWire), con las reglas de luis
  await page.waitFor("!document.querySelector('dialog.password-modal .pw-meter').hidden");
  assert.ok(await page.evaluate("!!document.querySelector('dialog.password-modal .pw-meter[data-user]')"));
  // Dos que no coinciden: el error se ve en el modal, que sigue abierto
  await page.evaluate(`${field("password")}.value = 'Una-Clave-Larga-2026'; ${field("repeat_password")}.value = 'Otra-Distinta-2026'`);
  await page.evaluate("document.querySelector('dialog.password-modal button[type=submit]').click()");
  await page.waitFor("!document.querySelector('dialog.password-modal .js-password-error').hidden");
  assert.match(await page.evaluate("document.querySelector('dialog.password-modal .js-password-error').textContent"),
    /no coinciden/);
  // El 400 de esa respuesta (es un error de validación, como en los demás formularios JSON) lo anota el navegador en la
  // consola: es el esperado, se quita y cualquier otro sigue haciendo fallar el test
  const expected = page.errors.findIndex((e) => / 400 .*\/password$/.test(e));
  assert.notEqual(expected, -1);
  page.errors.splice(expected, 1);
  // Una buena: se cierra, sale el aviso y la página no se ha recargado
  await page.evaluate(`${field("repeat_password")}.value = 'Una-Clave-Larga-2026'`);
  await page.evaluate("document.querySelector('dialog.password-modal button[type=submit]').click()");
  await page.waitFor("!document.querySelector('dialog.password-modal')");
  await page.waitFor("[...document.querySelectorAll('.toast-text')].some((t) => t.textContent.includes('luis'))");
  assert.equal(await page.evaluate("window.sinRecargar"), true);
  // Desde Paneles también (sin que el panel cargue la página de la contraseña) y Esc lo cierra
  await page.go(`${BASE}/admin/users/panel`);
  await page.evaluate("[...document.querySelectorAll('.md-list a')].find((a) => a.textContent.includes('luis')).click()");
  await page.waitFor("document.querySelector('.md-detail a[data-password-modal]')");
  await page.evaluate("document.querySelector('.md-detail a[data-password-modal]').click()");
  await page.waitFor("document.querySelector('dialog.password-modal[open]')");
  assert.ok(await page.evaluate("location.pathname.endsWith('/admin/users/panel')"));
  for (const type of ["rawKeyDown", "keyUp"]) {
    await page.send("Input.dispatchKeyEvent", { type, key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  }
  await page.waitFor("!document.querySelector('dialog.password-modal')");
  noErrors(page);
});

test("alta de usuario y probador de contraseñas: el medidor con el nombre que se escribe y Generar", async () => {
  await page.go(`${BASE}/admin/users/new`);
  await page.waitFor("!document.querySelector('.pw-meter').hidden");
  await page.evaluate(`(() => {
    const name = document.querySelector('input[name=username]'); name.value = 'mariano';
    name.dispatchEvent(new Event('input', { bubbles: true }));
    const pw = document.querySelector('[data-password-new]'); pw.value = 'mariano-Clave-26!';
    pw.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("[...document.querySelectorAll('.pw-meter-rules .is-bad')].some((li) => /nombre de usuario/.test(li.textContent))");
  await page.evaluate("document.querySelector('.js-pw-generate').click()");
  await page.waitFor("document.querySelector('.pw-meter .pw-strength').classList.contains('is-s4')");
  assert.ok(await page.evaluate(`document.querySelector('[data-password-new]').value ===
    document.querySelector('[data-password-repeat]').value`));
  // El probador: Generar con las reglas de la página, ya probada y con su barra
  await page.go(`${BASE}/admin/settings/passwords`);
  // En tiempo real, sin pulsar «Probar»
  await page.evaluate(`(() => { const i = document.querySelector('input[name=test_password]'); i.value = 'abc';
    i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("document.querySelector('.password-test-result .pw-strength').classList.contains('is-s0')");
  await page.evaluate(`(() => { const i = document.querySelector('input[name=test_password]'); i.value = 'Tr4n-qu1L0!casa-larga';
    i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor("!document.querySelector('.password-test-result .pw-strength').classList.contains('is-s0')");
  await page.evaluate("document.querySelector('.password-test-form .js-generate').click()");
  await page.waitFor("!document.querySelector('.password-test-result').hidden");
  await page.waitFor("document.querySelector('.password-test-result .pw-strength').classList.contains('is-s4')");
  assert.ok(await page.evaluate("document.querySelector('input[name=test_password]').value.length >= 20"));
  noErrors(page);
});

test("bloqueos: la escalera de una cuenta sigue a los valores del formulario, sin guardar", async () => {
  await page.go(`${BASE}/admin/settings/security`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Reglas')).click()");
  const last = "[...document.querySelectorAll('.blk-steps li')].pop()";
  await page.waitFor(`!document.querySelector('[data-ladder]').hidden && /Fallo 20/.test(${last}.textContent)`);
  assert.match(await page.evaluate("document.querySelector('.blk-steps li').textContent"), /Fallos 1–2.*sin espera/);
  await page.evaluate(`(() => { const i = document.querySelector('input[name=account_lockout_failures]'); i.value = '10';
    i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await page.waitFor(`/Fallo 10/.test(${last}.textContent) && /bloqueada 15 min/.test(${last}.textContent)`);
  assert.match(await page.evaluate("document.querySelector('.blk-ladder-note').textContent"), /Una dirección: al fallo 5/);
  // Descartar: vuelve a la de lo guardado (con borradores de otras páginas, antes pregunta si se descartan todos)
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  await page.waitFor(`!!document.querySelector('dialog.sw-modal[open]') || /Fallo 20/.test(${last}.textContent)`);
  if (await page.evaluate("!!document.querySelector('dialog.sw-modal[open]')")) {
    await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  }
  await page.waitFor(`/Fallo 20/.test(${last}.textContent)`);
  noErrors(page);
});

test("bloqueos: la caja de añadir avisa mientras se escribe y las estadísticas de una dirección se abren en una ventana", async () => {
  await page.go(`${BASE}/admin/settings/security`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Bloqueadas')).click()");
  const input = "document.querySelector('#ip-rules input[name=network]')";
  const button = "document.querySelector('#ip-rules form.add-box button[type=submit]')";
  // La dirección de este navegador: no se puede bloquear (aviso en rojo y el botón desactivado)
  const mine = await page.evaluate("document.querySelector('#ip-rules .foot-note').textContent.match(/: ([0-9a-f.:]+)\\./)[1]");
  await page.evaluate(`${input}.focus()`);
  await page.send("Input.insertText", { text: mine });
  await page.waitFor(`!!document.querySelector('#ip-rules .add-box-notes li.is-bad') && ${button}.disabled`);
  // Otra: se puede, y dice que la tuya no está en ella
  await page.evaluate(`(() => { const i = ${input}; i.value = ''; i.focus(); })()`);
  await page.send("Input.insertText", { text: "192.0.2.77" });
  await page.waitFor(`!!document.querySelector('#ip-rules .add-box-notes li.is-ok') && !${button}.disabled`);
  await page.evaluate(`${button}.click()`);
  const row = "[...document.querySelectorAll('#ip-rules tbody tr')].find((r) => r.textContent.includes('192.0.2.77'))";
  await page.waitFor(`!!(${row})`);
  // Sus estadísticas, en el modal de solo mirar
  await page.evaluate(`${row}.querySelector('[data-ip-stats]').click()`);
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] .ip-stats')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open]').textContent"), /Estadísticas de 192\.0\.2\.77/);
  // Otro periodo: renueva la ventana, sin cerrarla
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] .ip-stats .segment')].find((b) => b.textContent === 'Todo').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .ip-stats .segment.active')?.textContent === 'Todo'");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  // Cuánto dura: el reloj de la fila abre su ventana; «Siempre» y lo cambia, sin recargar
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate(`${row}.querySelector('[data-duration]').click()`);
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] input[name=duration]')");
  await page.evaluate("(() => { const d = document.querySelector('dialog.sw-modal[open]'); d.querySelector('input[name=duration][value=\"0\"]').click(); d.querySelector('button[value=ok]').click(); })()");
  await page.waitFor("/hasta que una persona administradora/.test(document.querySelector('.toast')?.textContent || '')");
  await page.waitFor(`!!(${row})`);
  await page.evaluate(`${row}.querySelector('form:last-of-type button').click()`);
  // Desbloquear pide el motivo en su ventana (qué se desbloquea, respuestas rápidas): vacío lo vuelve a pedir; con
  // una respuesta rápida, desbloquea
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] [data-reason-text]')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open] .unban-facts').textContent"), /Bloqueada desde/);
  assert.ok(await page.evaluate("document.querySelector('dialog.sw-modal[open]').classList.contains('is-warn')"), "la raya naranja");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] [data-reason-missing]:not([hidden])')");
  await page.evaluate("(() => { const d = document.querySelector('dialog.sw-modal[open]'); d.querySelector('[data-reason-chip]').click(); d.querySelector('button[value=ok]').click(); })()");
  await page.waitFor(`!(${row})`);
  noErrors(page);
});

test("bloqueos: quitar una dirección de las permitidas pregunta antes, y sin recargar", async () => {
  await page.go(`${BASE}/admin/settings/security`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Permitidas')).click()");
  await page.evaluate("window.__misma = 1");
  await page.evaluate(`(() => { const f = document.querySelector('#ip-allow form.add-box');
    f.querySelector('input[name=network]').value = '10.9.9.0/24'; f.querySelector('button[type=submit]').click(); })()`);
  const row = "[...document.querySelectorAll('#ip-allow tbody tr')].find((r) => r.textContent.includes('10.9.9.0/24'))";
  await page.waitFor(`!!(${row})`);
  // Exportar: el desplegable, a la derecha del paginador, en línea con «Por página» (misma altura y alto, el hueco de
  // siempre: «fieldset details» no le pone margen); abre CSV y JSON sin salirse de la ventana
  const line = await page.evaluate(`(() => { const s = document.querySelector('#ip-allow nav.pager-allows-top select').getBoundingClientRect();
    const e = document.querySelector('#ip-allow details.export-menu summary').getBoundingClientRect();
    return { top: Math.round(e.top - s.top), height: Math.round(e.height - s.height), gap: Math.round(e.left - s.right) }; })()`);
  assert.deepEqual(line, { top: 0, height: 0, gap: 12 });
  await page.evaluate("document.querySelector('#ip-allow details.export-menu summary').click()");
  const menu = await page.evaluate(`(() => { const b = document.querySelector('#ip-allow details.export-menu[open] .popover-body');
    const r = b.getBoundingClientRect(); return { n: b.querySelectorAll('a').length, inside: r.left >= 0 && r.right <= innerWidth }; })()`);
  assert.deepEqual(menu, { n: 2, inside: true });
  await page.evaluate("document.querySelector('#ip-allow details.export-menu').open = false");
  await page.evaluate(`${row}.querySelector('form:last-of-type button').click()`);
  await page.waitFor("/de las permitidas/.test(document.querySelector('dialog.sw-modal[open]')?.textContent || '')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open] .unban-facts').textContent"), /Permitida desde/);
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor(`!(${row})`);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  noErrors(page);
});

test("ubicaciones: cambiar solo una opción (Búsqueda) cuenta como cambio sin guardar", async () => {
  // Las opciones cuentan por cuál está marcada, no por su valor (SW.formState, admin/forms.js): antes, cambiar solo
  // «Búsqueda» no marcaba la ficha ni pedía confirmación al salir
  await page.go(`${BASE}/admin/storage/new?type=sftp`);
  await page.waitFor("!!document.querySelector('#loc-form input[name=search]')");
  const changed = "document.querySelector('.loc-edit').classList.contains('is-changed')";
  assert.equal(await page.evaluate(changed), false);
  const pick = (value) => page.evaluate(`(() => { const r = document.querySelector('#loc-form input[name=search][value=${value}]');
    r.click(); r.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const before = await page.evaluate("document.querySelector('#loc-form input[name=search]:checked').value");
  await pick(before === "off" ? "names" : "off");
  await page.waitFor(changed);
  await pick(before);
  await page.waitFor(`!(${changed})`);
  noErrors(page);
});

test("bloqueos: cada aviso de la pestaña Avisos lleva a su fila de Notificaciones, con su pestaña abierta", async () => {
  await page.go(`${BASE}/admin/settings/security`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Avisos')).click()");
  await page.evaluate("document.querySelector('a[href$=\"#nev-ip_banned\"]').click()");
  // La fila se ve, y dentro de su pestaña: antes de que forms.js monte las pestañas se ven todos los paneles (sin
  // ninguna marcada), así que se espera a la pestaña, no solo a la fila (en el CI, más lento, se adelantaba)
  await page.waitFor("location.pathname === '/admin/settings/notifications' && !!document.getElementById('nev-ip_banned')?.offsetParent"
                     + " && /Qué se avisa/.test(document.querySelector('button.tab[aria-selected=true]')?.textContent || '')");
  assert.match(await page.evaluate("document.querySelector('button.tab[aria-selected=true]')?.textContent || ''"), /Qué se avisa/);
  assert.ok(await page.evaluate("!!document.getElementById('nev-ip_banned').offsetParent"), "la fila, dentro de su pestaña abierta");
  noErrors(page);
});

test("aplicaciones y API: probar la unidad de red contesta en su sitio, sin recargar", async () => {
  await page.go(`${BASE}/admin/settings/clients`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Unidad de red')).click()");
  await page.evaluate("window.__misma = 1");
  await page.evaluate("[...document.querySelectorAll('#apps-drive button')].find((b) => /Probar la conexión/.test(b.textContent)).click()");
  await page.waitFor("/Probada hace/.test(document.getElementById('apps-drive-check')?.textContent || '')");
  assert.match(await page.evaluate("document.getElementById('apps-drive-check').textContent"), /contesta/);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  // Las redes desde las que se puede usar: una e Intro, como etiqueta
  const box = "document.querySelector('input[name=webdav_networks]').parentElement.querySelector('input:not([name])')";
  await page.evaluate(`${box}.focus()`);
  await page.send("Input.insertText", { text: "10.0.0.0/8" });
  await page.press("Enter");
  await page.waitFor("document.querySelector('input[name=webdav_networks]').value === '10.0.0.0/8'");
  noErrors(page);
});

test("ajustes y operaciones sin recargar la web entera: bloquear y desbloquear una IP, cambiar de página", async () => {
  await page.go(`${BASE}/admin/settings/security`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Bloqueadas')).click()");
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

test("un borrador no pisa lo que se guardó después por otro lado (registrar una aplicación, otra pestaña…)", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  const set = (name, value) => `(() => { const i = document.querySelector('[name=${name}]'); i.value = '${value}';
    i.dispatchEvent(new Event('input', {bubbles: true})); i.dispatchEvent(new Event('change', {bubbles: true})); })()`;
  await page.evaluate(set("notify_remind_hours", "48"));
  await page.evaluate(set("notify_language", "en"));
  await page.waitFor("document.querySelectorAll('form .is-dirty').length === 2");
  // Por detrás (como el registro en Entra ID, que guarda solo): otro valor guardado en uno de los dos campos
  const saved = await page.evaluate(`(async () => {
    const data = new FormData(document.querySelector('form.settings-form'));
    data.set('notify_remind_hours', '12'); data.set('notify_language', '');
    const r = await fetch(location.pathname, {method: 'POST', body: data, redirect: 'manual'});
    return r.type === 'opaqueredirect' || r.status === 302; })()`);
  assert.ok(saved, "guardado por detrás");
  await page.go(`${BASE}/admin/settings/files`);
  await page.go(`${BASE}/admin/settings/notifications`);
  await page.waitFor("!!document.querySelector('[name=notify_remind_hours]')");
  assert.equal(await page.evaluate("document.querySelector('[name=notify_remind_hours]').value"), "12",
    "el campo cambiado en el servidor enseña lo guardado");
  assert.equal(await page.evaluate("document.querySelector('[name=notify_language]').value"), "en",
    "lo demás del borrador sigue");
  assert.equal(await page.evaluate("document.querySelectorAll('form .is-dirty').length"), 1);
  // Lo deja como estaba: descarta el borrador y vuelve a guardar las 24 h de serie
  await page.evaluate(`(async () => {
    localStorage.removeItem('sw-drafts:' + SW.csrf);
    const data = new FormData(document.querySelector('form.settings-form'));
    data.set('notify_remind_hours', '24'); data.set('notify_language', '');
    await fetch(location.pathname, {method: 'POST', body: data, redirect: 'manual'}); })()`);
  noErrors(page);
});

test("Entra ID: registrar la aplicación abre su modal en la tarjeta (sin ir a otra página) y vuelve a lo de serie", async () => {
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("window.__misma = 1");
  // Con la aplicación ya configurada (este servidor), «Registrar» no sale
  assert.ok(await page.evaluate(`!document.querySelector('.state-actions [data-device-setup=entra-register-setup-${ENTRA}]')`));
  // El modal, como lo abre su botón (sin aplicación configurada)
  await page.evaluate(`(() => { const a = document.createElement('a'); a.href = '#'; a.id = 'opener-test';
    a.dataset.deviceSetup = 'entra-register-setup-${ENTRA}'; document.querySelector('.state-actions').appendChild(a); })()`);
  const opener = "document.getElementById('opener-test')";
  await page.evaluate(`${opener}.click()`);
  await page.waitFor(`document.getElementById('entra-register-setup-${ENTRA}').open`);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin ir a otra página");
  const name = `document.querySelector('#entra-register-setup-${ENTRA} [name=app_name]')`;
  const serie = await page.evaluate(`${name}.value`);
  assert.ok(serie && await page.evaluate(`!!document.querySelector('#entra-register-setup-${ENTRA} [name=app_roles]')`));
  await page.evaluate(`${name}.value = 'Otra cosa'`);
  await page.evaluate(`document.querySelector('#entra-register-setup-${ENTRA} [data-close-dialog]').click()`);
  await page.evaluate(`${opener}.click()`);
  await page.waitFor(`document.getElementById('entra-register-setup-${ENTRA}').open`);
  assert.equal(await page.evaluate(`${name}.value`), serie, "cada vez, lo de serie");
  await page.evaluate(`document.getElementById('entra-register-setup-${ENTRA}').close()`);
  noErrors(page);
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

test("modo Cuenta guardado: cambiar «Enviar a» saca la barra de guardar", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  const save = (method, auth) => page.evaluate(`(async () => {
    const data = new FormData(document.querySelector('form.settings-form'));
    data.set('email_method', '${method}'); data.set('email_graph_auth', '${auth}'); data.set('email_signin_app', 'public');
    const r = await fetch(location.pathname, {method: 'POST', body: data, redirect: 'manual'});
    return r.type === 'opaqueredirect' || r.status === 302; })()`);
  assert.ok(await save("graph", "user"), "guardado en modo cuenta");
  await page.go(`${BASE}/admin/settings/notifications`);
  assert.ok(await page.evaluate("document.querySelector('input[name=email_graph_auth][value=user]').checked"));
  const to = "document.querySelector('[name=email_to]').nextElementSibling.querySelector('.tags-input')";
  await page.evaluate(`(() => { const i = ${to}; i.value = 'ops@example.com';
    i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); })()`);
  await page.waitFor("document.querySelectorAll('form .is-dirty').length > 0");
  await page.waitFor("!document.querySelector('[data-save-bar]').classList.contains('is-idle')");
  // Lo deja como estaba
  await page.evaluate("localStorage.removeItem('sw-drafts:' + SW.csrf)");
  assert.ok(await save("smtp", "app"));
  noErrors(page);
});

test("F5 enseña lo guardado: ni lo elegido sin guardar ni un campo cambiado se quedan al recargar", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  // La tarjeta del modo cuenta es un ajuste: elegirla es un cambio sin guardar
  const own = "document.querySelector('input[name=email_signin_app][value=own]')";
  await page.evaluate(`${own}.click()`);
  assert.ok(await page.evaluate(`${own}.checked`));
  await page.waitFor("document.querySelectorAll('form .is-dirty').length > 0");
  // Y un campo del formulario cambiado sin guardar
  await page.evaluate(`(() => { const i = document.querySelector('[name=notify_remind_hours]'); i.value = '7';
    i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  // F5 de verdad (la recarga del navegador, que restaura lo que había en los campos; location.reload() no lo hace)
  await page.markPrevious();
  await page.send("Page.reload", {});
  await page.newDocument();
  await page.waitFor("!!document.querySelector('[name=notify_remind_hours]')");
  assert.ok(await page.evaluate("document.querySelector('input[name=email_signin_app][value=public]').checked"), "lo guardado");
  assert.equal(await page.evaluate("document.querySelector('[name=notify_remind_hours]').value"), "24");
  assert.equal(await page.evaluate("document.querySelectorAll('form .is-dirty').length"), 0);
  noErrors(page);
});

test("la notificación de prueba se envía sin recargar la página y su resultado sale como aviso", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  await page.evaluate("window.__misma = 1");
  // Teams sin configurar: sin botón de prueba (no tendría con qué enviar); su formulario, si se envía, lo dice en un
  // aviso y la página es la misma
  assert.ok(await page.evaluate("!document.querySelector('button[form=notify-test-teams]')"), "sin botón hasta configurarlo");
  await page.evaluate("document.getElementById('notify-test-teams').requestSubmit()");
  await page.waitFor("!!document.querySelector('.toast-error')");
  assert.match(await page.evaluate("document.querySelector('.toast-error').textContent"), /todavía no está configurado/);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  // «Enviar a» son etiquetas de correo: una dirección con Intro se añade; algo que no lo es, no
  const to = "document.querySelector('[name=email_to]').nextElementSibling.querySelector('.tags-input')";
  assert.ok(await page.evaluate(`!!${to} && ${to}.getAttribute('role') === 'combobox'`), "con buscador");
  // Buscar por el nombre: el desplegable ofrece la cuenta con su dirección; elegirla la añade
  await page.evaluate(`(() => { const i = ${to}; i.focus(); i.value = 'luis'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor("[...document.querySelectorAll('.tags .combo-menu:not([hidden]) .combo-opt')].some((o) => o.textContent.includes('luis@example.com'))", 10000);
  await page.evaluate("[...document.querySelectorAll('.tags .combo-menu .combo-opt')].find((o) => o.textContent.includes('luis@example.com')).click()");
  assert.match(await page.evaluate("document.querySelector('[name=email_to]').value"), /luis@example\.com/);
  // El remitente, un campo suelto: también busca, y lo buscado nunca va en la URL (es un POST)
  const sender = "document.querySelector('[name=email_sender]')";
  await page.evaluate(`(() => { const i = ${sender}; i.focus(); i.value = 'gil'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  await page.waitFor(`!!${sender}.closest('.combo-holder').querySelector('.combo-menu:not([hidden]) .combo-opt')`, 10000);
  await page.evaluate(`${sender}.closest('.combo-holder').querySelector('.combo-opt').click()`);
  assert.equal(await page.evaluate(`${sender}.value`), "luis@example.com");
  const typeIn = (text) => page.evaluate(`(() => { const i = ${to}; i.value = ${JSON.stringify(text)};
    i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return i.validationMessage; })()`);
  assert.equal(await typeIn("ops@example.com"), "");
  assert.match(await page.evaluate("document.querySelector('[name=email_to]').value"), /ops@example\.com/);
  assert.match(await typeIn("noesuncorreo"), /no es una dirección de correo/);
  // Escribir para buscar no esconde las que ya están (en las de correo, lo escrito es un nombre, no un filtro)
  await page.evaluate(`(() => { const i = ${to}; i.value = 'zz'; i.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  assert.ok(await page.evaluate("[...document.querySelector('[name=email_to]').nextElementSibling.querySelectorAll('.tag')].every((x) => !x.hidden)"));
  // «Chats» de Telegram, también etiquetas: un número o @canal con Intro; otra cosa, no
  const chats = "document.querySelector('[name=telegram_chats]').nextElementSibling.querySelector('.tags-input')";
  const chatIn = (text) => page.evaluate(`(() => { const i = ${chats}; i.value = ${JSON.stringify(text)};
    i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return i.validationMessage; })()`);
  assert.equal(await chatIn("-1001234567890"), "");
  assert.match(await page.evaluate("document.querySelector('[name=telegram_chats]').value"), /-1001234567890/);
  assert.match(await chatIn("hola mundo"), /no es un chat/);
  await page.evaluate(`(() => { ${chats}.value = ''; })()`);
  await page.evaluate(`(() => { ${to}.value = ''; ${sender}.value = ''; localStorage.removeItem('sw-drafts:' + SW.csrf); })()`);
  // Renovar una parte con un selector que lleva comas dentro (:is(a, b)): la de ese campo, sin tocar lo demás
  await page.evaluate("document.querySelector('[name=email_sender]').closest('label').__vieja = 1");
  await page.evaluate("SW.swapParts(':is(label, .field):has(#f-notifications-email-sender)')");
  await page.waitFor("!document.querySelector('[name=email_sender]').closest('label').__vieja");
  assert.equal(await page.evaluate("window.__misma"), 1);
  // Probar la conexión de Microsoft 365 (aquí, sin configurar): el resultado en una línea, renovada sin recargar
  await page.evaluate("document.getElementById('m365-check-form').requestSubmit()");
  await page.waitFor("!!document.querySelector('#notify-email-state [data-check-result]')");
  assert.equal(await page.evaluate("window.__misma"), 1, "probar la conexión tampoco recarga");
  // Sus detalles, en un modal que se cierra
  await page.evaluate("document.querySelector('[data-open-dialog=m365-check-details]').click()");
  await page.waitFor("document.getElementById('m365-check-details').open");
  assert.ok(await page.evaluate("document.querySelectorAll('#m365-check-details .check-list li').length > 0"));
  await page.evaluate("document.querySelector('#m365-check-details [data-close-dialog]').click()");
  await page.waitFor("!document.getElementById('m365-check-details').open");
  // Ocultar: se va de la página, sin recargar
  await page.evaluate("document.querySelector('button[form=m365-check-hide-form]').click()");
  await page.waitFor("!document.querySelector('[data-check-result]') && !document.getElementById('m365-check-details')");
  assert.equal(await page.evaluate("window.__misma"), 1);
  noErrors(page);
});

test("el inicio de sesión con Microsoft (registrar la aplicación del correo) sale en un modal que se cancela", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  await page.evaluate("window.__misma = 1");
  // Primero el paso de cómo será (nombre, solo con una cuenta y el resumen de lo que se crea), en su modal
  await page.evaluate("document.querySelector('.state-side [data-device-setup]').click()");
  await page.waitFor("document.getElementById('m365-register-setup').open");
  const summary = (sel) => `getComputedStyle(document.querySelector('${sel}')).display !== 'none'`;
  assert.ok(await page.evaluate(summary(".device-setup-app")) && !(await page.evaluate(summary(".device-setup-user"))));
  // Lo escrito en una vez que se cancela no se queda: al volver a abrirlo, lo de serie
  const months = "document.querySelector('#m365-register-setup [name=secret_months]')";
  const serie = await page.evaluate(`${months}.value`);
  await page.evaluate(`${months}.value = '99'`);
  await page.evaluate("document.querySelector('#m365-register-setup [data-close-dialog]').click()");
  await page.evaluate("document.querySelector('.state-side [data-device-setup]').click()");
  await page.waitFor("document.getElementById('m365-register-setup').open");
  assert.equal(await page.evaluate(`${months}.value`), serie, "vuelve a lo de serie");
  // Desde «Cuenta»: pulsar la tarjeta «Una aplicación propia» solo la elige y activa su botón (no abre nada); el
  // botón abre el de solo iniciar sesión con una cuenta
  await page.evaluate("document.getElementById('m365-register-setup').close()");
  const own = "document.querySelector('input[name=email_signin_app][value=own]')";
  const ownButton = `${own}.closest('.notify-choice').querySelector('[data-choice-action]')`;
  assert.ok(await page.evaluate(`${ownButton}.disabled`), "desactivado hasta elegirla");
  await page.evaluate(`${own}.closest('.notify-choice').querySelector('.notify-choice-title').click()`);
  assert.ok(await page.evaluate(`${own}.checked && !${ownButton}.disabled`));
  assert.ok(await page.evaluate("!document.getElementById('m365-register-setup').open"), "elegir no abre el registro");
  await page.evaluate(`${ownButton}.click()`);
  await page.waitFor(`document.getElementById('m365-register-setup').open && ${summary(".device-setup-user")} && !(${summary(".device-setup-app")})`);
  assert.equal(await page.evaluate("document.querySelector('#m365-register-setup [name=delegated_only]').value"), "on");
  await page.evaluate("document.getElementById('m365-register-setup-form').requestSubmit()");
  await page.waitFor("!!document.querySelector('#device-flow') && document.querySelector('#device-flow').matches(':modal')");
  assert.ok(await page.evaluate("!document.getElementById('m365-register-setup').open"), "el primer paso deja paso al código");
  assert.equal(await page.evaluate("location.pathname"), "/admin/settings/notifications", "en la misma página");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.equal(await page.evaluate("document.getElementById('device-code').value"), "CTHMX4422");
  // Sigue preguntando sin cerrarse (el código no se ha canjeado)
  await new Promise((r) => setTimeout(r, 1500));
  assert.ok(await page.evaluate("document.querySelector('#device-flow').open"));
  // Cancelar: el modal se va y los botones siguen activos para empezar otra vez
  await page.evaluate("[...document.querySelectorAll('#device-flow button')].find((b) => b.textContent.trim() === 'Cancelar').click()");
  await page.waitFor("!document.querySelector('#device-flow')");
  assert.ok(await page.evaluate("!document.querySelector('.state-side [data-device-setup]').disabled"));
  noErrors(page);
});

test("ajustes: ⓘ abre la ficha (diálogo o panel), el nombre del campo enfoca el campo y un sí/no que depende de otro", async () => {
  await page.go(`${BASE}/admin/settings/general`);
  // Pulsar el nombre de un campo con ⓘ delante: el foco va al campo (el <label> no es del botón)
  await page.evaluate("localStorage.removeItem('sw.field-info-mode'); document.querySelector('[data-field-info=app_name]').closest('label').querySelector('.label-row').click()");
  assert.equal(await page.evaluate("document.activeElement && document.activeElement.name"), "app_name");
  assert.equal(await page.evaluate("!!document.querySelector('.fi-dialog')"), false, "no abre la ficha");
  // ⓘ del idioma: diálogo centrado con sus valores (las opciones del desplegable)
  await page.evaluate("document.querySelector('[data-field-info=default_locale]').click()");
  await page.waitFor("document.querySelector('.fi-dialog[open]')");
  assert.ok(await page.evaluate("[...document.querySelectorAll('.fi-vt code')].map((c) => c.textContent).join(',')").then((v) => /en/.test(v) && /es/.test(v)));
  await page.evaluate("document.querySelector('.fi [data-fi-tab=env]').click()");
  assert.match(await page.evaluate("document.querySelector('[data-fi-panel=env]:not([hidden]) pre').textContent"), /^STORAGEWEB_DEFAULT_LOCALE=/);
  // A panel: se queda al pulsar ⓘ en otro campo; Esc lo cierra
  await page.evaluate("document.querySelector('.fi [data-fi-mode]').click()");
  await page.waitFor("document.querySelector('.fi-panel') && !document.querySelector('.fi-dialog')");
  await page.evaluate("document.querySelector('[data-field-info=app_name]').click()");
  await page.waitFor("document.querySelector('.fi-panel #fi-path') && document.querySelector('.fi-panel #fi-path').textContent === 'app_name'");
  await page.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await page.waitFor("!document.querySelector('.fi-panel')");
  await page.evaluate("localStorage.removeItem('sw.field-info-mode')");
  // Vista previa: con «Abrir los archivos en el navegador» apagado, los que dependen de él no se pueden cambiar
  await page.go(`${BASE}/admin/settings/preview`);
  await page.evaluate("document.querySelector('input[name=preview_enabled]').click()");
  await page.waitFor("document.querySelector('input[name=preview_images]').closest('label').classList.contains('is-needs-off')");
  const before = await page.evaluate("document.querySelector('input[name=preview_images]').checked");
  await page.evaluate("document.querySelector('input[name=preview_images]').click()");
  assert.equal(await page.evaluate("document.querySelector('input[name=preview_images]').checked"), before, "no cambia");
  await page.evaluate("document.querySelector('input[name=preview_enabled]').click()");
  await page.waitFor("!document.querySelector('input[name=preview_images]').closest('label').classList.contains('is-needs-off')");
  noErrors(page);
});

test("notificaciones, qué se avisa: chips por canal, ↺ de la fila, «Ninguno» del grupo y «no llega a nadie»", async () => {
  await page.go(`${BASE}/admin/settings/notifications`);
  const row = "document.querySelector('.nev-row[data-event=ip_banned]')";
  // De serie va a todos los canales: quitar uno la marca como cambiada y ↺ la devuelve
  await page.evaluate(`${row}.querySelector('input[value=email]').click()`);
  await page.waitFor(`${row}.classList.contains('is-mod') && ${row}.querySelector('.nev-reset').classList.contains('is-shown')`);
  await page.evaluate(`${row}.querySelector('.nev-reset').click()`);
  await page.waitFor(`!${row}.classList.contains('is-mod') && ${row}.querySelector('input[value=email]').checked`);
  // «Ninguno» del grupo: todas las de Seguridad, apagadas (también en los canales apagados); «Todos a todos», todas
  await page.evaluate("document.querySelector('.nev-group[data-group=security] [data-nev-all=off]').click()");
  assert.equal(await page.evaluate("[...document.querySelectorAll('.nev-group[data-group=security] input')].some((b) => b.checked)"), false);
  await page.evaluate("document.querySelector('.nev-group[data-group=security] [data-nev-all=on]').click()");
  assert.equal(await page.evaluate("[...document.querySelectorAll('.nev-group[data-group=security] input')].every((b) => b.checked)"), true);
  await page.evaluate("document.querySelector('.nev-group[data-group=security] [data-nev-all=off]').click()");
  // Solo en un canal apagado (en estas pruebas no hay ninguno encendido): «no llega a nadie»
  await page.evaluate(`${row}.querySelector('input[value=webhook]').click()`);
  await page.waitFor(`!${row}.querySelector('.nev-warn').hidden`);
  assert.match(await page.evaluate(`${row}.querySelector('.nev-warn').textContent`), /No llega a nadie/);
  // Lo deja como estaba (Descartar)
  await page.evaluate("document.querySelector('[data-save-bar] button[type=reset]').click()");
  noErrors(page);
});
