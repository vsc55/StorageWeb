// Tests en un navegador de verdad: Seguridad → Bloqueos y API y WebDAV. Lo lanza tests/integration/web/test_browser.py contra
// un servidor real (STORAGEWEB_TEST_URL), como el resto de la administración (admin-*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

import { BASE, noErrors, signedIn } from "./common.mjs";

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
  await untilLive("/OTRO-VIVO/.test(document.getElementById('vsc-devices')?.textContent || '')");
  assert.equal(await page.evaluate("!!document.querySelector('.live-notice')"), false, "sin aviso en Conexión");
  // Su ficha: al pulsar el nombre se abre debajo (sin recargar) y otra vez se cierra
  const nameButton = "[...document.querySelectorAll('#vsc-devices tr')].find((r) => /OTRO-VIVO/.test(r.textContent)).querySelector('button[data-vsc-device]')";
  await page.evaluate(`${nameButton}.click()`);
  await page.waitFor("!!document.querySelector('#vsc-devices tr.vsc-device-detail .vsc-detail')");
  assert.match(await page.evaluate("document.querySelector('tr.vsc-device-detail').textContent"), /Su token/);
  assert.equal(await page.evaluate(`${nameButton}.getAttribute('aria-expanded')`), "true");
  await page.evaluate(`${nameButton}.click()`);
  await page.waitFor("!document.querySelector('#vsc-devices tr.vsc-device-detail')");
  // Revocar pregunta antes (el formulario oculto lleva js-confirm); al cancelar, el equipo sigue ahí
  await page.evaluate("[...document.querySelectorAll('#vsc-devices tr')].find((r) => /OTRO-VIVO/.test(r.textContent)).querySelector('button[formaction*=revoke]').click()");
  await page.waitFor("!!document.querySelector('dialog.sw-modal[open]')");
  assert.match(await page.evaluate("document.querySelector('dialog.sw-modal[open]').textContent"), /Revocar el token/);
  await page.evaluate("[...document.querySelectorAll('dialog.sw-modal[open] button')].find((b) => /Cancelar/.test(b.textContent)).click()");
  await page.waitFor("!document.querySelector('dialog.sw-modal[open]')");
  assert.match(await page.evaluate("document.getElementById('vsc-devices').textContent"), /OTRO-VIVO/);
  noErrors(page);
});
