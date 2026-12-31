// Tests en un navegador de verdad: Sistema → Mantenimiento e Información. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

const page = signedIn("root");
// Ahora es la primera pestaña: lo de la lista de tareas, con la suya abierta. Solo se pinta entera la pestaña abierta: las
// demás se traen al abrirlas (data-tab-load), así que se espera a que llegue su contenido
const loaded = (key) => `!!document.getElementById('mt-${key}') && !document.getElementById('mt-${key}').hasAttribute('data-tab-load')`;
const openTab = async (label, key) => {
  await page.evaluate(`[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim().startsWith(${JSON.stringify(label)})).click()`);
  await page.waitFor(loaded(key));
};
const tasksTab = () => openTab("Tareas programadas", "tasks");
test("mantenimiento: «Ejecutar ahora» abre su ventana: lo que va haciendo, segundo plano, volver a abrirla y el informe", async () => {
  await page.go(`${BASE}/admin/settings/maintenance`);
  await tasksTab();
  await page.evaluate("document.querySelector('#mt-task-trash_check form button').click()");
  const modal = "document.querySelector('dialog.job-modal[open]')";
  const card = "document.querySelector('.job-dock .job-card')";
  const button = (text) => `[...${modal}.querySelectorAll('button')].find((b) => b.textContent === '${text}')`;
  await page.waitFor(`!!${modal} && ${modal}.querySelector('.job-title').textContent === 'Comprobar la papelera'`);
  await page.waitFor(`!!${modal} && !!${modal}.querySelector('.job-steps li.is-now') && ` +
    `${modal}.querySelector('.job-steps li.is-now').textContent.startsWith('paso')`);
  assert.match(await page.evaluate(`${modal}.querySelector('.job-pct').textContent`), /^\d+ %$/);
  assert.ok(await page.evaluate(`!${button("Cancelar")}.hidden`), "esta tarea se puede cancelar");
  // Seguir en segundo plano: una línea abajo a la izquierda; en otra página sigue ahí y vuelve a abrir la ventana
  await page.evaluate(`${button("Seguir en segundo plano")}.click()`);
  await page.waitFor(`!${modal} && !!${card} && !${card}.hidden`);
  await page.go(`${BASE}/admin/settings/backups`);
  await page.waitFor(`!!${card}`);
  await page.go(`${BASE}/admin/settings/maintenance`);
  await page.waitFor(`!!${card} && ${loaded("tasks")}`);
  await page.evaluate("document.querySelector('#mt-task-session_cleanup').swMark = 1");   // la tabla no se vuelve a pintar entera
  await page.evaluate(`${card}.querySelector('.job-card-open').click()`);
  await page.waitFor(`!!${modal}`);
  // Al acabar: el titular, lo revisado y el informe con cada cifra; la tabla se pone al día
  await page.waitFor(`!!${modal} && !${modal}.classList.contains('is-running')`, 15000);
  // Las cifras de solo información, una por fila (no en un párrafo debajo del titular)
  assert.match(await page.evaluate(`${modal}.querySelector('.job-info').textContent`), /Elementos revisados\s*\d+\s*Papeleras\s*\d+/);
  assert.match(await page.evaluate(`${modal}.querySelector('.job-figures').textContent`), /Huérfanos recuperados/);
  assert.match(await page.evaluate(`${modal}.querySelector('.job-time').textContent`), /^Tardó \d+ s$/);
  // Solo cambia la fila de la tarea (la última vez y lo que encontró): el resto de la tabla sigue igual
  await page.waitFor("!!document.querySelector('#mt-task-trash_check .mt-view-figures') && " +
    "document.querySelector('#mt-task-trash_check .mt-view-figures').textContent.includes('Huérfanos recuperados')");
  assert.equal(await page.evaluate("document.querySelector('#mt-task-session_cleanup').swMark"), 1, "la tabla no se repintó");
  assert.ok(await page.evaluate("!document.documentElement.classList.contains('is-navigating')"));
  await page.evaluate(`${button("Cerrar")}.click()`);
  await page.waitFor(`!${modal}`);
  assert.ok(await page.evaluate("!document.querySelector('.job-dock .job-card')"), "cerrada, no vuelve");
  noErrors(page);
});
test("un trabajo que espera su turno lo dice, y no enseña un avance que no hay", async () => {
  await page.go(`${BASE}/admin/settings/maintenance`);
  // El servidor de la prueba siempre tiene sitio: lo que contesta /jobs se pone aquí
  await page.evaluate(`(() => {
    const real = window.fetch;
    window.__job = { id: "espera", action: "copy", state: "running", waiting: true, total: 4, done: 0, failed: 0, percent: 0,
      current_item: "", source_label: "Mi carpeta", destination_label: "Equipo", cancellable: true, plan: [], tasks: [],
      errors: [], skipped: 0, trashed: 0, reason: "", result: null, duration_seconds: 0 };
    window.fetch = (url, options) => /\\/jobs(\\/espera|$)/.test(String(url)) ? Promise.resolve(new Response(
      JSON.stringify(window.__job), { status: 200, headers: { "Content-Type": "application/json" } })) : real(url, options);
    SW.jobs.start({ action: "copy" });
  })()`);
  const modal = "document.querySelector('dialog.job-modal[open]')";
  const card = "document.querySelector('.job-dock .job-card')";
  const text = (part) => page.evaluate(`${part}.textContent`);
  await page.waitFor(`!!${modal}`);
  assert.equal(await text(`${modal}.querySelector('.job-time')`), "Esperando su turno");
  assert.equal(await text(`${modal}.querySelector('.job-pct')`), "");
  await page.evaluate(`[...${modal}.querySelectorAll('button')].find((b) => b.textContent === 'Seguir en segundo plano').click()`);
  await page.waitFor(`!${modal} && !!${card} && !${card}.hidden`);
  assert.equal(await text(`${card}.querySelector('.job-card-count')`), "Esperando su turno");
  assert.ok(await page.evaluate(`!${card}.querySelector('.is-spinning')`), "no gira: aún no hace nada");
  // Le toca: ya cuenta
  await page.evaluate("Object.assign(window.__job, { waiting: false, done: 1, percent: 25, current_item: 'a.txt' })");
  await page.waitFor(`${card}.querySelector('.job-card-count').textContent === '1/4' && !!${card}.querySelector('.is-spinning')`);
  await page.evaluate("Object.assign(window.__job, { state: 'done', done: 4, percent: 100 })");
  await page.waitFor(`${card}.classList.contains('is-ok')`);
  await page.evaluate(`${card}.querySelector('.job-card-close').click()`);
  noErrors(page);
});
test("mantenimiento: cambiar de vista o de tarea en Paneles cambia solo la lista, sin volver a montar la página", async () => {
  await page.go(`${BASE}/admin/settings/maintenance?view=compact`);
  await tasksTab();
  await page.evaluate("window.__misma = 1; document.querySelector('.js-tabs').swMark = 1");
  const segment = (key) => `document.querySelector('.mt-views a[href*="view=${key}"]')`;
  await page.evaluate(`${segment("panels")}.click()`);
  await page.waitFor("document.querySelector('.mt-tasks-view').dataset.view === 'panels' && location.search.includes('view=panels')");
  await page.evaluate("[...document.querySelectorAll('.mt-view-plist a')].find((a) => a.href.includes('task=ip_ban_cleanup')).click()");
  await page.waitFor("!!document.querySelector('.mt-view-pdetail h4') && document.querySelector('.mt-view-pdetail h4').textContent === 'Bloqueos de IP caducados'");
  assert.ok(await page.evaluate(`${segment("panels")}.classList.contains('is-active')`), "la barra marca la vista elegida");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.equal(await page.evaluate("document.querySelector('.js-tabs').swMark"), 1, "las pestañas no se volvieron a montar");
  // Al pasar por una fila de la lista: otro fondo, sin subrayar el texto (aquí y en la de Programación)
  const rowLook = (sel) => page.evaluate(`(() => { const el = document.querySelector(${JSON.stringify(sel)});
    const a = el.matches('a') ? el : el.querySelector('a');
    return getComputedStyle(el).backgroundColor + '|' + getComputedStyle(a).textDecorationLine; })()`);
  const idle = "#mt-task-session_cleanup.mt-view-pitem";
  await page.hover(".mt-views a.segment");
  const before = await rowLook(idle);
  await page.hover(idle);
  await page.waitFor(`getComputedStyle(document.querySelector('${idle}')).backgroundColor !== '${before.split("|")[0]}'`);
  assert.match(await rowLook(idle), /\|none$/, "sin subrayado");
  // «Cambiar» cada cuánto: la pestaña Programación, con el foco en el desplegable de esa tarea
  await page.evaluate("document.querySelector('.mt-view-pdetail a[href=\"#f-schedule-ip_ban_cleanup\"]').click()");
  await page.waitFor("document.activeElement && document.activeElement.name === 'schedule_ip_ban_cleanup'");
  await tasksTab();
  await page.evaluate(`${segment("compact")}.click()`);
  await page.waitFor("document.querySelector('.mt-tasks-view').dataset.view === 'compact'");
  noErrors(page);
});
test("mantenimiento: cambiar de diseño en Programación cambia solo su tarjeta y el formulario sigue contando bien", async () => {
  await page.go(`${BASE}/admin/settings/maintenance?schedule_view=table`);
  await openTab("Programación", "schedule");
  const tabs = await page.evaluate("[...document.querySelectorAll('.js-tabs .tabs .tab')].map((b) => b.textContent).join('|')");
  assert.equal(tabs, "Ahora|Tareas programadas|Programación|En segundo plano|Servicios|Base de datos|Cuánto se guarda");
  await page.evaluate("window.__misma = 1");
  const scheduleView = (key) => `document.querySelector('.mt-schedule-views a[href*="schedule_view=${key}"]')`;
  await page.evaluate(`${scheduleView("groups")}.click()`);
  await page.waitFor("document.querySelector('.mt-schedule-view').dataset.scheduleView === 'groups' && location.search.includes('schedule_view=groups')");
  assert.equal(await page.evaluate("location.hash"), "", "sin el ancla de la pestaña en la dirección (F5 respeta la elegida)");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.ok(await page.evaluate("!document.querySelector('form .is-dirty')"), "los controles nuevos no cuentan como cambios");
  // Cambiar uno de los nuevos sí cuenta; Descartar lo deja como estaba
  await page.evaluate(`(() => { const s = document.querySelector('select[name="schedule_session_cleanup"]');
    s.value = '1440'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  await page.waitFor("!!document.querySelector('select[name=\"schedule_session_cleanup\"].is-dirty')");
  await page.evaluate("document.querySelector('select[name=\"schedule_session_cleanup\"]').form.reset()");
  await page.waitFor("!document.querySelector('form .is-dirty')");
  // Paneles (la primera tarea, elegida de entrada): con el ratón, «Otra…» y luego otro botón: el elegido sin guardar
  // no tapa a los demás
  await page.evaluate(`${scheduleView("panels")}.click()`);
  await page.waitFor("document.querySelector('.mt-schedule-view').dataset.scheduleView === 'panels' && !!document.querySelector('#f-schedule-session_cleanup .mt-schedule-seg')");
  const btn = (value) => `#f-schedule-session_cleanup .mt-schedule-mode-every label:has(input[value="${value}"]) span`;
  const picked = "document.querySelector('#f-schedule-session_cleanup .mt-schedule-mode-every input[type=radio]:checked').value";
  await page.click(btn("custom"));
  await page.waitFor(`${picked} === 'custom' && !!document.querySelector('#f-schedule-session_cleanup .mt-schedule-seg:has(label.is-dirty)')`);
  await page.click(btn("360"));
  await page.waitFor(`${picked} === '360'`);
  await page.click(btn("10"));
  await page.waitFor(`${picked} === '10'`);
  // «Cada cierto tiempo» o «A una hora»: lo de cada modo, solo con él; los días de la semana, solo «Unos días…»
  const shown = (sel) => `getComputedStyle(document.querySelector('#f-schedule-session_cleanup ${sel}')).display !== 'none'`;
  const mode = (value) => `#f-schedule-session_cleanup .mt-schedule-mode-pick label:has(input[value="${value}"]) span`;
  assert.ok(await page.evaluate(shown(".mt-schedule-mode-every")) && !(await page.evaluate(shown(".mt-schedule-mode-at"))));
  await page.click(mode("at"));
  await page.waitFor(`${shown(".mt-schedule-mode-at")} && !(${shown(".mt-schedule-mode-every")}) && !(${shown(".mt-schedule-cal-wd")})`);
  await page.evaluate(`(() => { const s = document.querySelector('#f-schedule-session_cleanup .mt-schedule-cal-kind');
    s.value = 'weekly'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  await page.waitFor(shown(".mt-schedule-cal-wd"));
  await page.click("#f-schedule-session_cleanup .mt-schedule-day:has(input[value='3']) span");          // el miércoles, con el ratón
  await page.waitFor("document.querySelector('#f-schedule-session_cleanup .mt-schedule-day input[value=\"3\"]').checked");
  await page.click(mode("every"));
  await page.waitFor(`${shown(".mt-schedule-mode-every")} && !(${shown(".mt-schedule-mode-at")}) && ${picked} === '10'`);
  // Lo no guardado queda como borrador al ir a otra página y volver; F5 enseña lo guardado (y lo descarta)
  await page.go(`${BASE}/admin/settings/backups`);
  await page.go(`${BASE}/admin/settings/maintenance?schedule_view=panels&schedule_task=session_cleanup`);
  await page.waitFor(`${picked} === '10' && !!document.querySelector('#f-schedule-session_cleanup label.is-dirty')`);
  await page.markPrevious();
  await page.send("Page.reload");
  await page.newDocument();
  await page.waitFor(`${picked} === '60' && !document.querySelector('form .is-dirty')`);
  assert.ok(await page.evaluate("!Object.keys(JSON.parse(localStorage.getItem('sw.drafts:' + SW.csrf) || '{}')).length"),
    "el borrador de la página, descartado");
  await page.evaluate("window.__misma = 1");                 // desde aquí, otra vez sin recargar
  await page.evaluate(`${scheduleView("panels")}.click()`);
  await page.waitFor("document.querySelector('.mt-schedule-view').dataset.scheduleView === 'panels'");
  const pitem = ".mt-schedule-pitem:not(.is-selected)";
  await page.hover(".mt-schedule-views a.segment");
  const idleBg = await page.evaluate(`getComputedStyle(document.querySelector('${pitem}')).backgroundColor`);
  await page.hover(pitem);
  await page.waitFor(`getComputedStyle(document.querySelector('${pitem}')).backgroundColor !== '${idleBg}'`);
  assert.equal(await page.evaluate(`getComputedStyle(document.querySelector('${pitem}')).textDecorationLine`), "none");
  await page.evaluate(`${scheduleView("table")}.click()`);
  await page.waitFor("document.querySelector('.mt-schedule-view').dataset.scheduleView === 'table'");
  assert.equal(await page.evaluate("window.__misma"), 1);
  // «Apagada ahora: hay que activar algo en Monitorización»: lleva a su campo, a la vista
  await page.evaluate("document.querySelector('#f-schedule-monitoring_measure a[href*=\"#f-metrics-enabled\"]').click()");
  await page.waitFor("location.pathname === '/admin/settings/monitoring' && (() => { const f = document.getElementById('f-metrics-enabled'); return !!f && f.parentElement.offsetParent !== null; })()");
  // Se enseña ya montada: la carga entera, con «sw-ready» (js/ready.js); sin recargar, sin «sw-mounting» al acabar
  assert.ok(await page.evaluate("document.documentElement.classList.contains('sw-ready')"));
  await page.waitFor("!document.querySelector('.app-main.sw-mounting') && getComputedStyle(document.querySelector('.app-main')).opacity === '1'");
  // Y al revés, desde la tarjeta de Entra ID (navegación sin recargar): «Revisar las cuentas» abre Programación con la
  // tarea a la vista, aunque la pestaña recordada de Mantenimiento sea otra
  await page.go(`${BASE}/admin/settings/maintenance`);
  await tasksTab();
  await page.go(`${BASE}/admin/settings/auth`);
  await page.evaluate("document.querySelector('a[href*=\"#f-schedule-directory_sync\"]').click()");
  // (las pestañas, ya montadas por forms.js: antes se ven todas y la fila también estaría a la vista)
  await page.waitFor("location.pathname === '/admin/settings/maintenance' && location.hash === '#f-schedule-directory_sync'"
    + " && document.querySelector('.js-tabs .tabs .tab.is-active')?.textContent === 'Programación'"
    + " && (() => { const r = document.getElementById('f-schedule-directory_sync'); return !!r && r.offsetParent !== null; })()");
  // Elegir otra pestaña quita el ancla de la dirección: F5 se queda en la elegida
  await tasksTab();
  assert.equal(await page.evaluate("location.hash"), "");
  await page.go(await page.evaluate("location.href"));
  assert.equal(await page.evaluate("document.querySelector('.js-tabs .tabs .tab.is-active').textContent"), "Tareas programadas");
  noErrors(page);
});
test("mantenimiento: elegir varias tareas y ejecutarlas juntas, con una línea por tarea en el resultado", async () => {
  await page.go(`${BASE}/admin/settings/maintenance`);
  await tasksTab();
  const run = "document.getElementById('mt-task-run-selected')";
  assert.ok(await page.evaluate(`${run}.disabled`), "sin elegir ninguna no se puede");
  for (const name of ["session_cleanup", "ip_ban_cleanup"]) await page.evaluate(`document.querySelector('#mt-task-${name} .mt-task-check').click()`);
  assert.match(await page.evaluate(`${run}.textContent`), /Ejecutar las elegidas \(2\)/);
  assert.ok(await page.evaluate("document.getElementById('mt-task-all').indeterminate"));
  await page.evaluate(`${run}.click()`);
  const modal = "document.querySelector('dialog.job-modal[open]')";
  await page.waitFor(`!!${modal} && ${modal}.querySelector('.job-title').textContent === '2 tareas de mantenimiento'`);
  await page.waitFor(`!!${modal} && !${modal}.classList.contains('is-running')`, 15000);
  assert.match(await page.evaluate(`${modal}.querySelector('.job-banner').textContent`), /2 tareas ejecutadas/);
  assert.equal(await page.evaluate(`${modal}.querySelectorAll('.job-tasks dt').length`), 2);
  await page.evaluate(`[...${modal}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  await page.waitFor(`!${modal}`);
  // Sus filas, al día y sin marcar: el botón vuelve a no poder pulsarse
  await page.waitFor(`${run}.disabled && !document.querySelector('#mt-task-session_cleanup .mt-task-check').checked`);
  // El historial de una tarea, en su ventana: la ejecución de ahora, la primera
  await page.evaluate("document.querySelector('#mt-task-session_cleanup a.mt-task-history').click()");
  const history = "document.querySelector('dialog.mt-history-modal[open]')";
  await page.waitFor(`!!${history}`);
  assert.match(await page.evaluate(`${history}.querySelector('.job-title').textContent`), /Historial de «Cerrar las sesiones caducadas»/);
  assert.match(await page.evaluate(`${history}.querySelector('tbody tr').textContent`), /Todo en orden/);
  await page.evaluate(`[...${history}.querySelectorAll('button')].find((b) => b.textContent === 'Cerrar').click()`);
  await page.waitFor(`!${history}`);
  noErrors(page);
});
test("mantenimiento: solo la pestaña abierta viene pintada; las demás llegan al abrirlas y la dirección dice cuál", async () => {
  await page.go(`${BASE}/admin/settings/maintenance?tab=now`);
  assert.ok(await page.evaluate(loaded("now")), "la abierta, entera");
  assert.ok(await page.evaluate("document.getElementById('mt-keep').hasAttribute('data-tab-load')"), "las demás, un hueco");
  await page.evaluate("window.__misma = 1");
  await openTab("Cuánto se guarda", "keep");
  assert.match(await page.evaluate("location.search"), /tab=keep/);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.ok(await page.evaluate("!!document.querySelector('#mt-db-keep input[name=notifications_history_keep_days]')"));
  // Un enlace a un campo de una pestaña sin traer (#f-…) la abre y lleva a él
  await page.go(`${BASE}/admin/settings/maintenance?tab=now#f-notifications-history_keep_days`);
  await page.waitFor(`${loaded("keep")} && document.querySelector('.js-tabs .tabs .tab.is-active').textContent === 'Cuánto se guarda'`);
  noErrors(page);
});
test("información: versión, servidor, base de datos, carpetas y componentes, sin errores", async () => {
  await page.go(`${BASE}/admin/settings/about`);
  const text = await page.evaluate("document.body.textContent");
  for (const want of ["Esta instalación", "Hora del servidor", "Esquema", "Carpetas", "Componentes"]) {
    assert.ok(text.includes(want), want);
  }
  noErrors(page);
});
test("mantenimiento → Servicios: el interruptor pregunta en una ventana; cerrado, su franja y «Abrir ahora», sin recargar", async () => {
  await page.go(`${BASE}/admin/settings/maintenance`);
  await openTab("Servicios", "services");
  await page.evaluate("window.__misma = 1");
  const row = (n) => `document.querySelectorAll('#mt-service-closures li.mt-service-row')[${n}]`;
  await page.click("#mt-service-closures li.mt-service-row:first-child summary.mt-service-switch");
  const modal = "document.querySelector('dialog.sw-modal[open] .mt-service-close-box')";
  await page.waitFor(`!!${modal} && ${modal}.querySelector('.mt-service-close-title').textContent === 'Cerrar WebDAV'`);
  assert.ok(await page.evaluate(`!${row(0)}.querySelector('details').open`), "el formulario no se despliega en la fila");
  await page.evaluate(`(() => { const f = ${modal}.querySelector('form'); f.querySelector('input[name=note]').value = 'Cambio de discos';
    f.querySelector('button[type=submit]').click(); })()`);
  await page.waitFor(`!${modal} && ${row(0)}.classList.contains('is-closed') && ${row(0)}.textContent.includes('Cambio de discos')`);
  assert.match(await page.evaluate("document.querySelector('#mt-band').textContent"), /cerrado: WebDAV/);
  await page.evaluate(`[...${row(0)}.querySelectorAll('.mt-service-strip button')].find((b) => b.textContent.includes('Abrir ahora')).click()`);
  await page.waitFor(`!${row(0)}.classList.contains('is-closed')`);
  assert.match(await page.evaluate("document.querySelector('#mt-service-closures table').textContent"), /lo abrió/);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  noErrors(page);
});
