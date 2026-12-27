// Tests en un navegador de verdad: Seguridad → Bloqueos y API y WebDAV. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, openBrowser, PASSWORD, signedIn } from "./common.mjs";

const page = signedIn("root");
test("bloqueos: la escalera de una cuenta sigue a los valores del formulario, sin guardar", async () => {
  await page.go(`${BASE}/admin/settings/blocking`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Reglas')).click()");
  const last = "[...document.querySelectorAll('.blk-steps li')].pop()";
  await page.waitFor(`!document.querySelector('[data-ladder]').hidden && /Fallo 20/.test(${last}.textContent)`);
  assert.match(await page.evaluate("document.querySelector('.blk-steps li').textContent"), /Fallos 1–2.*sin espera/);
  await page.evaluate(`(() => { const i = document.querySelector('input[name=security_account_max_failures]'); i.value = '10';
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
  await page.go(`${BASE}/admin/settings/blocking`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Direcciones')).click()");
  const input = "document.querySelector('#blk-ip-rules input[name=network]')";
  const button = "document.querySelector('#blk-ip-rules form.add-box button[type=submit]')";
  // La dirección de este navegador: no se puede bloquear (aviso en rojo y el botón desactivado)
  const mine = await page.evaluate("document.querySelector('#blk-ip-rules .foot-note').textContent.match(/: ([0-9a-f.:]+)\\./)[1]");
  await page.evaluate(`${input}.focus()`);
  await page.send("Input.insertText", { text: mine });
  await page.waitFor(`!!document.querySelector('#blk-ip-rules .add-box-notes li.is-bad') && ${button}.disabled`);
  // Otra: se puede, y dice que la tuya no está en ella
  await page.evaluate(`(() => { const i = ${input}; i.value = ''; i.focus(); })()`);
  await page.send("Input.insertText", { text: "192.0.2.77" });
  await page.waitFor(`!!document.querySelector('#blk-ip-rules .add-box-notes li.is-ok') && !${button}.disabled`);
  await page.evaluate(`${button}.click()`);
  const row = "[...document.querySelectorAll('#blk-ip-rules tbody tr')].find((r) => r.textContent.includes('192.0.2.77'))";
  await page.waitFor(`!!(${row})`);
  // Sus estadísticas, en el modal de solo mirar
  await page.evaluate(`${row}.querySelector('[data-ip-stats]').click()`);
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] .blk-ip-stats')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open]').textContent"), /Estadísticas de 192\.0\.2\.77/);
  // Otro periodo: renueva la ventana, sin cerrarla
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] .blk-ip-stats .segment')].find((b) => b.textContent === 'Todo').click()");
  await page.waitFor("document.querySelector('dialog.sw-modal[open] .blk-ip-stats .segment.is-active')?.textContent === 'Todo'");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  // Cuánto dura: el reloj de la fila abre su ventana; «Siempre» y lo cambia, sin recargar
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate(`${row}.querySelector('[data-duration]').click()`);
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] input[name=duration]')");
  await page.evaluate(`window.__vieja = ${row}`);
  await page.evaluate("(() => { const d = document.querySelector('dialog.sw-modal[open]'); d.querySelector('input[name=duration][value=\"0\"]').click(); d.querySelector('button[value=ok]').click(); })()");
  await page.waitFor("/hasta que un administrador/.test(document.querySelector('.toast')?.textContent || '')");
  await page.waitFor(`!!(${row}) && ${row} !== window.__vieja`);      // la notificación sale antes que la tabla nueva
  await page.evaluate(`${row}.querySelector('form:last-of-type button').click()`);
  // Desbloquear pide el motivo en su ventana (qué se desbloquea, respuestas rápidas): vacío lo vuelve a pedir; con
  // una respuesta rápida, desbloquea
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] [data-note-text]')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open] .unban-facts').textContent"), /Bloqueada desde/);
  assert.ok(await page.evaluate("document.querySelector('dialog.sw-modal[open]').classList.contains('is-warn')"), "la raya naranja");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] [data-note-missing]:not([hidden])')");
  await page.evaluate("(() => { const d = document.querySelector('dialog.sw-modal[open]'); d.querySelector('[data-note-chip]').click(); d.querySelector('button[value=ok]').click(); })()");
  await page.waitFor(`!(${row})`);
  noErrors(page);
});
test("bloqueos: quitar una dirección de las permitidas pregunta antes, y sin recargar", async () => {
  await page.go(`${BASE}/admin/settings/blocking`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Permitidas')).click()");
  await page.evaluate("window.__misma = 1");
  await page.evaluate(`(() => { const f = document.querySelector('#blk-ip-allow form.add-box');
    f.querySelector('input[name=network]').value = '10.9.9.0/24'; f.querySelector('button[type=submit]').click(); })()`);
  const row = "[...document.querySelectorAll('#blk-ip-allow tbody tr')].find((r) => r.textContent.includes('10.9.9.0/24'))";
  await page.waitFor(`!!(${row})`);
  // Exportar: el desplegable, a la derecha del paginador, en línea con «Por página» (misma altura y alto, el hueco de
  // siempre: «fieldset details» no le pone margen); abre CSV y JSON sin salirse de la ventana
  const line = await page.evaluate(`(() => { const s = document.querySelector('#blk-ip-allow nav.pager-allows-top select').getBoundingClientRect();
    const e = document.querySelector('#blk-ip-allow details.export-menu summary').getBoundingClientRect();
    return { top: Math.round(e.top - s.top), height: Math.round(e.height - s.height), gap: Math.round(e.left - s.right) }; })()`);
  assert.deepEqual(line, { top: 0, height: 0, gap: 12 });
  await page.evaluate("document.querySelector('#blk-ip-allow details.export-menu summary').click()");
  const menu = await page.evaluate(`(() => { const b = document.querySelector('#blk-ip-allow details.export-menu[open] .popover-body');
    const r = b.getBoundingClientRect(); return { n: b.querySelectorAll('a').length, inside: r.left >= 0 && r.right <= innerWidth }; })()`);
  assert.deepEqual(menu, { n: 2, inside: true });
  await page.evaluate("document.querySelector('#blk-ip-allow details.export-menu').open = false");
  await page.evaluate(`${row}.querySelector('form:last-of-type button').click()`);
  await page.waitFor("/de las permitidas/.test(document.querySelector('dialog.sw-modal[open]')?.textContent || '')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open] .unban-facts').textContent"), /Permitida desde/);
  await page.evaluate("document.querySelector('dialog.sw-modal[open] button[value=ok]').click()");
  await page.waitFor(`!(${row})`);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  noErrors(page);
});
test("bloqueos: cada notificación de la pestaña Notificaciones lleva a su fila de Notificaciones, con su pestaña abierta", async () => {
  await page.go(`${BASE}/admin/settings/blocking`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('Notificaciones')).click()");
  await page.evaluate("document.querySelector('a[href$=\"#notify-event-ip_banned\"]').click()");
  // La fila se ve, y dentro de su pestaña: antes de que forms.js monte las pestañas se ven todos los paneles (sin
  // ninguna marcada), así que se espera a la pestaña, no solo a la fila (en el CI, más lento, se adelantaba)
  await page.waitFor("location.pathname === '/admin/settings/notifications' && !!document.getElementById('notify-event-ip_banned')?.offsetParent"
                     + " && /Qué se avisa/.test(document.querySelector('button.tab[aria-selected=true]')?.textContent || '')");
  assert.match(await page.evaluate("document.querySelector('button.tab[aria-selected=true]')?.textContent || ''"), /Qué se avisa/);
  assert.ok(await page.evaluate("!!document.getElementById('notify-event-ip_banned').offsetParent"), "la fila, dentro de su pestaña abierta");
  noErrors(page);
});
test("aplicaciones y API: probar la unidad de red contesta en su sitio, sin recargar", async () => {
  await page.go(`${BASE}/admin/settings/apps`);
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.includes('WebDAV')).click()");
  await page.evaluate("window.__misma = 1");
  await page.evaluate("[...document.querySelectorAll('#apps-drive button')].find((b) => /Probar la conexión/.test(b.textContent)).click()");
  await page.waitFor("/Probada hace/.test(document.getElementById('apps-drive-check')?.textContent || '')");
  assert.match(await page.evaluate("document.getElementById('apps-drive-check').textContent"), /contesta/);
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar");
  // Las redes desde las que se puede usar: una e Intro, como etiqueta
  const box = "document.querySelector('input[name=security_webdav_allowed_networks]').parentElement.querySelector('input:not([name])')";
  await page.evaluate(`${box}.focus()`);
  await page.send("Input.insertText", { text: "10.0.0.0/8" });
  await page.press("Enter");
  await page.waitFor("document.querySelector('input[name=security_webdav_allowed_networks]').value === '10.0.0.0/8'");
  noErrors(page);
});

// Espera a que ``expr`` se cumpla por la puesta al día de live.js; si no, enseña por qué (su estado y lo último)
async function untilLive(expr) {
  try { await page.waitFor(expr, 20000); }
  catch (err) {
    console.log("live.js:", await page.evaluate("JSON.stringify({state: SW.live.state(), log: SW.live.log().slice(-3)})"));
    throw err;
  }
}

const connectToken = (name) => page.evaluate(`fetch('/profile/tokens', { method: 'POST', credentials: 'same-origin',
  redirect: 'manual', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  body: new URLSearchParams({ _csrf: SW.csrf, label: 'Visual Studio Code (${name})', scope: 'write', days: '30' })
}).then((r) => r.status)`);

test("sesiones y tokens: cada pestaña lo suyo, la barra de las elegidas en el sitio del paginador y revocar sin recargar", async () => {
  await connectToken("TOKEN-NAVEGADOR");
  const other = await openBrowser();                         // otra sesión, la que se cierra
  try { await other.login(BASE, "ana", PASSWORD); } finally { await other.close(); }
  await page.go(`${BASE}/admin/settings/sessions`);
  await page.waitFor("!!document.querySelector('#sessions-now .online-people li')");
  await page.evaluate("window.__misma = 1");
  const openTab = (name) => page.evaluate(`[...document.querySelectorAll('button.tab')].find((b) => b.textContent.trim() === '${name}').click()`);
  await openTab("Sesiones");
  assert.match(await page.evaluate("location.search"), /tab=sessions/);
  // Una fila se abre debajo, con cómo inició sesión
  await page.evaluate("document.querySelector('#sessions-list [data-detail-toggle]').click()");
  await page.waitFor("!!document.querySelector('#sessions-list tr[data-detail]:not([hidden]) .detail-parts')");
  await page.evaluate("document.querySelector('#sessions-list [data-detail-toggle]').click()");
  // La barra de las elegidas: escondida; al elegir, en el sitio del paginador; y se puede quitar la selección
  assert.equal(await page.evaluate("document.getElementById('bulk-form').hidden"), true);
  const shown = (what) => page.evaluate(`document.querySelector('${what}').getClientRects().length > 0`);
  assert.equal(await shown("#sessions-list .pager"), true);
  await page.evaluate("document.querySelector('.bulk-check').click()");
  assert.equal(await shown("#bulk-form"), true);
  assert.equal(await shown("#sessions-list .pager"), false);
  await page.evaluate("document.querySelector('[data-bulk-clear]').click()");
  assert.equal(await shown("#bulk-form"), false);
  assert.equal(await page.evaluate("document.querySelectorAll('.bulk-check:checked').length"), 0);
  // Cerrar la de otra persona: la fila se va sin recargar
  const before = await page.evaluate("document.querySelectorAll('.bulk-check').length");
  await page.evaluate("document.querySelector('.bulk-check').closest('tr').querySelector('button[formaction*=close]').click()");
  await page.waitFor(`document.querySelectorAll('.bulk-check').length === ${before - 1}`);
  // Por persona: solo cambia la tarjeta
  await page.evaluate("[...document.querySelectorAll('#sessions-list .is-views a')].find((a) => a.textContent.trim() === 'Por persona').click()");
  await page.waitFor("!!document.querySelector('#sessions-list tr.people-group')");
  // «esta», al lado del nombre del navegador y centrada con él, también con una letra ancha (la de Linux lo es)
  for (const font of ["", "Verdana, 'DejaVu Sans'"]) {
    const apart = await page.evaluate(`(() => {
      const middle = (el) => { const b = el.getBoundingClientRect(); return (b.top + b.bottom) / 2; };
      const own = document.querySelector('#sessions-list .row-toggle + .badge');
      own.closest('table').style.fontFamily = ${JSON.stringify(font)};
      return Math.abs(middle(own) - middle(own.previousElementSibling));
    })()`);
    assert.ok(apart <= 1.5, `«esta» y el navegador, a la misma altura (${font || "la de serie"}: ${apart} px)`);
  }
  // Tokens: su ficha y revocarlo
  await openTab("Tokens");
  const row = "[...document.querySelectorAll('#tokens-list tr')].find((r) => /TOKEN-NAVEGADOR/.test(r.textContent))";
  // Mientras llega dice que está cargando; si no llega, lo dice en su sitio, y al abrirla otra vez se vuelve a pedir
  const box = "document.querySelector('#tokens-list tr[data-detail]:not([hidden]) .detail-loading')";
  const toggle = () => page.evaluate(`${row}.querySelector('[data-detail-toggle]').click()`);
  await page.evaluate("window.realFetch = SW.fetch; SW.fetch = () => new Promise((ok, fail) => { window.failDetail = fail; }); 0");
  await toggle();
  assert.equal(await page.evaluate(`${box}.textContent`), "Cargando…");
  assert.ok(await page.evaluate(`!!${box}.querySelector('.spinner') && ${box}.offsetHeight >= 120`));
  await page.evaluate("failDetail(new Error('sin red')); SW.fetch = window.realFetch; 0");
  await page.waitFor(`/No se ha podido|No se pudo/.test(${box}.textContent)`);
  await toggle();
  await toggle();
  await page.waitFor("!!document.querySelector('#tokens-list tr[data-detail]:not([hidden]) .detail-parts')");
  assert.ok(await page.evaluate(`!${box}`));
  // La ficha no se pulsa: con el ratón encima no cambia de color
  const back = () => page.evaluate("getComputedStyle(document.querySelector('#tokens-list tr[data-detail]:not([hidden]) > td')).backgroundColor");
  const calm = await back();
  await page.hover("#tokens-list tr[data-detail]:not([hidden]) .detail-big");
  assert.ok(await page.evaluate("document.querySelector('#tokens-list tr[data-detail]:not([hidden])').matches(':hover')"));
  assert.equal(await back(), calm);
  // Ampliarla de un clic: la flecha del reloj suma los días a su fecha, sin que la caja de la tabla corte el menú ni recargar
  const lasts = () => page.evaluate(`${row}.querySelector('button[name=extend][value="365"] .muted').textContent`);
  const until = await lasts();
  await page.evaluate(`${row}.querySelector('.btn-split-more').click()`);
  await page.waitFor(`!!${row}.querySelector('details.popover.is-placed')`);
  assert.ok(await page.evaluate(`(() => {
    const last = ${row}.querySelector('button[name=extend][value="0"]'), b = last.getBoundingClientRect();
    return last.contains(document.elementFromPoint((b.left + b.right) / 2, (b.top + b.bottom) / 2));
  })()`), "se ve y se puede pulsar");
  assert.ok(await page.evaluate(`(() => {
    const [clock, more] = ['a.btn-icon', '.btn-split-more'].map((s) => ${row}.querySelector(s).getBoundingClientRect());
    return Math.abs(clock.top - more.top) <= 1 && Math.abs(clock.height - more.height) <= 1 && Math.abs(clock.right - more.left) <= 1;
  })()`), "el reloj y su flecha, un solo botón");
  await page.evaluate(`${row}.querySelector('button[name=extend][value="365"]').click()`);
  await page.waitFor("/dura ahora hasta el/.test(document.querySelector('.toast')?.textContent || '')");
  await page.waitFor(`${row}.querySelector('button[name=extend][value="365"] .muted').textContent !== ${JSON.stringify(until)}`);
  assert.match(await page.evaluate(`${row}.querySelector('button[name=extend][value="0"]').textContent`), /^\s*Nunca\s*no caduca/);
  // Su caducidad, en una ventana: el día solo se pide si se elige, un error sale dentro y, al guardar, la fila se pone al día
  const inForm = (what) => `document.querySelector('dialog.form-modal[open] ${what}')`;
  await page.evaluate(`${row}.querySelector('a[data-form-modal]').click()`);
  await page.waitFor(`!!${inForm("form")}`);
  assert.equal(await page.evaluate(`${inForm("input[type=date]")}.getClientRects().length`), 0);
  const lasting = (what) => page.evaluate(`${inForm(`[name=expires_in][value="${what}"]`)}.click()`);
  await lasting("date");
  assert.ok(await page.evaluate(`${inForm("input[type=date]")}.getClientRects().length`));
  await page.evaluate(`${inForm("[type=submit]")}.click()`);
  await page.waitFor(`!${inForm(".js-form-error")}.hidden`);
  assert.match(await page.evaluate(`${inForm(".js-form-error")}.textContent`), /Elige el día/);
  const refused = page.errors.findIndex((e) => / 400 .*\/expiry$/.test(e));     // ese 400 es el esperado; otro, un fallo
  assert.notEqual(refused, -1);
  page.errors.splice(refused, 1);
  assert.equal(await page.evaluate(`${inForm(".chars-left")}.innerText`), "Quedan 500 caracteres", "a la vista antes de escribir");
  await lasting("30");
  assert.match(await page.evaluate(`${inForm(".choice:has(:checked)")}.innerText`), /^30 días\s+\d+ \S+ \d{4}/, "cada plazo, con su fecha");
  await lasting("0");
  await page.evaluate(`${inForm("input[name=expiry_locked]")}.click()`);
  await page.evaluate(`${inForm("[type=submit]")}.click()`);
  await page.waitFor("!document.querySelector('dialog.form-modal')");
  await page.waitFor(`!!${row}.querySelector('svg[aria-label^="La fijó"]') && /nunca/.test(${row}.textContent)`);
  // Sin caducidad, la flecha ofrece ponérsela; el reloj sigue alineado con los de las demás filas
  assert.match(await page.evaluate(`${row}.querySelector('.btn-split-menu').textContent`), /Ponerle caducidad[^]*En 30 días/);
  assert.equal(await page.evaluate("new Set([...document.querySelectorAll('#tokens-list .btn-split > a')].map((a) => Math.round(a.getBoundingClientRect().left))).size"), 1);
  // En pausa y otra vez en marcha, cada una con su motivo, sin recargar
  await page.evaluate(`${row}.querySelector('.btn-split-more').click()`);
  await page.evaluate(`${row}.querySelector('button[formaction*=disable]').click()`);
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("document.querySelector('dialog.sw-modal[open] .sw-modal-note textarea').value = 'De vacaciones'");
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] button')].find((b) => /Desactivar/.test(b.textContent)).click()");
  await page.waitFor(`!!${row}?.querySelector('button[formaction*=enable]') && /Desactivado/.test(${row}.textContent)`);
  await page.evaluate(`${row}.querySelector('button[formaction*=enable]').click()`);
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open] .sw-modal-note textarea')");
  assert.equal(await page.evaluate("document.querySelector('dialog.sw-modal[open] .sw-modal-title').textContent.trim()"), "Activar el token");
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] button')].find((b) => /Activar/.test(b.textContent)).click()");
  await page.waitFor(`!!${row}?.querySelector('button[formaction*=disable]') && !/Desactivado/.test(${row}.textContent)`);
  await page.evaluate(`${row}.querySelector('button[formaction*=revoke]').click()`);
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open]')");
  // No es una pregunta: una ficha con la acción, qué token y de quién, y lo que pasará; el cursor, ya en el motivo
  assert.equal(await page.evaluate("document.querySelector('dialog.sw-modal[open] .sw-modal-title').textContent.trim()"), "Revocar el token");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open] .sw-modal-about').innerText"), /^Visual Studio Code \(TOKEN-NAVEGADOR\)\n+.*sw_/);
  assert.equal(await page.evaluate("document.activeElement.matches('.sw-modal-note textarea')"), true);
  // El motivo, en un cuadro de varias líneas; en él, Intro parte la línea y no revoca
  assert.ok(await page.evaluate("document.querySelector('dialog.sw-modal[open] .sw-modal-note textarea').getBoundingClientRect().height > 70"));
  // Debajo, lo que queda hasta el tope; en la última décima parte, en naranja
  const write = (text) => page.evaluate(`(() => {
    const note = document.querySelector('dialog.sw-modal[open] .sw-modal-note textarea');
    note.value = ${JSON.stringify(text)};
    note.dispatchEvent(new Event('input', { bubbles: true }));
    const left = document.querySelector('dialog.sw-modal[open] .chars-left');
    return left.textContent + (left.classList.contains('is-low') ? ' !' : '');
  })()`);
  assert.equal(await write(""), "Quedan 500 caracteres");
  assert.equal(await write("x".repeat(460)), "Quedan 40 caracteres !");
  assert.equal(await write("x".repeat(499)), "Queda 1 carácter !");
  assert.equal(await write("Portátil perdido.\nAvisó el lunes."), "Quedan 467 caracteres");
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] button')].find((b) => /Revocar/.test(b.textContent)).click()");
  await page.waitFor(`!${row}`);
  // El histórico: con la casilla sale en gris, sin nada que revocar, y su ficha dice el motivo tal cual se escribió
  const ended = "document.querySelector('#tokens-list input[name=tokens_ended]')";
  assert.equal(await page.evaluate(`${ended}.checked`), false, "de serie, solo los que valen");
  await page.evaluate(`${ended}.click()`);
  await page.waitFor(`!!${row}`);
  assert.equal(await page.evaluate(`${row}.classList.contains('is-ended') && !${row}.querySelector('button[formaction*=revoke]')`), true);
  if (!await page.evaluate("!!document.querySelector('#tokens-list tr[data-detail]:not([hidden]) .detail-parts')")) {
    await page.evaluate(`${row}.querySelector('[data-detail-toggle]').click()`);
  }
  await page.waitFor("/Portátil perdido\\.\\nAvisó el lunes\\./.test(document.querySelector('#tokens-list tr[data-detail]:not([hidden])')?.innerText || '')");
  // Un token nuevo: para una cuenta de servicio, el secreto sale en la misma ventana; al cerrarla, la lista ya lo tiene
  const open = async () => {
    await page.evaluate("document.querySelector('#tokens-list a[href*=\"tokens/new\"]').click()");
    await page.waitFor(`!!${inForm("form")}`);
  };
  const seen = (what) => page.evaluate(`${inForm(what)}.getClientRects().length > 0`);
  await open();
  assert.deepEqual([await seen("[name=username]"), await seen("[name=account_label]"), await seen("[name=note]")], [true, false, true]);
  await page.evaluate(`${inForm("[name=owner_kind][value=service]")}.click()`);
  assert.deepEqual([await seen("[name=username]"), await seen("[name=account_label]"), await seen("[name=note]")], [false, true, false]);
  await page.evaluate(`${inForm("[name=account_label]")}.focus()`);
  await page.send("Input.insertText", { text: "Copias del Návegador" });
  assert.equal(await page.evaluate(`${inForm(".token-new-username")}.innerText`), "Usuario: copias-del-navegador");
  await page.evaluate(`${inForm("[name=account_label]")}.value = 'Copias del navegador'; ${inForm("[name=label]")}.value = 'TOKEN-SERVICIO'`);
  await page.evaluate(`${inForm("[type=submit]")}.click()`);
  await page.waitFor("/^sw_/.test(document.querySelector('dialog.form-modal[open] input[readonly]')?.value || '')");
  await page.evaluate("document.querySelector('dialog.form-modal[open] [data-close]').click()");
  await page.waitFor("/TOKEN-SERVICIO/.test(document.getElementById('tokens-list').textContent) && !document.querySelector('dialog.form-modal')");
  assert.match(await page.evaluate("document.getElementById('tokens-list').textContent"), /Copias del navegador/);
  // Para una persona no hay secreto: se queda por recoger, y se puede retirar
  await open();
  // Quién: una lista. Al abrir la ventana no tapa nada; al pulsar el campo salen todos, escribir filtra y, con uno elegido, al
  // volver a pulsar salen todos otra vez
  const people = () => page.evaluate("[...document.querySelectorAll('dialog.form-modal[open] .combo-menu:not([hidden]) .combo-opt .combo-sub')].map((o) => o.textContent.split(' · ')[0])");
  assert.deepEqual(await people(), []);
  const who = inForm("[name=username]");
  await page.evaluate(`${who}.click()`);
  await page.waitFor("document.querySelectorAll('dialog.form-modal[open] .combo-opt').length > 2");
  const all = await people();
  assert.ok(all.includes("ana") && all.includes("root"));
  await page.evaluate(`${who}.focus()`);
  await page.send("Input.insertText", { text: "ana" });
  await page.waitFor("document.querySelectorAll('dialog.form-modal[open] .combo-opt').length === 1");
  await page.evaluate("document.querySelector('dialog.form-modal[open] .combo-opt').click()");
  // Elegida, su ficha en lugar del campo; «Cambiar» vuelve a la lista
  assert.deepEqual([await page.evaluate(`${who}.value`), await people(), await seen("[name=username]")], ["ana", [], false]);
  assert.match(await page.evaluate(`${inForm(".token-owner")}.innerText`), /ana/);
  // Con todo puesto (la persona, «Una fecha» y un mensaje largo) cabe entero en un portátil, sin desplazarse
  await page.send("Emulation.setDeviceMetricsOverride", { width: 1366, height: 650, deviceScaleFactor: 1, mobile: false });
  await page.evaluate(`${inForm("[name=expires_in][value=date]")}.click(); ${inForm("[name=note]")}.value = "Para la copia nocturna. ".repeat(15); ${inForm("[name=note]")}.dispatchEvent(new Event("input", { bubbles: true }))`);
  assert.ok(await seen("[name=expires_on]"));
  const [needs, has] = await page.evaluate("(() => { const d = document.querySelector('dialog.form-modal[open]'); return [d.scrollHeight, d.clientHeight]; })()");
  assert.ok(needs <= has, `cabe entero, sin desplazarse: ${needs} de ${has}`);
  await page.evaluate(`${inForm("[name=expires_in][value=\"90\"]")}.click(); ${inForm("[name=note]")}.value = ""`);
  await page.send("Emulation.clearDeviceMetricsOverride");
  await page.evaluate(`${inForm(".token-owner button")}.click()`);
  await page.waitFor(`document.querySelectorAll('dialog.form-modal[open] .combo-opt').length === ${all.length}`);
  await page.press("Escape");
  await page.evaluate(`${inForm("[name=label]")}.value = 'TOKEN-PREPARADO'`);
  await page.evaluate(`${inForm("[type=submit]")}.click()`);
  await page.waitFor("!document.querySelector('dialog.form-modal') && /TOKEN-PREPARADO/.test(document.getElementById('sessions-tokens').textContent)");
  assert.equal(await page.evaluate("/TOKEN-PREPARADO/.test(document.getElementById('tokens-list').textContent)"), false, "aún no es un token");
  await page.evaluate("document.querySelector('#sessions-tokens button[formaction*=withdraw]').click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open]')");
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] button')].find((b) => /Retirar/.test(b.textContent)).click()");
  await page.waitFor("!/TOKEN-PREPARADO/.test(document.getElementById('sessions-tokens').textContent)");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  noErrors(page);
});

test("vs code: la última actividad de Ahora y los equipos se ponen al día solos, sin recargar ni avisar", async () => {
  await page.go(`${BASE}/admin/settings/vscode`);
  await page.waitFor("!!document.getElementById('live-config') && !!document.getElementById('vsc-now')");
  await page.evaluate("window.__misma = 1");
  // Un equipo que se conecta por detrás (un token de la extensión): su alta entra en la cronología sola. La fila
  // del ajuste que se ve al lado (Ajustes) y sus casillas marcadas no son «elementos elegidos» que lo frenen
  await connectToken("EQUIPO-VIVO");
  await untilLive("/EQUIPO-VIVO/.test(document.getElementById('vsc-now')?.textContent || '')");
  assert.equal(await page.evaluate("window.__misma"), 1, "sin recargar la web");
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false, "sin aviso: no había nada a medias");
  // Lo mismo con la pestaña Conexión abierta: el equipo nuevo entra en la lista
  await page.evaluate("[...document.querySelectorAll('button.tab')].find((b) => b.textContent.trim() === 'Conexión').click()");
  await connectToken("OTRO-VIVO");
  const secret = await page.evaluate("fetch('/profile/tokens').then((r) => r.text()).then((t) => new DOMParser().parseFromString(t, 'text/html').querySelector('#new-token').value)");
  await untilLive("/OTRO-VIVO/.test(document.getElementById('vsc-devices')?.textContent || '')");
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false, "sin aviso en Conexión");
  // Su ficha: al pulsar el nombre se abre debajo (sin recargar) y otra vez se cierra
  const nameButton = "[...document.querySelectorAll('#vsc-devices tr')].find((r) => /OTRO-VIVO/.test(r.textContent)).querySelector('button[data-detail-toggle]')";
  await page.evaluate(`${nameButton}.click()`);
  await page.waitFor("!!document.querySelector('#vsc-devices tr[data-detail]:not([hidden]) .detail-parts')");
  assert.match(await page.evaluate("document.querySelector('#vsc-devices tr[data-detail]:not([hidden])').textContent"), /Su token/);
  assert.equal(await page.evaluate(`${nameButton}.getAttribute('aria-expanded')`), "true");
  // Abierta, la lista y ella se siguen poniendo al día solas: un equipo nuevo entra y lo que hace el suyo se ve, sin
  // cerrarse, sin volver a montarse y sin avisar
  await page.evaluate("document.querySelector('#vsc-devices tr[data-detail]:not([hidden]) .detail-record').swMark = 'misma'");
  const uploaded = await fetch(`${BASE}/dav/home/subido-en-vivo.txt`, { method: "PUT", body: "hola", headers: { Authorization: `Bearer ${secret}` } });
  assert.equal(uploaded.status, 201);
  await connectToken("TERCERO-VIVO");
  await untilLive("/TERCERO-VIVO/.test(document.getElementById('vsc-devices')?.textContent || '')");
  await untilLive("/subido-en-vivo/.test(document.querySelector('#vsc-devices tr[data-detail]:not([hidden])')?.textContent || '')");
  assert.equal(await page.evaluate("document.querySelector('#vsc-devices tr[data-detail]:not([hidden]) .detail-record').swMark"), "misma");
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false, "sin aviso con una ficha abierta");
  await page.evaluate(`${nameButton}.click()`);
  await page.waitFor("!document.querySelector('#vsc-devices tr[data-detail]:not([hidden])')");
  // Revocar pregunta antes (el formulario oculto lleva js-confirm); al cancelar, el equipo sigue ahí
  await page.evaluate("[...document.querySelectorAll('#vsc-devices tr')].find((r) => /OTRO-VIVO/.test(r.textContent)).querySelector('button[formaction*=revoke]').click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open]')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open]').textContent"), /Revocar el token/);
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] button')].find((b) => /Cancelar/.test(b.textContent)).click()");
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  assert.match(await page.evaluate("document.getElementById('vsc-devices').textContent"), /OTRO-VIVO/);
  noErrors(page);
});
